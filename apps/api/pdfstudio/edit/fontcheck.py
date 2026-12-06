"""Can an embedded font draw new text? Used by replace_text before reusing the original font.

PDFium encodes new text by looking each character up in the font's ToUnicode map, so the
original font is only safe to reuse when every character of the new text is in that map and,
for TrueType programs, the code leads to a real glyph. Fonts embedded as subsets usually lack
characters the document never used; then the caller falls back to an open font.
"""

from __future__ import annotations

import io
import logging
import re
from collections import defaultdict

import pikepdf
from fontTools.ttLib import TTFont, TTLibError

log = logging.getLogger(__name__)

_MAX_CMAP_BYTES = 2 * 1024 * 1024
_MAX_CMAP_ENTRIES = 70_000  # a font has at most 65 535 glyphs
_HEX = r"<([0-9A-Fa-f\s]*)>"
_BFCHAR = re.compile(r"beginbfchar(.*?)endbfchar", re.S)
_BFRANGE = re.compile(r"beginbfrange(.*?)endbfrange", re.S)
_PAIR = re.compile(_HEX + r"\s*" + _HEX)
_RANGE = re.compile(_HEX + r"\s*" + _HEX + r"\s*(" + _HEX + r"|\[(.*?)\])", re.S)


def _hex(s: str) -> int:
    return int(re.sub(r"\s", "", s) or "0", 16)


def _utf16(s: str) -> str:
    raw = bytes.fromhex(re.sub(r"\s", "", s))
    return raw.decode("utf-16-be", errors="replace")


def parse_tounicode(data: bytes) -> dict[str, list[int]]:
    """Map each single character to the codes that produce it."""
    text = data[:_MAX_CMAP_BYTES].decode("latin-1")
    out: dict[str, list[int]] = defaultdict(list)
    budget = _MAX_CMAP_ENTRIES
    for block in _BFCHAR.findall(text):
        for src, dst in _PAIR.findall(block):
            u = _utf16(dst)
            if len(u) == 1:
                out[u].append(_hex(src))
    for block in _BFRANGE.findall(text):
        for lo, hi, _dst, single, arr in _RANGE.findall(block):
            lo_i, hi_i = _hex(lo), _hex(hi)
            budget -= hi_i - lo_i + 1
            if hi_i < lo_i or budget < 0:
                break
            if arr:
                for i, item in enumerate(re.findall(_HEX, arr)):
                    u = _utf16(item)
                    if len(u) == 1 and lo_i + i <= hi_i:
                        out[u].append(lo_i + i)
            else:
                base = _utf16(single)
                if not base:
                    continue
                for i in range(hi_i - lo_i + 1):
                    u = base[:-1] + chr(ord(base[-1]) + i)
                    if len(u) == 1:
                        out[u].append(lo_i + i)
    return dict(out)


def _strip_subset(name: str) -> str:
    name = name.lstrip("/")
    return name[7:] if len(name) > 7 and name[6] == "+" and name[:6].isupper() else name


def _truetype(desc: pikepdf.Object | None) -> TTFont | None:
    if not isinstance(desc, pikepdf.Dictionary) or "/FontFile2" not in desc:
        return None
    try:
        return TTFont(io.BytesIO(desc.FontFile2.read_bytes()), lazy=True)
    except (TTLibError, pikepdf.PdfError, ValueError, KeyError, AssertionError):
        return None


def _glyph_ok(tt: TTFont, gid: int) -> bool:
    order = tt.getGlyphOrder()
    if gid <= 0 or gid >= len(order):
        return False
    if "glyf" in tt:
        glyph = tt["glyf"][order[gid]]
        return bool(glyph.numberOfContours != 0 or glyph.isComposite())
    return True


def _simple_gid(tt: TTFont, code: int) -> int:
    for sub in tt["cmap"].tables:
        if (sub.platformID, sub.platEncID) == (3, 0):
            name = sub.cmap.get(0xF000 + code) or sub.cmap.get(code)
        elif (sub.platformID, sub.platEncID) == (1, 0):
            name = sub.cmap.get(code)
        else:
            continue
        if name:
            return int(tt.getGlyphID(name))
    return 0


def _covers_font(font: pikepdf.Dictionary, text: str) -> bool:
    tu = font.get("/ToUnicode")
    if not isinstance(tu, pikepdf.Stream):
        return False
    try:
        table = parse_tounicode(tu.read_bytes())
    except (pikepdf.PdfError, ValueError):
        return False
    chars = set(text)
    if any(ch not in table for ch in chars):
        return False
    subtype = font.get("/Subtype")
    if subtype == "/Type0":
        if font.get("/Encoding") != "/Identity-H":
            return False
        desc_font = font.DescendantFonts[0]
        tt = _truetype(desc_font.get("/FontDescriptor"))
        if tt is None:
            # CFF programs: trust ToUnicode, which generators build from the subset's glyphs.
            return "/FontFile3" in desc_font.get("/FontDescriptor", {})
        cid_map = desc_font.get("/CIDToGIDMap", pikepdf.Name.Identity)
        gid_bytes = cid_map.read_bytes() if isinstance(cid_map, pikepdf.Stream) else None

        def gid_of(cid: int) -> int:
            if gid_bytes is None:
                return cid
            return (
                int.from_bytes(gid_bytes[2 * cid : 2 * cid + 2], "big")
                if 2 * cid + 2 <= len(gid_bytes)
                else 0
            )

        return all(ch.isspace() or all(_glyph_ok(tt, gid_of(c)) for c in table[ch]) for ch in chars)
    if subtype == "/TrueType":
        tt = _truetype(font.get("/FontDescriptor"))
        if tt is None:
            return False
        return all(
            ch.isspace() or all(_glyph_ok(tt, _simple_gid(tt, c)) for c in table[ch])
            for ch in chars
        )
    if subtype in ("/Type1", "/MMType1"):
        desc = font.get("/FontDescriptor")
        return isinstance(desc, pikepdf.Dictionary) and any(
            k in desc for k in ("/FontFile", "/FontFile3")
        )
    return False


def font_covers(page: pikepdf.Page, base_name: str, text: str) -> bool:
    """True if every font on the page with this base name can draw `text`. Any problem reading
    the (untrusted) font data counts as "no", which only means the open-font fallback is used."""
    try:
        return _font_covers(page, base_name, text)
    except Exception:  # noqa: BLE001
        log.info("font check failed for %s", base_name, exc_info=True)
        return False


def _font_covers(page: pikepdf.Page, base_name: str, text: str) -> bool:
    fonts = page.resources.get("/Font") if "/Resources" in page.obj else None
    if not isinstance(fonts, pikepdf.Dictionary) or not base_name:
        return False
    candidates = [
        f
        for _, f in fonts.items()
        if isinstance(f, pikepdf.Dictionary)
        and _strip_subset(str(f.get("/BaseFont", ""))) == base_name
    ]
    return bool(candidates) and all(_covers_font(f, text) for f in candidates)
