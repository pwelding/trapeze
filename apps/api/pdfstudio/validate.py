"""Check every generated PDF before it is returned (CLAUDE.md: qpdf --check and a PDFium render)."""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

import pypdfium2 as pdfium

from .errors import ApiError
from .pdfium_lock import pdfium_lock

log = logging.getLogger(__name__)

QPDF_TIMEOUT_S = 60
# Small scale keeps the render cheap while still parsing and executing every page's content.
RENDER_SCALE = 0.1


class OutputValidationError(ApiError):
    def __init__(self, detail: str) -> None:
        super().__init__(500, "output_validation_failed", "The generated PDF failed validation")
        log.error("generated PDF failed validation: %s", detail)


def validate_pdf(data: bytes, password: str | None = None) -> None:
    """`password` opens an encrypted output; qpdf reads it from stdin, never from argv."""
    qpdf = shutil.which("qpdf")
    if qpdf is None:
        raise ApiError(500, "validator_unavailable", "qpdf is not installed on the server")
    with tempfile.TemporaryDirectory(prefix="pdfstudio-check-") as tmp:
        path = Path(tmp) / "out.pdf"
        path.write_bytes(data)
        argv = [qpdf, "--check"]
        if password:
            # Read from stdin: keeps it off the command line, and distro sandbox profiles for qpdf
            # may refuse to open arbitrary non-PDF files.
            argv.append("--password-file=-")
        argv.append(str(path))
        try:
            res = subprocess.run(  # noqa: S603 (fixed argv, no shell)
                argv,
                input=(password + "\n") if password else "",
                capture_output=True,
                text=True,
                timeout=QPDF_TIMEOUT_S,
            )
        except subprocess.TimeoutExpired as exc:
            raise OutputValidationError("qpdf --check timed out") from exc
    output = res.stdout + res.stderr
    if res.returncode != 0 or "WARNING" in output:
        raise OutputValidationError(f"qpdf --check exit {res.returncode}: {output[-2000:]}")
    try:
        with pdfium_lock:
            _render_all(data, password)
    except pdfium.PdfiumError as exc:
        raise OutputValidationError(f"PDFium could not render: {exc}") from exc


def _render_all(data: bytes, password: str | None) -> None:
    doc = pdfium.PdfDocument(data, password=password)
    try:
        for i in range(len(doc)):
            page = doc[i]
            page.render(scale=RENDER_SCALE)
            page.close()
    finally:
        doc.close()
