"""Page objects through PDFium: listing, stable ids, and lookup.

An object id looks like ``p3-o12-1a2b3c4d``: page 3, the 13th top-level object on the page,
and a fingerprint of what the object is (type, text, font or image size). The index makes
lookups fast; the fingerprint catches ids that point at a different object after earlier
edits shifted the order. If the object at the index does not match, the page is searched for a
single object with the same fingerprint; otherwise the id is stale.

Callers must hold ``pdfium_lock``.
"""

from __future__ import annotations

import ctypes
import hashlib
import math
import re
from dataclasses import dataclass

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from ..errors import ApiError

TYPE_NAMES = {
    raw.FPDF_PAGEOBJ_TEXT: "text",
    raw.FPDF_PAGEOBJ_PATH: "path",
    raw.FPDF_PAGEOBJ_IMAGE: "image",
    raw.FPDF_PAGEOBJ_SHADING: "shading",
    raw.FPDF_PAGEOBJ_FORM: "form",
}
_ID_RE = re.compile(r"^p(\d+)-o(\d+)-([0-9a-f]{8})$")


@dataclass
class PageObject:
    index: int
    handle: raw.FPDF_PAGEOBJECT
    kind: str
    bbox: tuple[float, float, float, float]
    text: str = ""
    font: str = ""
    font_embedded: bool = False
    font_size: float = 0.0  # size operand of Tf
    size: float = 0.0  # size as drawn, in points
    color: str = "#000000"
    pixel_size: tuple[int, int] = (0, 0)
    fingerprint: str = ""

    def object_id(self, page_no: int) -> str:
        return f"p{page_no}-o{self.index}-{self.fingerprint}"


def _bounds(obj: raw.FPDF_PAGEOBJECT) -> tuple[float, float, float, float]:
    left, bottom, right, top = (ctypes.c_float() for _ in range(4))
    if not raw.FPDFPageObj_GetBounds(obj, left, bottom, right, top):
        return (0.0, 0.0, 0.0, 0.0)
    return tuple(round(v.value, 2) for v in (left, bottom, right, top))  # type: ignore[return-value]


def get_matrix(obj: raw.FPDF_PAGEOBJECT) -> tuple[float, float, float, float, float, float]:
    m = raw.FS_MATRIX()
    raw.FPDFPageObj_GetMatrix(obj, m)
    return (m.a, m.b, m.c, m.d, m.e, m.f)


def text_of(obj: raw.FPDF_PAGEOBJECT, textpage: pdfium.PdfTextPage) -> str:
    n = raw.FPDFTextObj_GetText(obj, textpage, None, 0)
    if n <= 2:
        return ""
    buf = (ctypes.c_ushort * (n // 2))()
    raw.FPDFTextObj_GetText(obj, textpage, buf, n)
    return bytes(buf)[: n - 2].decode("utf-16-le", errors="replace")


def font_name(font: raw.FPDF_FONT) -> str:
    n = raw.FPDFFont_GetBaseFontName(font, None, 0)
    if n <= 1:
        return ""
    buf = ctypes.create_string_buffer(n)
    raw.FPDFFont_GetBaseFontName(font, buf, n)
    return buf.value.decode("latin-1")


def fill_color(obj: raw.FPDF_PAGEOBJECT) -> str:
    r, g, b, a = (ctypes.c_uint() for _ in range(4))
    if not raw.FPDFPageObj_GetFillColor(obj, r, g, b, a):
        return "#000000"
    return f"#{r.value:02x}{g.value:02x}{b.value:02x}"


def _fp(*parts: object) -> str:
    return hashlib.sha1("\x1f".join(map(str, parts)).encode()).hexdigest()[:8]  # noqa: S324


def describe(obj: raw.FPDF_PAGEOBJECT, index: int, textpage: pdfium.PdfTextPage) -> PageObject:
    kind = TYPE_NAMES.get(raw.FPDFPageObj_GetType(obj), "other")
    po = PageObject(index, obj, kind, _bounds(obj))
    if kind == "text":
        po.text = text_of(obj, textpage)
        font = raw.FPDFTextObj_GetFont(obj)
        po.font = font_name(font)
        po.font_embedded = bool(raw.FPDFFont_GetIsEmbedded(font))
        sz = ctypes.c_float()
        raw.FPDFTextObj_GetFontSize(obj, sz)
        a, b, c, d, _, _ = get_matrix(obj)
        po.font_size = round(sz.value, 3)
        # The object matrix is CTM x text matrix; its scale times the Tf size is the size seen.
        po.size = round(sz.value * math.sqrt(abs(a * d - b * c)), 2)
        po.color = fill_color(obj)
        po.fingerprint = _fp(kind, po.text, po.font)
    elif kind == "image":
        w, h = ctypes.c_uint(), ctypes.c_uint()
        raw.FPDFImageObj_GetImagePixelSize(obj, w, h)
        po.pixel_size = (w.value, h.value)
        po.fingerprint = _fp(kind, w.value, h.value)
    else:
        po.fingerprint = _fp(kind, raw.FPDFPageObj_CountMarks(obj))
    return po


def list_objects(page: pdfium.PdfPage, textpage: pdfium.PdfTextPage) -> list[PageObject]:
    n = raw.FPDFPage_CountObjects(page)
    return [describe(raw.FPDFPage_GetObject(page, i), i, textpage) for i in range(n)]


def parse_id(object_id: str, page_no: int) -> tuple[int, str]:
    m = _ID_RE.match(object_id)
    if not m:
        raise ApiError(422, "invalid_object_id", f"'{object_id}' is not an object id from inspect")
    if int(m.group(1)) != page_no:
        raise ApiError(422, "invalid_object_id", f"Object {object_id} is not on page {page_no}")
    return int(m.group(2)), m.group(3)


def resolve(objects: list[PageObject], object_id: str, page_no: int) -> PageObject:
    index, fp = parse_id(object_id, page_no)
    if index < len(objects) and objects[index].fingerprint == fp:
        return objects[index]
    hits = [o for o in objects if o.fingerprint == fp]
    if len(hits) == 1:
        return hits[0]
    raise ApiError(
        409,
        "stale_object_id",
        f"Object {object_id} no longer matches the page; inspect the document again",
    )
