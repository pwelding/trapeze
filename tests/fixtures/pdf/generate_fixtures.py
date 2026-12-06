#!/usr/bin/env python3
"""Regenerate the PDF fixtures in this directory (edit engine tests).

    uv run --project apps/api python tests/fixtures/pdf/generate_fixtures.py

Fonts come from the system (Liberation, installed with fonts-liberation2). Output is
deterministic (ReportLab invariant mode, fixed IDs) so regenerating gives the same bytes.
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

import pikepdf
from PIL import Image
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

HERE = Path(__file__).resolve().parent
USER_PASSWORD = "fixture-password"
OWNER_PASSWORD = "fixture-owner"


def font_path(name: str) -> str:
    out = subprocess.run(["fc-match", "-f", "%{file}", name], capture_output=True, text=True)
    path = out.stdout.strip()
    if not path.endswith(name.replace(" ", "") + "-Regular.ttf") and "Liberation" in name:
        raise SystemExit(f"{name} not installed (got {path})")
    return path


def register() -> None:
    pdfmetrics.registerFont(TTFont("LiberationSans", font_path("Liberation Sans")))
    pdfmetrics.registerFont(TTFont("LiberationSerif", font_path("Liberation Serif")))


def new_canvas(
    buf: io.BytesIO, size=letter, title: str = "", font: str = "LiberationSans"
) -> canvas.Canvas:
    # initialFontName keeps ReportLab from adding an unused, non-embedded Helvetica.
    c = canvas.Canvas(buf, pagesize=size, invariant=1, initialFontName=font)
    if title:
        c.setTitle(title)
    return c


def simple() -> bytes:
    buf = io.BytesIO()
    c = new_canvas(buf, title="Simple fixture")
    c.setFont("LiberationSans", 24)
    c.drawString(72, 700, "Hello PDF Studio")
    c.setFont("LiberationSans", 12)
    c.drawString(72, 660, "Second line of text.")
    c.drawString(72, 640, "Quarterly total: 1234")
    c.setStrokeColorRGB(0.2, 0.3, 0.8)
    c.rect(72, 500, 200, 100)
    c.showPage()
    c.save()
    return buf.getvalue()


def multipage() -> bytes:
    buf = io.BytesIO()
    c = new_canvas(buf, size=A4, title="Multipage fixture")
    c.setAuthor("Fixture Author")
    c.setSubject("Edit engine tests")
    c.setKeywords("fixture, pdf, multipage")
    for n in range(1, 6):
        key = f"page{n}"
        c.bookmarkPage(key)
        c.addOutlineEntry(f"Chapter {n}", key, level=0)
        c.setFont("LiberationSerif", 28)
        c.drawString(72, 760, f"Page {n}")
        c.setFont("LiberationSerif", 12)
        c.drawString(72, 730, f"Body text on page {n}.")
        if n == 1:
            c.drawString(72, 700, "Go to page 3")
            c.linkRect("", "page3", (72, 695, 160, 712), relative=0, thickness=0)
        if n == 2:
            c.drawString(72, 700, "Visit example.org")
            c.linkURL("https://example.org/", (72, 695, 180, 712), relative=0, thickness=0)
        c.showPage()
    c.save()
    return buf.getvalue()


def no_embedded_fonts() -> bytes:
    buf = io.BytesIO()
    c = new_canvas(buf, title="Base-14 font fixture", font="Helvetica")
    c.setFont("Helvetica", 18)
    c.drawString(72, 700, "Standard font, not embedded")
    c.showPage()
    c.save()
    return buf.getvalue()


def form() -> bytes:
    buf = io.BytesIO()
    c = new_canvas(buf, title="Form fixture")
    c.setFont("LiberationSans", 14)
    c.drawString(72, 720, "Name:")
    c.acroForm.textfield(
        name="full_name", value="Ada", x=130, y=710, width=200, height=22, fontName="Helvetica"
    )
    c.showPage()
    c.save()
    return buf.getvalue()


def image() -> bytes:
    im = Image.new("RGB", (200, 100), (30, 60, 200))
    im.paste((220, 30, 30), (0, 0, 100, 50))
    png = io.BytesIO()
    im.save(png, "PNG")
    png.seek(0)
    buf = io.BytesIO()
    c = new_canvas(buf, title="Image fixture")
    c.drawImage(ImageReader(png), 72, 500, width=200, height=100)
    c.setFont("LiberationSans", 12)
    c.drawString(72, 480, "Caption under the image")
    c.showPage()
    c.save()
    return buf.getvalue()


def encrypt(data: bytes, user: str, owner: str, allow: pikepdf.Permissions | None = None) -> bytes:
    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(data)) as pdf:
        pdf.save(
            out,
            encryption=pikepdf.Encryption(user=user, owner=owner, R=6, allow=allow or pikepdf.Permissions()),
            static_id=True,  # fixtures only: fixed /ID so regeneration is reproducible
        )
    return out.getvalue()


def unsupported_encryption(data: bytes) -> bytes:
    """Encrypted file whose security handler is not /Standard (same byte length, so offsets hold)."""
    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(data)) as pdf:
        pdf.save(
            out,
            encryption=pikepdf.Encryption(user="", owner=OWNER_PASSWORD, R=4),
            object_stream_mode=pikepdf.ObjectStreamMode.disable,
            static_id=True,
        )
    raw = out.getvalue()
    assert raw.count(b"/Standard") == 1
    return raw.replace(b"/Standard", b"/Xtandard")


def malformed(data: bytes) -> bytes:
    """Broken cross-reference offset and a truncated tail; qpdf can rebuild it."""
    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(data)) as pdf:
        pdf.save(out, object_stream_mode=pikepdf.ObjectStreamMode.disable, deterministic_id=True)
    raw = out.getvalue()
    cut = raw.rindex(b"startxref")
    return raw[:cut] + b"startxref\n99999\n"


def unrecoverable() -> bytes:
    body = bytes((i * 37 + 11) % 251 for i in range(4000))
    return b"%PDF-1.7\n" + body.replace(b"obj", b"xbj")


def main() -> None:
    register()
    s = simple()
    files = {
        "simple.pdf": s,
        "multipage.pdf": multipage(),
        "no-embedded-fonts.pdf": no_embedded_fonts(),
        "form.pdf": form(),
        "image.pdf": image(),
        "encrypted.pdf": encrypt(s, USER_PASSWORD, OWNER_PASSWORD),
        "restricted.pdf": encrypt(
            s, "", OWNER_PASSWORD, pikepdf.Permissions(modify_other=False, modify_annotation=False,
                                                       modify_assembly=False, modify_form=False)
        ),
        "unsupported-encryption.pdf": unsupported_encryption(s),
        "malformed.pdf": malformed(s),
        "unrecoverable.pdf": unrecoverable(),
    }
    for name, data in files.items():
        (HERE / name).write_bytes(data)
        print(f"{name}: {len(data)} bytes")


if __name__ == "__main__":
    main()
