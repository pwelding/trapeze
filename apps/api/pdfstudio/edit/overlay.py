"""Content added on top of a page: text, images, shapes, watermarks.

Text, shapes and watermarks are drawn with ReportLab on a page-sized canvas and stamped onto
the page as one form XObject each, so every addition is a single object
that inspect lists and move_object / delete_object can act on. Text uses the same open fonts
and per-character fallback as Create, embedded as subsets. Images are placed as image objects
directly, with JPEG data passed through unchanged.

Coordinates are PDF user space (points, origin bottom-left of the page's MediaBox).
"""

from __future__ import annotations

import io
import math
from pathlib import Path

import pikepdf
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen import canvas

from .. import fonts
from ..create.images import ORIENT_MATRIX, image_xobject, load_frames

LINE_SPACING = 1.2


class Stamp:
    """A ReportLab canvas the size of one page, in that page's user space."""

    def __init__(self, pdf: pikepdf.Pdf, page: pikepdf.Page) -> None:
        self.pdf = pdf
        self.page = page
        mb = [float(v) for v in page.mediabox]
        self.x0, self.y0 = mb[0], mb[1]
        self.width, self.height = mb[2] - mb[0], mb[3] - mb[1]
        self.buf = io.BytesIO()
        self.c = canvas.Canvas(
            self.buf,
            pagesize=(self.width, self.height),
            invariant=1,
            initialFontName=fonts.get_family(fonts.DEFAULT_FAMILY).regular,
        )
        self.c.translate(-self.x0, -self.y0)

    def apply(self) -> None:
        self.c.showPage()
        self.c.save()
        with pikepdf.open(io.BytesIO(self.buf.getvalue())) as stamp:
            form = self.pdf.copy_foreign(stamp.pages[0].as_form_xobject())
        # Placed in user space as drawn. (pikepdf's add_overlay would turn it to match the
        # page's /Rotate, but our coordinates are already user space.)
        place_xobject(self.pdf, self.page, form, "PSFx", f"1 0 0 1 {self.x0:.4f} {self.y0:.4f} cm")


class FontRuns:
    """Split text into runs by the first font in the fallback chain that has each character."""

    def __init__(self, family: str, style: str = "regular") -> None:
        self.chain = fonts.fallback_chain(family)
        self.primary = self.chain[0].faces.get(style, self.chain[0].regular)
        self.missing: set[str] = set()

    def runs(self, text: str) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        current: str | None = None
        buf: list[str] = []
        for ch in text:
            fam = next((f for f in self.chain if f.has(ch)), None)
            if fam is None:
                if not ch.isspace():
                    self.missing.add(ch)
                name = current or self.primary
            else:
                name = self.primary if fam is self.chain[0] else fam.regular
            if name != current and buf:
                out.append((current or name, "".join(buf)))
                buf = []
            current = name
            buf.append(ch)
        if buf:
            out.append((current or self.primary, "".join(buf)))
        return out

    def warning(self) -> str | None:
        if not self.missing:
            return None
        sample = "".join(sorted(self.missing)[:10])
        return f"{len(self.missing)} character(s) have no glyph in the available fonts: {sample}"


def draw_text_lines(
    c: canvas.Canvas, runs_for: FontRuns, text: str, size: float, color: str
) -> None:
    """Draw text at the current origin (baseline of the first line), line by line."""
    c.setFillColor(HexColor(color))
    for n, line in enumerate(text.split("\n")):
        t = c.beginText(0, -n * size * LINE_SPACING)
        for font, chunk in runs_for.runs(line):
            t.setFont(font, size)
            t.textOut(chunk)
        c.drawText(t)


def add_text(
    pdf: pikepdf.Pdf,
    page: pikepdf.Page,
    x: float,
    y: float,
    text: str,
    family: str,
    size: float,
    color: str,
    rotation: float | None,
    warnings: list[str],
    matrix: tuple[float, float, float, float, float, float] | None = None,
    style: str = "regular",
) -> None:
    stamp = Stamp(pdf, page)
    c = stamp.c
    if matrix is not None:
        c.transform(*matrix)
    else:
        c.translate(x, y)
        if rotation:
            c.rotate(rotation)
    runs = FontRuns(family, style)
    draw_text_lines(c, runs, text.replace("\r\n", "\n"), size, color)
    stamp.apply()
    if (w := runs.warning()) is not None:
        warnings.append(w)


def text_width(runs_for: FontRuns, text: str, size: float) -> float:
    return float(
        sum(pdfmetrics.stringWidth(chunk, font, size) for font, chunk in runs_for.runs(text))
    )


def add_shape(
    pdf: pikepdf.Pdf,
    page: pikepdf.Page,
    kind: str,
    x: float,
    y: float,
    w: float,
    h: float,
    stroke: str | None,
    fill: str | None,
    width: float | None,
) -> None:
    stamp = Stamp(pdf, page)
    c = stamp.c
    if stroke is None and fill is None:
        stroke = "#000000"
    if kind == "line":
        fill = None
        stroke = stroke or "#000000"
    if stroke:
        c.setStrokeColor(HexColor(stroke))
    if fill:
        c.setFillColor(HexColor(fill))
    c.setLineWidth(1.0 if width is None else width)
    do_stroke = 1 if stroke and (width is None or width > 0) else 0
    do_fill = 1 if fill else 0
    if kind == "line":
        c.line(x, y, x + w, y + h)
    elif kind == "rect":
        c.rect(x, y, w, h, stroke=do_stroke, fill=do_fill)
    else:
        c.ellipse(x, y, x + w, y + h, stroke=do_stroke, fill=do_fill)
    stamp.apply()


def watermark(
    pdf: pikepdf.Pdf, page: pikepdf.Page, text: str, opacity: float, rotation: float
) -> None:
    stamp = Stamp(pdf, page)
    c = stamp.c
    runs = FontRuns(fonts.DEFAULT_FAMILY)
    unit = text_width(runs, text, 1.0) or 1.0
    # Fit the text along the page diagonal, leaving a margin; cap very large sizes.
    size = min(0.6 * math.hypot(stamp.width, stamp.height) / unit, 200.0)
    size = min(size, 0.5 * min(stamp.width, stamp.height))
    c.saveState()
    c.translate(stamp.x0 + stamp.width / 2, stamp.y0 + stamp.height / 2)
    c.rotate(rotation)
    c.setFillColor(HexColor("#808080"))
    c.setFillAlpha(opacity)  # after the colour: setFillColor resets alpha
    width = text_width(runs, text, size)
    t = c.beginText(-width / 2, -size * 0.35)
    for font, chunk in runs.runs(text):
        t.setFont(font, size)
        t.textOut(chunk)
    c.drawText(t)
    c.restoreState()
    stamp.apply()


def place_xobject(
    pdf: pikepdf.Pdf, page: pikepdf.Page, xobj: pikepdf.Object, prefix: str, cm: str
) -> None:
    """Draw an XObject on top of the page content, which is wrapped in q/Q so its graphics
    state cannot leak into the addition."""
    if "/Resources" not in page.obj:
        page.obj.Resources = pikepdf.Dictionary()
    res = page.obj.Resources
    if "/XObject" not in res:
        res.XObject = pikepdf.Dictionary()
    name = _unused_name(res, "/XObject", prefix)
    res.XObject[name] = xobj
    page.contents_add(pdf.make_stream(b"q"), prepend=True)
    page.contents_add(pdf.make_stream(f"Q\nq {cm} {name} Do Q".encode()), prepend=False)


def _unused_name(resources: pikepdf.Object, category: str, prefix: str) -> pikepdf.Name:
    existing = resources.get(category, pikepdf.Dictionary())
    n = 0
    while pikepdf.Name(f"/{prefix}{n}") in existing:
        n += 1
    return pikepdf.Name(f"/{prefix}{n}")


def add_image(
    pdf: pikepdf.Pdf,
    page: pikepdf.Page,
    x: float,
    y: float,
    width: float,
    height: float,
    path: Path,
    label: str,
    warnings: list[str],
) -> None:
    frames = load_frames(path, label, warnings)
    if len(frames) > 1:
        warnings.append(f"{label} has {len(frames)} frames; only the first was placed")
    fr = frames[0]
    a, b, c, d = ORIENT_MATRIX[fr.orientation]
    draw_w, draw_h = (height, width) if fr.orientation >= 5 else (width, height)
    cm = (
        f"1 0 0 1 {x + width / 2:.4f} {y + height / 2:.4f} cm {a} {b} {c} {d} 0 0 cm "
        f"{draw_w:.4f} 0 0 {draw_h:.4f} {-draw_w / 2:.4f} {-draw_h / 2:.4f} cm"
    )
    place_xobject(pdf, page, image_xobject(pdf, fr), "PSIm", cm)
