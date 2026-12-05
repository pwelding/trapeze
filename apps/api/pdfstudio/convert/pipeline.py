"""Office document to PDF: detect, convert in isolation, check, validate."""

from __future__ import annotations

import io
import shutil
from pathlib import Path

import pikepdf

from ..errors import ApiError
from ..jobs import JobResult
from ..settings import settings
from ..validate import validate_pdf
from .detect import Detected, requested_fonts
from .fonts import substitution_warnings
from .libreoffice import convert


def run_conversion(work: Path, src: Path, det: Detected) -> JobResult:
    """Runs in a worker thread. Owns `work` and always deletes it."""
    try:
        warnings = list(det.warnings)
        warnings += substitution_warnings(requested_fonts(src, det))
        result = convert(src, det.kind, work)
        try:
            with pikepdf.open(io.BytesIO(result.pdf)) as pdf:
                pages = len(pdf.pages)
        except pikepdf.PdfError as exc:
            raise ApiError(
                422, "conversion_failed", "The converter produced an unreadable PDF"
            ) from exc
        if pages > settings.max_pages:
            raise ApiError(
                422,
                "too_many_pages",
                f"The PDF would have {pages} pages; limit is {settings.max_pages}",
            )
        validate_pdf(result.pdf)
        return JobResult(result.pdf, warnings, "converted.pdf")
    finally:
        shutil.rmtree(work, ignore_errors=True)
