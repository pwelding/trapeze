"""Blank PDFs."""

from __future__ import annotations

import io

import pikepdf
from pydantic import Field

from .pages import PageSpec


class BlankRequest(PageSpec):
    pages: int = Field(default=1, ge=1, le=500)


def create_blank(req: BlankRequest) -> bytes:
    w, h = req.size_pt()
    pdf = pikepdf.new()
    for _ in range(req.pages):
        page = pdf.add_blank_page(page_size=(w, h))
        # /Contents is optional; an empty compressed stream makes some viewers warn.
        del page.obj["/Contents"]
    pdf.docinfo["/Creator"] = "PDF Studio"
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()
