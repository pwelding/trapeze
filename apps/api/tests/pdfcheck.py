"""Validation every generated PDF must pass (CLAUDE.md): qpdf --check and a PDFium render."""

from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
from pathlib import Path

import pikepdf
import pypdfium2 as pdfium

QPDF = shutil.which("qpdf")


def qpdf_check(data: bytes) -> None:
    assert QPDF, "qpdf is required for tests (apt-get install qpdf)"
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(data)
        f.flush()
        res = subprocess.run([QPDF, "--check", f.name], capture_output=True, text=True)  # noqa: S603
    assert res.returncode == 0, f"qpdf --check failed:\n{res.stdout}\n{res.stderr}"
    assert "WARNING" not in res.stdout + res.stderr, res.stdout + res.stderr


def render_all(data: bytes, scale: float = 0.5) -> list:
    pdf = pdfium.PdfDocument(data)
    images = []
    for i in range(len(pdf)):
        page = pdf[i]
        images.append(page.render(scale=scale).to_pil())
    return images


def fonts_embedded(data: bytes) -> list[str]:
    """Return names of fonts that are NOT embedded (should be empty)."""
    missing = []
    with pikepdf.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            res = page.obj.get("/Resources")
            fonts = res.get("/Font") if res is not None else None
            if fonts is None:
                continue
            for _, font in fonts.items():
                target = font
                if font.get("/Subtype") == "/Type0":
                    target = font["/DescendantFonts"][0]
                desc = target.get("/FontDescriptor")
                if desc is None or not any(
                    k in desc for k in ("/FontFile", "/FontFile2", "/FontFile3")
                ):
                    missing.append(str(font.get("/BaseFont")))
    return missing


def assert_valid_pdf(data: bytes, pages: int | None = None) -> list:
    assert data.startswith(b"%PDF-")
    qpdf_check(data)
    images = render_all(data)
    if pages is not None:
        assert len(images) == pages
    assert not fonts_embedded(data), fonts_embedded(data)
    return images


def save_debug(data: bytes, name: str) -> None:
    out = Path(tempfile.gettempdir()) / "pdfstudio-test-output"
    out.mkdir(exist_ok=True)
    (out / name).write_bytes(data)
