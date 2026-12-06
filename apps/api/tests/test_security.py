"""M5 security tests: every upload endpoint, checked the same way.

The spec's security list (oversize upload, wrong magic bytes, path traversal in file names,
LibreOffice timeout kill) is covered per endpoint here; the LibreOffice-specific checks
(timeout kill, macros, links, zip bombs, profile lock-down) live in test_convert.py.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from pdfstudio.main import app
from pdfstudio.security_headers import API_CSP
from pdfstudio.settings import settings
from tests.conftest import make_image
from tests.editkit import fixture
from tests.office import FIXTURES as OFFICE

PDF = fixture("simple.pdf")
DOCX = (OFFICE / "simple.docx").read_bytes()
PNG = make_image("PNG")
NOT_A_FILE_WE_TAKE = b"MZ\x90\x00" + b"\x00" * 200  # a Windows executable header
HAS_SOFFICE = shutil.which("soffice") is not None

Post = Callable[[TestClient, str, bytes], Any]


def _post_images(c: TestClient, name: str, data: bytes) -> Any:
    return c.post("/api/v1/pdf/create/from-images", files=[("files", (name, data, "image/png"))])


def _post_office(c: TestClient, name: str, data: bytes) -> Any:
    return c.post("/api/v1/pdf/convert/office", files=[("file", (name, data, "application/x"))])


def _post_edit(path: str, form: dict[str, str] | None = None) -> Post:
    def post(c: TestClient, name: str, data: bytes) -> Any:
        return c.post(
            f"/api/v1/pdf/edit/{path}",
            files=[("file", (name, data, "application/pdf"))],
            data=form or {},
        )

    return post


def _post_attachment(c: TestClient, name: str, data: bytes) -> Any:
    """An image attachment for add_image, on a valid PDF."""
    ops = [{"op": "add_image", "page": 1, "x": 10, "y": 10, "width": 50, "height": 50, "image": 0}]
    return c.post(
        "/api/v1/pdf/edit/apply",
        files=[
            ("file", ("in.pdf", PDF, "application/pdf")),
            ("attachments", (name, data, "image/png")),
        ],
        data={"operations": json.dumps(ops)},
    )


def _post_documents(c: TestClient, name: str, data: bytes) -> Any:
    return c.post("/api/v1/documents", files=[("file", (name, data, "application/pdf"))])


ROTATE = json.dumps([{"op": "rotate_pages", "pages": [1], "degrees": 90}])

# (id, poster, a valid upload, the success status)
ENDPOINTS: list[tuple[str, Post, bytes, int]] = [
    ("create-from-images", _post_images, PNG, 200),
    ("edit-inspect", _post_edit("inspect"), PDF, 200),
    ("edit-render", _post_edit("render"), PDF, 200),
    ("edit-apply", _post_edit("apply", {"operations": ROTATE}), PDF, 200),
    ("edit-apply-attachment", _post_attachment, PNG, 200),
    ("documents", _post_documents, PDF, 201),
]
if HAS_SOFFICE:
    ENDPOINTS.append(("convert-office", _post_office, DOCX, 200))

ids = [e[0] for e in ENDPOINTS]


def _job_dirs() -> set[Path]:
    tmp = Path(tempfile.gettempdir())
    return set(tmp.glob("pdfstudio-job-*")) | set(tmp.glob("pdfstudio-edit-*"))


@pytest.mark.parametrize(("name", "post", "good", "ok"), ENDPOINTS, ids=ids)
def test_wrong_magic_bytes_rejected(client, name, post, good, ok) -> None:
    # The extension claims the right type; the content is an executable.
    filename = "file.pdf" if good is PDF else "file.png" if good is PNG else "file.docx"
    res = post(client, filename, NOT_A_FILE_WE_TAKE)
    assert res.status_code == 415, res.text
    assert res.json()["error"]["code"] == "unsupported_media_type"


@pytest.mark.parametrize(("name", "post", "good", "ok"), ENDPOINTS, ids=ids)
def test_oversize_rejected(client, monkeypatch, name, post, good, ok) -> None:
    monkeypatch.setattr(settings, "max_upload_mb", 1)
    res = post(client, "big.bin", good + b"\0" * (2 * 1024 * 1024))
    assert res.status_code == 413, res.text
    assert res.json()["error"]["code"] == "payload_too_large"


HOSTILE_NAMES = [
    "../../../../tmp/pdfstudio-escape.bin",
    "..\\..\\..\\windows\\pdfstudio-escape.bin",
    "\"; filename*=UTF-8''evil.html; x=\"",
    "/etc/passwd",
    "a" * 2000,
    "nul\x00byte.pdf",
]


@pytest.mark.parametrize(("name", "post", "good", "ok"), ENDPOINTS, ids=ids)
def test_hostile_file_names_are_never_used(client, name, post, good, ok) -> None:
    escape = Path(tempfile.gettempdir()) / "pdfstudio-escape.bin"
    before = _job_dirs()
    # The converter checks that the extension matches the content, so keep a real one there.
    suffix = ".docx" if name == "convert-office" else ""
    for hostile in HOSTILE_NAMES:
        res = post(client, hostile + suffix, good)
        assert res.status_code == ok, (hostile, res.text)
        disposition = res.headers.get("content-disposition", "")
        assert "evil" not in disposition and "passwd" not in disposition
        assert "escape" not in disposition
    assert not escape.exists()
    assert _job_dirs() == before


@pytest.mark.parametrize(("name", "post", "good", "ok"), ENDPOINTS, ids=ids)
def test_temp_files_removed_after_success_and_failure(client, name, post, good, ok) -> None:
    before = _job_dirs()
    assert post(client, "a", good).status_code == ok
    assert post(client, "b", NOT_A_FILE_WE_TAKE).status_code == 415
    truncated = post(client, "c", good[: len(good) // 3])
    # Hand-off only stores the file; the editor checks it when it opens.
    expected_ok = name == "documents"
    assert (truncated.status_code < 400) == expected_ok, truncated.text
    assert _job_dirs() == before


def test_security_headers_on_every_kind_of_response(client) -> None:
    responses = [
        client.get("/api/v1/health"),  # JSON
        client.post("/api/v1/pdf/create/blank", json={"page_size": "A4"}),  # PDF
        _post_edit("render")(client, "x.pdf", PDF),  # PNG
        client.get("/api/v1/jobs/nope"),  # error
        client.get("/api/v1/no-such-route"),  # 404 from the router
    ]
    for res in responses:
        assert res.headers["x-content-type-options"] == "nosniff", res.url
        assert res.headers["content-security-policy"] == API_CSP, res.url
        assert res.headers["cache-control"] == "no-store", res.url
        assert res.headers["referrer-policy"] == "no-referrer", res.url


def test_size_limit_rejection_also_has_headers(client, monkeypatch) -> None:
    monkeypatch.setattr(settings, "max_upload_mb", 1)
    res = _post_documents(client, "x.pdf", PDF + b"\0" * (2 * 1024 * 1024))
    assert res.status_code == 413
    assert res.headers["x-content-type-options"] == "nosniff"


def test_docs_page_has_no_csp_but_keeps_nosniff(client) -> None:
    res = client.get("/api/v1/docs")
    assert res.status_code == 200
    assert "content-security-policy" not in res.headers
    assert res.headers["x-content-type-options"] == "nosniff"


def test_cors_allows_only_configured_origins(client) -> None:
    allowed = settings.cors_origins[0]
    ok = client.get("/api/v1/health", headers={"Origin": allowed})
    assert ok.headers.get("access-control-allow-origin") == allowed
    evil = client.get("/api/v1/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in evil.headers
    pre = client.options(
        "/api/v1/documents",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in pre.headers


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/documents/..%2F..%2F..%2Fetc%2Fpasswd",
        "/api/v1/documents/%2e%2e",
        "/api/v1/documents/" + "A" * 22,
        "/api/v1/jobs/..%2F..%2Fetc%2Fpasswd",
        "/api/v1/jobs/" + "0" * 32 + "/result",
    ],
)
def test_ids_cannot_reach_other_files(client, path) -> None:
    res = client.get(path)
    assert res.status_code == 404
    assert res.headers["content-type"].startswith("application/json")
    assert "root:" not in res.text


def test_handoff_ids_are_unguessable(client) -> None:
    made = [_post_documents(client, "x.pdf", PDF).json()["id"] for _ in range(20)]
    assert len(set(made)) == 20
    assert all(len(i) >= 22 for i in made)  # 128 bits, URL-safe base64


def test_internal_errors_leak_nothing(monkeypatch) -> None:
    from pdfstudio.create import router as create_router

    def boom(*_: Any, **__: Any) -> bytes:
        raise RuntimeError("secret /tmp/pdfstudio-job-abc/upload-0000.bin traceback")

    monkeypatch.setattr(create_router, "create_blank", boom)
    c = TestClient(app, raise_server_exceptions=False)
    res = c.post("/api/v1/pdf/create/blank", json={"page_size": "A4"})
    assert res.status_code == 500
    assert res.json() == {"error": {"code": "internal_error", "message": "Internal server error"}}
    assert res.headers["x-content-type-options"] == "nosniff"


def test_validation_errors_do_not_echo_uploaded_bytes(client) -> None:
    res = client.post(
        "/api/v1/pdf/edit/apply",
        files=[("file", ("x.pdf", PDF, "application/pdf"))],
        data={"operations": "not json <script>alert(1)</script>"},
    )
    assert res.status_code == 422
    assert res.headers["content-type"].startswith("application/json")
    assert "%PDF" not in res.text
