"""Object-level edits with PDFium: replace_text, delete_object, move_object (spec F3).

Each call takes the current document bytes and returns new bytes. PDFium regenerates the
content stream of the edited page only; other pages are written back unchanged.
replace_text works on one text run (one text object). Paragraphs are not reflowed.
"""

from __future__ import annotations

import ctypes
import io
import math
from dataclasses import dataclass

import pikepdf
import pypdfium2 as pdfium
import pypdfium2.raw as raw

from ..errors import ApiError
from ..pdfium_lock import pdfium_lock
from .fontcheck import font_covers
from .objects import get_matrix, list_objects, resolve, text_of

Matrix = tuple[float, float, float, float, float, float]


@dataclass
class TextFallback:
    """New text the caller must draw with an open font, because the original font can't."""

    matrix: Matrix
    family: str
    style: str
    size: float  # Tf size, in text space
    color: str
    text: str


def fallback_family(font_name: str) -> tuple[str, str]:
    """Pick the open font closest to the original by name, and a style."""
    n = font_name.lower()
    if any(k in n for k in ("courier", "mono", "consol", "typewriter")):
        family = "Liberation Mono"
    elif (
        any(k in n for k in ("times", "serif", "roman", "georgia", "cambria", "garamond", "book"))
        and "sans" not in n
    ):
        family = "Liberation Serif"
    else:
        family = "Liberation Sans"
    bold = any(k in n for k in ("bold", "black", "heavy", "semibold"))
    italic = any(k in n for k in ("italic", "oblique"))
    style = (
        "bolditalic" if bold and italic else "bold" if bold else "italic" if italic else "regular"
    )
    return family, style


def _save(doc: pdfium.PdfDocument) -> bytes:
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _with_page(data: bytes, page_no: int):  # type: ignore[no-untyped-def]
    doc = pdfium.PdfDocument(data)
    if page_no > len(doc):
        doc.close()
        raise ApiError(422, "page_out_of_range", f"Page {page_no} does not exist")
    page = doc[page_no - 1]
    return doc, page


def _finish(doc: pdfium.PdfDocument, page: pdfium.PdfPage) -> bytes:
    if not raw.FPDFPage_GenerateContent(page):
        raise ApiError(500, "edit_failed", "PDFium could not rewrite the page")
    return _save(doc)


def delete_object(data: bytes, page_no: int, object_id: str) -> bytes:
    with pdfium_lock:
        doc, page = _with_page(data, page_no)
        try:
            tp = page.get_textpage()
            target = resolve(list_objects(page, tp), object_id, page_no)
            tp.close()
            raw.FPDFPage_RemoveObject(page, target.handle)
            raw.FPDFPageObj_Destroy(target.handle)
            return _finish(doc, page)
        finally:
            doc.close()


def move_object(data: bytes, page_no: int, object_id: str, dx: float, dy: float) -> bytes:
    with pdfium_lock:
        doc, page = _with_page(data, page_no)
        try:
            tp = page.get_textpage()
            target = resolve(list_objects(page, tp), object_id, page_no)
            tp.close()
            raw.FPDFPageObj_Transform(target.handle, 1, 0, 0, 1, dx, dy)
            return _finish(doc, page)
        finally:
            doc.close()


def replace_text(
    data: bytes,
    page_no: int,
    object_id: str,
    new_text: str,
    font: str | None,
    size: float | None,
    warnings: list[str],
) -> tuple[bytes, TextFallback | None]:
    new_text = new_text.replace("\r\n", "\n").replace("\n", " ")
    with pikepdf.open(io.BytesIO(data)) as pdf:
        pk_page = pdf.pages[page_no - 1] if page_no <= len(pdf.pages) else None
        with pdfium_lock:
            doc, page = _with_page(data, page_no)
            try:
                return _replace(
                    doc, page, pk_page, page_no, object_id, new_text, font, size, warnings
                )
            finally:
                doc.close()


def _replace(
    doc: pdfium.PdfDocument,
    page: pdfium.PdfPage,
    pk_page: pikepdf.Page | None,
    page_no: int,
    object_id: str,
    new_text: str,
    font: str | None,
    size: float | None,
    warnings: list[str],
) -> tuple[bytes, TextFallback | None]:
    tp = page.get_textpage()
    target = resolve(list_objects(page, tp), object_id, page_no)
    if target.kind != "text":
        raise ApiError(422, "not_text", f"Object {object_id} is a {target.kind}, not a text run")
    matrix = get_matrix(target.handle)
    a, b, c, d, _, _ = matrix
    scale = math.sqrt(abs(a * d - b * c)) or 1.0
    tf_size = size / scale if size is not None else target.font_size
    r, g, bl, al = (ctypes.c_uint() for _ in range(4))
    raw.FPDFPageObj_GetFillColor(target.handle, r, g, bl, al)
    render_mode = raw.FPDFTextObj_GetTextRenderMode(target.handle)
    index = target.index

    reuse = (
        font is None
        and new_text != ""
        and target.font_embedded
        and pk_page is not None
        and font_covers(pk_page, target.font, new_text)
    )
    if reuse:
        pdf_font = raw.FPDFTextObj_GetFont(target.handle)
        new = raw.FPDFPageObj_CreateTextObj(doc, pdf_font, ctypes.c_float(tf_size))
        units = (ctypes.c_ushort * (len(new_text.encode("utf-16-le")) // 2 + 1))(
            *memoryview(new_text.encode("utf-16-le")).cast("H"), 0
        )
        ok = new and raw.FPDFText_SetText(new, units)
        if ok:
            raw.FPDFPageObj_SetMatrix(new, raw.FS_MATRIX(*matrix))
            raw.FPDFPageObj_SetFillColor(new, r, g, bl, al)
            if render_mode >= 0:
                raw.FPDFTextObj_SetTextRenderMode(new, render_mode)
            raw.FPDFPage_InsertObjectAtIndex(page, new, index + 1)
            # Read the text back through the font's ToUnicode map: it must say what we asked for.
            check = page.get_textpage()
            ok = text_of(new, check) == new_text
            check.close()
            if ok:
                tp.close()
                raw.FPDFPage_RemoveObject(page, target.handle)
                raw.FPDFPageObj_Destroy(target.handle)
                return _finish(doc, page), None
            raw.FPDFPage_RemoveObject(page, new)
        if new:
            raw.FPDFPageObj_Destroy(new)

    tp.close()
    raw.FPDFPage_RemoveObject(page, target.handle)
    raw.FPDFPageObj_Destroy(target.handle)
    data = _finish(doc, page)
    if new_text == "":
        return data, None
    if font is not None:
        family, style = font, "regular"
    else:
        family, style = fallback_family(target.font)
        reason = "is not embedded" if not target.font_embedded else "lacks some of the characters"
        warnings.append(
            f"Page {page_no}: the original font {target.font or '(unnamed)'} {reason}; "
            f"the new text uses {family} instead"
        )
    color = f"#{r.value:02x}{g.value:02x}{bl.value:02x}"
    return data, TextFallback(matrix, family, style, tf_size, color, new_text)
