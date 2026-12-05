import tempfile
from pathlib import Path

from pdfstudio.uploads import sniff
from tests.conftest import make_image

IMAGES = "/api/v1/pdf/create/from-images"


def _job_dirs() -> set[Path]:
    return set(Path(tempfile.gettempdir()).glob("pdfstudio-job-*"))


def test_sniff() -> None:
    assert sniff(b"\xff\xd8\xff\xe0rest") == "jpeg"
    assert sniff(b"\x89PNG\r\n\x1a\nrest") == "png"
    assert sniff(b"II*\x00") == "tiff"
    assert sniff(b"MM\x00*") == "tiff"
    assert sniff(b"%PDF-1.7") == "pdf"
    assert sniff(b"GIF89a") is None


def test_oversize_rejected_by_content_length(client, monkeypatch) -> None:
    from pdfstudio.settings import settings

    monkeypatch.setattr(settings, "max_upload_mb", 1)
    big = make_image("PNG", size=(10, 10)) + b"\0" * (2 * 1024 * 1024)
    res = client.post(IMAGES, files=[("files", ("big.png", big, "image/png"))])
    assert res.status_code == 413
    assert res.json()["error"]["code"] == "payload_too_large"


def test_oversize_rejected_when_streamed_without_length(client, monkeypatch) -> None:
    from pdfstudio.settings import settings

    monkeypatch.setattr(settings, "max_upload_mb", 1)

    def chunks():
        for _ in range(40):
            yield b"x" * 65536

    res = client.post(
        "/api/v1/pdf/create/from-text",
        content=chunks(),
        headers={"content-type": "application/json"},
    )
    assert res.status_code == 413


def test_path_traversal_filename_is_never_used(client) -> None:
    before = _job_dirs()
    escape_target = Path(tempfile.gettempdir()) / "pdfstudio-escape.png"
    evil = "../../../.." + str(escape_target)
    res = client.post(IMAGES, files=[("files", (evil, make_image("PNG"), "image/png"))])
    assert res.status_code == 200
    assert not escape_target.exists()
    assert _job_dirs() == before  # job dir cleaned up


def test_job_dir_removed_after_failure(client) -> None:
    before = _job_dirs()
    res = client.post(IMAGES, files=[("files", ("x.png", b"garbage", "image/png"))])
    assert res.status_code == 415
    assert _job_dirs() == before
