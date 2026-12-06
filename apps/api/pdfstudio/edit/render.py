"""edit.render: one page as PNG, for previews and thumbnails."""

from __future__ import annotations

import io

import pypdfium2 as pdfium

from ..errors import ApiError
from ..pdfium_lock import pdfium_lock

MIN_SCALE, MAX_SCALE = 0.1, 4.0
MAX_PIXELS = 40_000_000


def render_page(data: bytes, page_no: int, scale: float) -> bytes:
    if not MIN_SCALE <= scale <= MAX_SCALE:
        raise ApiError(422, "invalid_request", f"scale must be between {MIN_SCALE} and {MAX_SCALE}")
    with pdfium_lock:
        doc = pdfium.PdfDocument(data)
        try:
            if page_no > len(doc):
                raise ApiError(
                    422,
                    "page_out_of_range",
                    f"Page {page_no} does not exist (document has {len(doc)})",
                )
            doc.init_forms()
            page = doc[page_no - 1]
            w, h = page.get_size()
            if w * scale * h * scale > MAX_PIXELS:
                raise ApiError(
                    422,
                    "image_too_large",
                    "The rendered page would be too large; use a smaller scale",
                )
            image = page.render(scale=scale, may_draw_forms=True).to_pil()
            page.close()
        finally:
            doc.close()
    buf = io.BytesIO()
    image.save(buf, "PNG", optimize=False, compress_level=6)
    return buf.getvalue()
