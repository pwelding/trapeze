"""Write one sample PDF per creation path into a directory (for pdf.js validation in CI)."""

from __future__ import annotations

import base64
import io
import shutil
import sys
import tempfile
from pathlib import Path

from PIL import Image

from pdfstudio.convert.detect import detect
from pdfstudio.convert.pipeline import run_conversion
from pdfstudio.create.blank import BlankRequest, create_blank
from pdfstudio.create.images import create_from_images
from pdfstudio.create.text import TextRequest, create_from_text


def _png(size: tuple[int, int], mode: str = "RGB") -> bytes:
    im = Image.new(mode, size, (40, 90, 200) if mode == "RGB" else (40, 90, 200, 128))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "blank-letter.pdf").write_bytes(create_blank(BlankRequest(page_size="Letter", pages=3)))
    uri = "data:image/png;base64," + base64.b64encode(_png((120, 60))).decode()
    md = (
        "# Heading\n\nText with **bold**, *italic* and `code`.\n\n- a\n- b\n\n"
        "| x | y |\n|---|---|\n| 1 | 2 |\n\n```\ncode block\n```\n\n"
        f"![img]({uri})\n\nΕλληνικά Русский 中文 日本語 한국어\n"
    )
    for fmt, content in (
        ("markdown", md),
        ("plain", "Plain text\n\nSecond paragraph"),
        ("html", "<h2>HTML</h2><p>para <b>b</b></p><ol><li>x</li></ol>"),
    ):
        data, _ = create_from_text(TextRequest(format=fmt, content=content))
        (out / f"text-{fmt}.pdf").write_bytes(data)
    work = out / "_images"
    work.mkdir(exist_ok=True)
    jpg = work / "a.jpg"
    Image.new("RGB", (64, 48), (200, 50, 50)).save(jpg, "JPEG")
    png = work / "b.png"
    png.write_bytes(_png((50, 50), "RGBA"))
    data, _ = create_from_images([(jpg, "a"), (png, "b")], "fit", "A4", "auto")
    (out / "images.pdf").write_bytes(data)
    for f in work.iterdir():
        f.unlink()
    work.rmdir()
    fixtures = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "office"
    for name in ("tables-images.docx", "budget.xlsx", "slides.pptx"):
        job = Path(tempfile.mkdtemp(prefix="pdfstudio-job-"))
        src = job / f"input.{name.rsplit('.', 1)[1]}"
        shutil.copy(fixtures / name, src)
        result = run_conversion(job, src, detect(src, name))
        (out / f"office-{name.replace('.', '-')}.pdf").write_bytes(result.data)
    print(f"wrote samples to {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
