import io
import json
import os
import shutil
import stat
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pikepdf
import pypdfium2 as pdfium
import pytest

from pdfstudio.convert.libreoffice import build_command, profile_xcu
from tests.office import EXPECTED, FIXTURES, fill_template, post_file
from tests.pdfcheck import assert_valid_pdf

pytestmark = pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice not installed")


def _pages(data: bytes) -> int:
    with pikepdf.open(io.BytesIO(data)) as pdf:
        return len(pdf.pages)


def _text(data: bytes) -> str:
    doc = pdfium.PdfDocument(data)
    return "\n".join(doc[i].get_textpage().get_text_range() for i in range(len(doc)))


@pytest.mark.parametrize("name", sorted(EXPECTED["pages"]))
def test_fixture_converts_with_expected_page_count(client, name) -> None:
    res = post_file(client, name, (FIXTURES / name).read_bytes())
    assert res.status_code == 200, res.text
    assert res.headers["content-type"] == "application/pdf"
    assert_valid_pdf(res.content)  # qpdf --check, PDFium render, every font embedded
    assert _pages(res.content) == EXPECTED["pages"][name]


def test_text_content_survives(client) -> None:
    res = post_file(client, "notes.txt", (FIXTURES / "notes.txt").read_bytes())
    text = _text(res.content)
    assert "Plain text notes" in text and "Ελληνικά" in text and "中文" in text


def test_missing_fonts_reported(client) -> None:
    res = post_file(client, "fonts.docx", (FIXTURES / "fonts.docx").read_bytes())
    assert res.status_code == 200
    warnings = json.loads(res.headers["x-warnings"])
    assert any("'Zq Nonexistent Display' is not installed" in w for w in warnings), warnings
    assert any("'Calibri' is not installed; 'Carlito' was used instead" in w for w in warnings), (
        warnings
    )


def test_corrupt_docx_is_client_error(client) -> None:
    res = post_file(client, "corrupt.docx", (FIXTURES / "corrupt.docx").read_bytes())
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "corrupt_file"


def test_password_docx_is_client_error(client) -> None:
    res = post_file(client, "password.docx", (FIXTURES / "password.docx").read_bytes())
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "password_protected"


def test_encrypted_odf_is_client_error(client, tmp_path) -> None:
    src = FIXTURES / "report.odt"
    dest = tmp_path / "enc.odt"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dest, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "META-INF/manifest.xml":
                data = data.replace(
                    b"</manifest:manifest>", b"<manifest:encryption-data/></manifest:manifest>"
                )
            zout.writestr(info, data)
    res = post_file(client, "enc.odt", dest.read_bytes())
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "password_protected"


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("report.xlsx", (FIXTURES / "simple.docx").read_bytes()),  # content and extension disagree
        ("doc.docx", b"just some text, not a zip"),
        ("notes.txt", b"binary\x00data"),
        ("image.docx", b"\x89PNG\r\n\x1a\n...."),
        (
            "archive.docx",
            (lambda b: (zipfile.ZipFile(b, "w").writestr("a.txt", "x"), b.getvalue())[1])(
                io.BytesIO()
            ),
        ),
    ],
)
def test_wrong_type_rejected(client, name, data) -> None:
    res = post_file(client, name, data)
    assert res.status_code == 415, res.text
    assert res.json()["error"]["code"] == "unsupported_media_type"


def test_zip_bomb_rejected(client, monkeypatch) -> None:
    from pdfstudio.settings import settings

    monkeypatch.setattr(settings, "max_zip_uncompressed_mb", 0)
    res = post_file(client, "simple.docx", (FIXTURES / "simple.docx").read_bytes())
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "unsafe_file"


def test_macros_are_not_executed(client, tmp_path) -> None:
    marker = tmp_path / "MACRO_RAN"
    doc = fill_template("macro-template.odt", tmp_path / "m.odt", {"@@MARKER@@": str(marker)})
    res = post_file(client, "m.odt", doc.read_bytes())
    assert res.status_code == 200, res.text
    time.sleep(0.5)
    assert not marker.exists()
    assert any("macros" in w for w in json.loads(res.headers["x-warnings"]))


def test_links_are_not_followed(client, tmp_path) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET-LINKED-CONTENT")
    hits: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            hits.append(self.path)
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        doc = fill_template(
            "linked-template.odt",
            tmp_path / "l.odt",
            {
                "@@LINKED_FILE@@": secret.as_uri(),
                "@@IMAGE_URL@@": f"http://127.0.0.1:{server.server_port}/x.png",
            },
        )
        res = post_file(client, "l.odt", doc.read_bytes())
    finally:
        server.shutdown()
    assert res.status_code == 200, res.text
    text = _text(res.content)
    assert "Linked content follows" in text
    assert "TOP-SECRET" not in text
    assert hits == []


def _alive(pid: int) -> bool:
    """True if the process exists and is not a zombie waiting for init to reap it."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return True
    return state != "Z"


def test_timeout_kills_process_tree(client, tmp_path, monkeypatch) -> None:
    from pdfstudio.settings import settings

    pidfile = tmp_path / "child.pid"
    fake = tmp_path / "fake-soffice"
    fake.write_text(f"#!/bin/sh\nsleep 300 &\necho $! > {pidfile}\nsleep 300\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(settings, "soffice_path", str(fake))
    monkeypatch.setattr(settings, "convert_timeout_s", 2)
    started = time.monotonic()
    res = post_file(client, "simple.docx", (FIXTURES / "simple.docx").read_bytes())
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "conversion_timeout"
    assert time.monotonic() - started < 15
    child = int(pidfile.read_text())
    for _ in range(50):
        if not _alive(child):
            break
        time.sleep(0.1)
    else:
        pytest.fail("child process survived the timeout")


def test_concurrent_conversions_do_not_collide(client) -> None:
    names = ["simple.docx", "budget.xlsx", "slides.pptx", "report.odt"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda n: post_file(client, n, (FIXTURES / n).read_bytes()), names))
    for name, res in zip(names, results, strict=True):
        assert res.status_code == 200, (name, res.text)
        assert _pages(res.content) == EXPECTED["pages"][name]


def test_slow_conversion_becomes_a_job(client, monkeypatch) -> None:
    from pdfstudio.settings import settings

    monkeypatch.setattr(settings, "sync_job_limit_s", 0)
    res = post_file(client, "slides.pptx", (FIXTURES / "slides.pptx").read_bytes())
    assert res.status_code == 202
    body = res.json()
    assert body["status"] in ("queued", "running")
    for _ in range(120):
        status = client.get(body["status_url"]).json()
        if status["status"] in ("done", "failed"):
            break
        time.sleep(0.25)
    assert status["status"] == "done", status
    pdf = client.get(status["result_url"])
    assert pdf.status_code == 200
    assert _pages(pdf.content) == 3
    assert client.get(status["result_url"]).status_code == 404  # results are handed out once


def test_failed_job_reports_error(client, monkeypatch) -> None:
    from pdfstudio.settings import settings

    monkeypatch.setattr(settings, "sync_job_limit_s", 0)
    monkeypatch.setattr(settings, "soffice_path", "/nonexistent/soffice")
    res = post_file(client, "simple.docx", (FIXTURES / "simple.docx").read_bytes())
    job = res.json()
    for _ in range(40):
        status = client.get(job["status_url"]).json()
        if status["status"] == "failed":
            break
        time.sleep(0.1)
    assert status["error"]["code"] == "converter_unavailable"


def test_unknown_job(client) -> None:
    res = client.get("/api/v1/jobs/does-not-exist")
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "job_not_found"


def test_profile_and_command_are_locked_down(tmp_path) -> None:
    xcu = profile_xcu()
    for needle in (
        '"MacroSecurityLevel"',
        "<value>3</value>",
        '"DisableMacrosExecution"',
        '"BlockUntrustedRefererLinks"',
    ):
        assert needle in xcu
    cmd = build_command("soffice", tmp_path / "p", tmp_path / "in.docx", tmp_path / "out", "docx")
    assert isinstance(cmd, list)
    assert f"-env:UserInstallation={(tmp_path / 'p').as_uri()}" in cmd
    assert "--headless" in cmd and "--norestore" in cmd
    assert any(a.startswith("pdf:writer_pdf_Export:") and "EmbedStandardFonts" in a for a in cmd)


def test_job_dirs_are_removed(client) -> None:
    import tempfile
    from pathlib import Path

    before = set(Path(tempfile.gettempdir()).glob("pdfstudio-job-*"))
    post_file(client, "simple.docx", (FIXTURES / "simple.docx").read_bytes())
    post_file(client, "corrupt.docx", (FIXTURES / "corrupt.docx").read_bytes())
    assert set(Path(tempfile.gettempdir()).glob("pdfstudio-job-*")) == before
