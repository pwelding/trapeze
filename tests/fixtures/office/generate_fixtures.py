#!/usr/bin/env python3
"""Regenerate the office fixtures in this directory.

    uv run --project apps/api python tests/fixtures/office/generate_fixtures.py

Needs LibreOffice (soffice) for the formats derived by conversion. Expected page counts
live in expected.json, next to the files, and are checked by the conversion tests.
"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from msoffcrypto.format.ooxml import OOXMLFile
from docx import Document
from docx.enum.text import WD_BREAK
from docx.shared import Inches, Pt
from openpyxl import Workbook
from PIL import Image
from pptx import Presentation
from pptx.util import Inches as PInches

HERE = Path(__file__).resolve().parent
PASSWORD = "fixture-password"


def png() -> io.BytesIO:
    im = Image.new("RGB", (240, 120), (40, 90, 200))
    im.paste((220, 30, 30), (0, 0, 120, 60))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    buf.seek(0)
    return buf


def simple_docx(path: Path) -> None:
    doc = Document()
    doc.add_heading("Simple document", level=1)
    doc.add_paragraph("A short paragraph of body text for conversion tests.")
    doc.add_paragraph("Ελληνικά, Русский, 中文.")
    doc.save(path)


def tables_images_docx(path: Path) -> None:
    doc = Document()
    doc.add_heading("Quarterly figures", level=1)
    table = doc.add_table(rows=5, cols=3)
    table.style = "Table Grid"
    for r in range(5):
        for c in range(3):
            table.cell(r, c).text = "Header" if r == 0 else f"R{r}C{c}"
    doc.add_paragraph()
    doc.add_picture(png(), width=Inches(3))
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    doc.add_heading("Second page", level=2)
    doc.add_paragraph("Text after an explicit page break.")
    doc.save(path)


def fonts_docx(path: Path) -> None:
    doc = Document()
    for font in ("Calibri", "Zq Nonexistent Display"):
        run = doc.add_paragraph().add_run(f"This line asks for {font}.")
        run.font.name = font
        run.font.size = Pt(14)
    doc.save(path)


def xlsx(path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append(["Item", "Q1", "Q2"])
    for i in range(10):
        ws.append([f"Line {i}", i * 10, i * 12])
    ws2 = wb.create_sheet("Detail")
    ws2.append(["Note"])
    ws2.append(["Second sheet prints on its own page"])
    wb.save(path)


def pptx(path: Path) -> None:
    prs = Presentation()
    for i in range(3):
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = f"Slide {i + 1}"
        slide.placeholders[1].text = "Point one\nPoint two"
    prs.slides[0].shapes.add_picture(png(), PInches(5), PInches(4), width=PInches(2))
    prs.save(path)


def soffice_convert(src: Path, fmt: str, dest: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        profile = Path(tmp) / "profile"
        subprocess.run(  # noqa: S603
            [shutil.which("soffice") or "soffice", "--headless", "--norestore",
             f"-env:UserInstallation={profile.as_uri()}", "--convert-to", fmt,
             "--outdir", tmp, str(src)],
            check=True, capture_output=True, timeout=120,
        )
        out = next(p for p in Path(tmp).iterdir() if p.is_file())
        shutil.move(out, dest)


def encrypt(src: Path, dest: Path) -> None:
    with src.open("rb") as fin, dest.open("wb") as fout:
        office = OOXMLFile(fin)
        office.encrypt(PASSWORD, fout)


ODF_MANIFEST = """<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">
 <manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/>
 <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
{extra}
</manifest:manifest>"""

ODF_NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:xlink="http://www.w3.org/1999/xlink" '
    'xmlns:script="urn:oasis:names:tc:opendocument:xmlns:script:1.0" '
    'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
    'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"'
)


def write_odt(path: Path, content_body: str, scripts: str = "", extra_files: dict[str, str] | None = None,
              extra_manifest: str = "") -> None:
    content = (
        f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {ODF_NS} office:version="1.2">'
        f"{scripts}<office:body><office:text>{content_body}</office:text></office:body></office:document-content>"
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/vnd.oasis.opendocument.text")
        z.writestr("content.xml", content, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("META-INF/manifest.xml", ODF_MANIFEST.format(extra=extra_manifest), compress_type=zipfile.ZIP_DEFLATED)
        for name, data in (extra_files or {}).items():
            z.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)


MARKER_PLACEHOLDER = "@@MARKER@@"


def macro_odt(path: Path) -> None:
    """ODT whose OnLoad event runs a Basic macro that writes a marker file.

    The marker path is a placeholder that tests replace (same length padding is not needed
    because content.xml is rewritten by the test helper)."""
    module = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE script:module PUBLIC "-//OpenOffice.org//DTD OfficeDocument 1.0//EN" "module.dtd">
<script:module xmlns:script="http://openoffice.org/2000/script" script:name="Module1" script:language="StarBasic">
Sub Main
  Dim n As Integer
  n = FreeFile()
  Open "{MARKER_PLACEHOLDER}" For Output As #n
  Print #n, "macro ran"
  Close #n
End Sub
</script:module>"""
    xlb = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE library:library PUBLIC "-//OpenOffice.org//DTD OfficeDocument 1.0//EN" "library.dtd">
<library:library xmlns:library="http://openoffice.org/2000/library" library:name="Standard" library:readonly="false" library:passwordprotected="false">
 <library:element library:name="Module1"/>
</library:library>"""
    xlc = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE library:libraries PUBLIC "-//OpenOffice.org//DTD OfficeDocument 1.0//EN" "libraries.dtd">
<library:libraries xmlns:library="http://openoffice.org/2000/library" xmlns:xlink="http://www.w3.org/1999/xlink">
 <library:library library:name="Standard" library:link="false"/>
</library:libraries>"""
    scripts = (
        '<office:scripts><office:event-listeners>'
        '<script:event-listener script:language="ooo:script" script:event-name="dom:load" '
        'xlink:href="vnd.sun.star.script:Standard.Module1.Main?language=Basic&amp;location=document" xlink:type="simple"/>'
        "</office:event-listeners></office:scripts>"
    )
    extra = (
        ' <manifest:file-entry manifest:full-path="Basic/script-lc.xml" manifest:media-type="text/xml"/>\n'
        ' <manifest:file-entry manifest:full-path="Basic/Standard/script-lb.xml" manifest:media-type="text/xml"/>\n'
        ' <manifest:file-entry manifest:full-path="Basic/Standard/Module1.xml" manifest:media-type="text/xml"/>'
    )
    write_odt(path, "<text:p>Document with an OnLoad macro.</text:p>", scripts,
              {"Basic/script-lc.xml": xlc, "Basic/Standard/script-lb.xml": xlb, "Basic/Standard/Module1.xml": module},
              extra)


def linked_odt(path: Path) -> None:
    """ODT with a section linked to a local file and an image linked by URL (both placeholders)."""
    body = (
        "<text:p>Linked content follows.</text:p>"
        '<text:section text:name="Linked"><text:section-source xlink:href="@@LINKED_FILE@@" '
        'xlink:type="simple" text:filter-name="Text (encoded)"/><text:p>stale copy</text:p></text:section>'
        '<text:p><draw:frame draw:name="img" svg:width="2cm" svg:height="1cm"><draw:image xlink:href="@@IMAGE_URL@@" '
        'xlink:type="simple" xlink:show="embed" xlink:actuate="onLoad"/></draw:frame></text:p>'
    )
    write_odt(path, body)


def main() -> None:
    expected: dict[str, int | None] = {}
    simple_docx(HERE / "simple.docx")
    expected["simple.docx"] = 1
    tables_images_docx(HERE / "tables-images.docx")
    expected["tables-images.docx"] = 2
    fonts_docx(HERE / "fonts.docx")
    expected["fonts.docx"] = 1
    xlsx(HERE / "budget.xlsx")
    expected["budget.xlsx"] = 2
    pptx(HERE / "slides.pptx")
    expected["slides.pptx"] = 3
    (HERE / "notes.txt").write_text("Plain text notes\n\nΕλληνικά Русский 中文 日本語\n", encoding="utf-8")
    expected["notes.txt"] = 1
    soffice_convert(HERE / "tables-images.docx", "odt", HERE / "report.odt")
    expected["report.odt"] = 2
    soffice_convert(HERE / "tables-images.docx", "doc", HERE / "legacy.doc")
    expected["legacy.doc"] = 2
    soffice_convert(HERE / "simple.docx", "rtf", HERE / "letter.rtf")
    expected["letter.rtf"] = 1
    soffice_convert(HERE / "budget.xlsx", "ods", HERE / "budget.ods")
    expected["budget.ods"] = 2
    soffice_convert(HERE / "slides.pptx", "odp", HERE / "slides.odp")
    expected["slides.odp"] = 3
    data = (HERE / "simple.docx").read_bytes()
    (HERE / "corrupt.docx").write_bytes(data[: len(data) // 2])
    encrypt(HERE / "simple.docx", HERE / "password.docx")
    macro_odt(HERE / "macro-template.odt")
    linked_odt(HERE / "linked-template.odt")
    (HERE / "expected.json").write_text(json.dumps({"pages": expected, "password": PASSWORD}, indent=2) + "\n")
    print("fixtures written to", HERE)


if __name__ == "__main__":
    main()
