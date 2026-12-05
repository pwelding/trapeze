"""Plain text, Markdown and safe-subset HTML to PDF.

Markdown is rendered to HTML (raw HTML in Markdown is escaped, not interpreted), then both
Markdown and HTML go through the same allowlisted tree (html_subset) and are laid out with
ReportLab Platypus. Text is split into runs per font so characters missing from the chosen
font fall back to Noto Sans, Noto Sans CJK or DejaVu Sans. All fonts are embedded.
"""

from __future__ import annotations

import base64
import binascii
import io
import re
from collections.abc import Iterable
from typing import Any, Literal
from xml.sax.saxutils import escape

from markdown_it import MarkdownIt
from PIL import Image as PILImage
from pydantic import Field
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    Flowable,
    HRFlowable,
    Image,
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .. import fonts
from ..settings import settings
from ..uploads import sniff
from .html_subset import Node, parse_html
from .pages import PageSpec

FontName = Literal[
    "Noto Sans", "Noto Serif", "Liberation Sans", "Liberation Serif", "Liberation Mono"
]
_CJK_RE = re.compile(r"[⺀-鿿가-힯豈-﫿＀-￯　-〿]")
_DATA_URI_RE = re.compile(r"^data:image/(png|jpeg|jpg);base64,([A-Za-z0-9+/=\s]+)$", re.I)
_HEADING_SIZES = {1: 2.0, 2: 1.6, 3: 1.35, 4: 1.15, 5: 1.0, 6: 0.9}


class TextRequest(PageSpec):
    format: Literal["plain", "markdown", "html"] = "plain"
    content: str = Field(max_length=5_000_000)
    font: FontName = "Noto Sans"
    font_size: float = Field(default=11, ge=6, le=72)
    margins_mm: float = Field(default=20, ge=0, le=100)
    title: str | None = Field(default=None, max_length=500)


class TooManyPagesError(Exception):
    pass


class _Inline:
    """Builds ReportLab paragraph markup with per-character font fallback."""

    def __init__(self, chain: list[fonts.Family], mono: list[fonts.Family], warnings: list[str]):
        self.chain = chain
        self.mono = mono
        self.warnings = warnings
        self.missing: set[str] = set()

    def text(self, s: str, mono: bool = False) -> str:
        chain = self.mono if mono else self.chain
        out: list[str] = []
        current: fonts.Family | None = None
        buf: list[str] = []

        def flush() -> None:
            if not buf:
                return
            chunk = escape("".join(buf))
            if current is chain[0] and not mono:
                out.append(chunk)  # inherit paragraph font so <b>/<i> mapping applies
            else:
                fam = current or chain[0]
                out.append(f'<font face="{fam.regular}">{chunk}</font>')
            buf.clear()

        for ch in s:
            fam = next((f for f in chain if f.has(ch)), None)
            if fam is None:
                if not ch.isspace():
                    self.missing.add(ch)
                fam = current or chain[0]
            if fam is not current:
                flush()
                current = fam
            buf.append(ch)
        flush()
        return "".join(out)


class _Doc(SimpleDocTemplate):  # type: ignore[misc]
    def __init__(self, *args: Any, max_pages: int, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._max_pages = max_pages
        self._heading_count = 0
        self._outline_depth = -1

    def handle_pageBegin(self) -> None:  # noqa: N802 (ReportLab API name)
        if self.page >= self._max_pages:
            raise TooManyPagesError
        super().handle_pageBegin()

    def afterFlowable(self, flowable: Flowable) -> None:  # noqa: N802
        level = getattr(flowable, "_outline_level", None)
        if level is not None and isinstance(flowable, Paragraph):
            key = f"h{self._heading_count}"
            self._heading_count += 1
            # Outlines cannot skip levels (h2 straight after h0), so clamp to one deeper.
            level = min(level, self._outline_depth + 1)
            self._outline_depth = level
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(flowable.getPlainText()[:200], key, level=level, closed=False)


class _Renderer:
    def __init__(self, req: TextRequest, frame_width: float, warnings: list[str]):
        self.req = req
        self.warnings = warnings
        self.frame_width = frame_width
        chain = fonts.fallback_chain(req.font)
        mono = fonts.fallback_chain(fonts.MONO_FAMILY)
        self.inline = _Inline(chain, mono, warnings)
        self.base_font = chain[0].regular
        self.mono_font = mono[0].regular
        size = req.font_size
        self.body = ParagraphStyle(
            "body",
            fontName=self.base_font,
            fontSize=size,
            leading=size * 1.4,
            spaceAfter=size * 0.6,
        )
        self.code = ParagraphStyle(
            "code",
            parent=self.body,
            fontName=self.mono_font,
            fontSize=size * 0.9,
            leading=size * 1.25,
            backColor=colors.HexColor("#f2f1ec"),
            borderPadding=(4, 6, 4, 6),
            spaceBefore=4,
            spaceAfter=10,
            wordWrap="CJK",
        )
        self.quote = ParagraphStyle(
            "quote", parent=self.body, leftIndent=14, textColor=colors.HexColor("#444444")
        )
        self.cell = ParagraphStyle("cell", parent=self.body, spaceAfter=0)
        self._warned_remote = False
        self._list_depth = 0

    # ---- helpers -------------------------------------------------------------------------
    def _style(self, base: ParagraphStyle, markup: str) -> ParagraphStyle:
        if _CJK_RE.search(markup):
            return ParagraphStyle(base.name + "-cjk", parent=base, wordWrap="CJK")
        return base

    def para(self, markup: str, style: ParagraphStyle | None = None) -> Paragraph:
        style = style or self.body
        return Paragraph(markup, self._style(style, markup))

    def heading_style(self, level: int) -> ParagraphStyle:
        size = self.req.font_size * _HEADING_SIZES[level]
        return ParagraphStyle(
            f"h{level}",
            parent=self.body,
            fontName=fonts.get_family(self.req.font).faces["bold"],
            fontSize=size,
            leading=size * 1.25,
            spaceBefore=size * 0.6,
            spaceAfter=size * 0.4,
        )

    # ---- inline --------------------------------------------------------------------------
    def inline_markup(self, children: Iterable[Node | str], mono: bool = False) -> str:
        parts: list[str] = []
        for child in children:
            if isinstance(child, str):
                parts.append(self.inline.text(child, mono))
                continue
            tag = child.tag
            inner = self.inline_markup(child.children, mono or tag == "code")
            if tag in ("b", "strong"):
                parts.append(f"<b>{inner}</b>")
            elif tag in ("i", "em"):
                parts.append(f"<i>{inner}</i>")
            elif tag == "u":
                parts.append(f"<u>{inner}</u>")
            elif tag in ("s", "del"):
                parts.append(f"<strike>{inner}</strike>")
            elif tag in ("sub", "sup"):
                parts.append(f"<{tag}>{inner}</{tag}>")
            elif tag == "code":
                parts.append(f'<font face="{self.mono_font}">{inner}</font>')
            elif tag == "br":
                parts.append("<br/>")
            elif tag == "a" and "href" in child.attrs:
                href = escape(child.attrs["href"], {'"': "&quot;"})
                parts.append(f'<a href="{href}" color="#1f4f9c"><u>{inner}</u></a>')
            else:
                parts.append(inner)
        return "".join(parts)

    # ---- blocks --------------------------------------------------------------------------
    def blocks(self, node: Node) -> list[Flowable]:
        out: list[Flowable] = []
        pending: list[Node | str] = []

        def flush_inline() -> None:
            if any(isinstance(c, Node) or c.strip() for c in pending):
                markup = self.inline_markup(pending).strip()
                if markup:
                    out.append(self.para(markup))
            pending.clear()

        for child in node.children:
            if isinstance(child, str) or child.tag not in _BLOCK_HANDLERS:
                if isinstance(child, Node) and _contains_img(child):
                    flush_inline()
                    out.extend(self.blocks(child))
                else:
                    pending.append(child)
                continue
            flush_inline()
            out.extend(_BLOCK_HANDLERS[child.tag](self, child))
        flush_inline()
        return out

    def heading(self, node: Node) -> list[Flowable]:
        level = int(node.tag[1])
        p = Paragraph(self.inline_markup(node.children), self._style(self.heading_style(level), ""))
        p._outline_level = level - 1
        return [p]

    def paragraph(self, node: Node) -> list[Flowable]:
        if _contains_img(node):
            return self.blocks(node)
        markup = self.inline_markup(node.children).strip()
        return [self.para(markup)] if markup else []

    def pre(self, node: Node) -> list[Flowable]:
        text = _plain(node).rstrip("\n")
        markup = self.inline.text(text, mono=True)
        markup = markup.replace("\n", "<br/>")
        markup = re.sub(r"(?<= ) |^ ", "&nbsp;", markup, flags=re.M)
        return [Paragraph(markup or "&nbsp;", self.code)]

    def blockquote(self, node: Node) -> list[Flowable]:
        inner = self.blocks(node)
        for f in inner:
            if isinstance(f, Paragraph):
                f.style = ParagraphStyle(
                    f.style.name + "-q",
                    parent=f.style,
                    leftIndent=f.style.leftIndent + 14,
                    textColor=self.quote.textColor,
                )
        return inner

    def hr(self, _: Node) -> list[Flowable]:
        return [
            HRFlowable(
                width="100%",
                thickness=0.6,
                color=colors.HexColor("#999999"),
                spaceBefore=6,
                spaceAfter=10,
            )
        ]

    def list_(self, node: Node) -> list[Flowable]:
        ordered = node.tag == "ol"
        items: list[ListItem] = []
        depth = self._list_depth
        self._list_depth += 1
        for li in node.children:
            if isinstance(li, str):
                if li.strip():
                    items.append(ListItem([self.para(self.inline.text(li.strip()))]))
                continue
            content = self.blocks(li) if li.tag == "li" else self.blocks(Node("div", children=[li]))
            items.append(ListItem(content or [Spacer(1, 0)]))
        self._list_depth -= 1
        if not items:
            return []
        kwargs: dict[str, Any] = {}
        if ordered:
            start = node.attrs.get("start", "")
            kwargs["start"] = int(start) if start.isdigit() else 1
            kwargs["bulletFormat"] = "%s."
        else:
            # Nested levels alternate bullet glyphs; both exist in every bundled font.
            kwargs["start"] = "•" if depth % 2 == 0 else "–"
        return [
            ListFlowable(
                items,
                bulletType="1" if ordered else "bullet",
                bulletFontName=self.base_font,
                bulletFontSize=self.req.font_size,
                leftIndent=self.req.font_size * 1.6,
                spaceAfter=self.req.font_size * 0.4,
                **kwargs,
            )
        ]

    def table(self, node: Node) -> list[Flowable]:
        rows: list[tuple[bool, list[Node]]] = []
        for tr in _find_all(node, "tr"):
            cells = [c for c in tr.children if isinstance(c, Node) and c.tag in ("td", "th")]
            if cells:
                rows.append((all(c.tag == "th" for c in cells), cells))
        if not rows:
            return []
        ncols = max(len(cells) for _, cells in rows)
        bold = ParagraphStyle(
            "cell-b", parent=self.cell, fontName=fonts.get_family(self.req.font).faces["bold"]
        )
        data = []
        for is_head, cells in rows:
            row: list[Any] = []
            for c in cells:
                markup = self.inline_markup(c.children).strip() or "&nbsp;"
                row.append(self.para(markup, bold if is_head else self.cell))
            row += [""] * (ncols - len(row))
            data.append(row)
        header_rows = 1 if rows[0][0] else 0
        table = Table(
            data,
            colWidths=[self.frame_width / ncols] * ncols,
            repeatRows=header_rows,
            hAlign="LEFT",
        )
        style = [
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#9a9a9a")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("FONTNAME", (0, 0), (-1, -1), self.base_font),
        ]
        if header_rows:
            style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6e4dc")))
        table.setStyle(TableStyle(style))
        return [table, Spacer(1, self.req.font_size * 0.6)]

    def image(self, node: Node) -> list[Flowable]:
        src = node.attrs.get("src", "").strip()
        alt = node.attrs.get("alt", "")
        match = _DATA_URI_RE.match(src)
        if not match:
            if not self._warned_remote:
                self._warned_remote = True
                self.warnings.append(
                    "Images must be embedded as data: URIs (PNG or JPEG); other images were skipped"
                )
            return (
                [self.para(f"<i>[image: {self.inline.text(alt or 'not embedded')}]</i>")]
                if alt
                else []
            )
        try:
            raw = base64.b64decode(re.sub(r"\s+", "", match.group(2)), validate=True)
        except (binascii.Error, ValueError):
            self.warnings.append("Skipped an image with invalid base64 data")
            return []
        if sniff(raw[:16]) not in ("png", "jpeg"):
            self.warnings.append("Skipped an image whose content is not PNG or JPEG")
            return []
        try:
            with PILImage.open(io.BytesIO(raw)) as im:
                w_px, h_px = im.size
                if w_px * h_px > settings.max_image_pixels:
                    self.warnings.append("Skipped an image that is too large")
                    return []
                im.verify()
        except Exception:
            self.warnings.append("Skipped an image that could not be decoded")
            return []
        w, h = float(w_px), float(h_px)  # 1 px = 1 pt
        for attr, idx in (("width", 0), ("height", 1)):
            val = node.attrs.get(attr, "")
            if val.isdigit() and int(val) > 0:
                if idx == 0:
                    h, w = h * int(val) / w, float(int(val))
                else:
                    w, h = w * int(val) / h, float(int(val))
        scale = min(1.0, self.frame_width / w)
        return [
            Image(io.BytesIO(raw), width=w * scale, height=h * scale, hAlign="LEFT"),
            Spacer(1, 6),
        ]

    def div(self, node: Node) -> list[Flowable]:
        return self.blocks(node)

    # ---- plain text ----------------------------------------------------------------------
    def plain(self, text: str) -> list[Flowable]:
        out: list[Flowable] = []
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        for page_i, page in enumerate(text.split("\f")):
            if page_i:
                out.append(PageBreak())
            for block in re.split(r"\n\s*\n", page):
                if not block.strip():
                    continue
                lines = []
                for line in block.split("\n"):
                    stripped = line.lstrip(" ")
                    lines.append(
                        "&nbsp;" * (len(line) - len(stripped)) + self.inline.text(stripped)
                    )
                out.append(self.para("<br/>".join(lines)))
        return out


_BLOCK_HANDLERS = {
    **{f"h{i}": _Renderer.heading for i in range(1, 7)},
    "p": _Renderer.paragraph,
    "pre": _Renderer.pre,
    "blockquote": _Renderer.blockquote,
    "hr": _Renderer.hr,
    "ul": _Renderer.list_,
    "ol": _Renderer.list_,
    "table": _Renderer.table,
    "img": _Renderer.image,
    "div": _Renderer.div,
    "li": _Renderer.div,
}


def _plain(node: Node | str) -> str:
    if isinstance(node, str):
        return node
    if node.tag == "br":
        return "\n"
    return "".join(_plain(c) for c in node.children)


def _contains_img(node: Node) -> bool:
    return any(isinstance(c, Node) and (c.tag == "img" or _contains_img(c)) for c in node.children)


def _find_all(node: Node, tag: str) -> list[Node]:
    found: list[Node] = []
    for c in node.children:
        if isinstance(c, Node):
            if c.tag == tag:
                found.append(c)
            elif c.tag != "table":  # do not descend into nested tables
                found.extend(_find_all(c, tag))
    return found


_md = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable(["table", "strikethrough"])


def create_from_text(req: TextRequest) -> tuple[bytes, list[str]]:
    warnings: list[str] = []
    page_w, page_h = req.size_pt()
    margin = req.margins_mm * mm
    if page_w - 2 * margin < 72 or page_h - 2 * margin < 72:
        from ..errors import ApiError

        raise ApiError(422, "invalid_request", "Margins leave less than 1 inch of usable page")
    buf = io.BytesIO()
    doc = _Doc(
        buf,
        pagesize=(page_w, page_h),
        leftMargin=margin,
        rightMargin=margin,
        topMargin=margin,
        bottomMargin=margin,
        title=req.title or "",
        creator="PDF Studio",
        max_pages=settings.max_pages,
    )
    renderer = _Renderer(req, doc.width, warnings)
    # Start every page on our embedded font so ReportLab never references base-14 Helvetica.
    doc.initialFontName = renderer.base_font
    if req.format == "plain":
        story = renderer.plain(req.content)
    else:
        source = _md.render(req.content) if req.format == "markdown" else req.content
        story = renderer.blocks(parse_html(source, warnings))
    if not story:
        story = [Spacer(1, 1)]
    try:
        doc.build(story)
    except TooManyPagesError:
        from ..errors import ApiError

        raise ApiError(
            422, "too_many_pages", f"Output would exceed {settings.max_pages} pages"
        ) from None
    if renderer.inline.missing:
        sample = "".join(sorted(renderer.inline.missing)[:10])
        warnings.append(
            f"{len(renderer.inline.missing)} character(s) have no glyph in the available fonts: "
            + sample
        )
    return buf.getvalue(), warnings
