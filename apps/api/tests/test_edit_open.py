"""Opening, inspecting and rendering PDFs (edit.inspect, edit.render)."""

from __future__ import annotations

import io

from PIL import Image

from tests.editkit import BASE, OWNER_PASSWORD, USER_PASSWORD, apply, error, fixture, inspect


def test_inspect_simple(client):
    r = inspect(client, "simple.pdf")
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["page_count"] == 1
    assert info["encryption"] == {"encrypted": False}
    assert info["editable"] is True
    page = info["pages"][0]
    assert (page["width"], page["height"], page["rotation"]) == (612.0, 792.0, 0)
    texts = [t["text"] for t in page["text_runs"]]
    assert texts == ["Hello PDF Studio", "Second line of text.", "Quarterly total: 1234"]
    first = page["text_runs"][0]
    assert first["font"] == "LiberationSans" and first["font_embedded"] is True
    assert first["size"] == 24.0
    x0, y0, x1, y1 = first["bbox"]
    assert 70 < x0 < 76 and 695 < y0 < 702 and x1 > 200 and y1 < 720
    assert first["id"].startswith("p1-o0-")
    assert page["other_objects"][0]["type"] == "path"
    assert info["metadata"]["title"] == "Simple fixture"


def test_inspect_multipage_structure(client):
    info = inspect(client, "multipage.pdf").json()
    assert info["page_count"] == 5
    assert info["bookmarks"] == 5
    assert info["metadata"]["author"] == "Fixture Author"
    assert info["metadata"]["keywords"] == "fixture, pdf, multipage"
    links = [a for p in info["pages"] for a in p["annotations"] if a["subtype"] == "Link"]
    assert len(links) == 2
    assert any(a.get("uri") == "https://example.org/" for a in links)


def test_inspect_images_and_forms(client):
    img = inspect(client, "image.pdf").json()["pages"][0]["images"]
    assert len(img) == 1
    assert (img[0]["pixel_width"], img[0]["pixel_height"]) == (200, 100)
    x0, y0, x1, y1 = img[0]["bbox"]
    assert (round(x0), round(y0), round(x1), round(y1)) == (72, 500, 272, 600)
    fields = inspect(client, "form.pdf").json()["form_fields"]
    assert fields == [{"name": "full_name", "type": "text", "value": "Ada", "page": 1}]


def test_inspect_not_embedded_font_flagged(client):
    run = inspect(client, "no-embedded-fonts.pdf").json()["pages"][0]["text_runs"][0]
    assert run["font"] == "Helvetica" and run["font_embedded"] is False


def test_encrypted_needs_password(client):
    error(inspect(client, "encrypted.pdf"), 422, "password_required")
    error(inspect(client, "encrypted.pdf", password="wrong"), 422, "invalid_password")
    info = inspect(client, "encrypted.pdf", password=USER_PASSWORD).json()
    assert info["encryption"]["encrypted"] is True
    assert info["encryption"]["method"] == "AES-256"
    assert info["encryption"]["opened_with"] == "user"
    assert info["pages"][0]["text_runs"][0]["text"] == "Hello PDF Studio"


def test_unsupported_encryption(client):
    body = error(inspect(client, "unsupported-encryption.pdf"), 422, "unsupported_encryption")
    assert "not supported" in body["message"]


def test_malformed_is_repaired_with_warning(client):
    r = inspect(client, "malformed.pdf")
    assert r.status_code == 200, r.text
    assert any("repaired" in w for w in r.json()["warnings"])
    assert r.json()["pages"][0]["text_runs"][0]["text"] == "Hello PDF Studio"


def test_unrecoverable_and_not_pdf(client):
    error(inspect(client, "unrecoverable.pdf"), 422, "corrupt_file")
    error(inspect(client, b"\x89PNG\r\n\x1a\n" + b"0" * 100), 415, "unsupported_media_type")


def test_restricted_permissions(client):
    info = inspect(client, "restricted.pdf").json()
    assert info["editable"] is False
    assert info["encryption"]["permissions"]["modify"] is False
    ops = [{"op": "rotate_pages", "pages": [1], "degrees": 90}]
    error(apply(client, "restricted.pdf", ops), 403, "edit_not_permitted")
    r = apply(client, "restricted.pdf", ops, password=OWNER_PASSWORD)
    assert r.status_code == 200, r.text


def test_page_limit(client, monkeypatch):
    from pdfstudio.settings import settings

    monkeypatch.setattr(settings, "max_pages", 3)
    error(inspect(client, "multipage.pdf"), 422, "too_many_pages")


def _render(client, name: str, **form):
    files = [("file", ("in.pdf", fixture(name), "application/pdf"))]
    return client.post(f"{BASE}/render", files=files, data={k: str(v) for k, v in form.items()})


def test_render_png(client):
    r = _render(client, "multipage.pdf", page=2, scale=0.5)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/png"
    im = Image.open(io.BytesIO(r.content))
    assert im.size == (298, 421)  # A4 at 36 dpi
    # Not blank: the page title is drawn in black.
    assert im.convert("L").getextrema()[0] < 50


def test_render_limits(client):
    error(_render(client, "simple.pdf", page=2), 422, "page_out_of_range")
    error(_render(client, "simple.pdf", scale=9), 422, "invalid_request")
    r = _render(client, "encrypted.pdf", password=USER_PASSWORD)
    assert r.status_code == 200


def test_upload_limit_covers_attachments(client, monkeypatch):
    from pdfstudio.settings import settings

    monkeypatch.setattr(settings, "max_upload_mb", 1)
    big = ("big.png", b"\x89PNG\r\n\x1a\n" + b"0" * (1024 * 1024))
    ops = [{"op": "add_image", "page": 1, "x": 0, "y": 0, "width": 10, "height": 10, "image": 0}]
    r = apply(client, "simple.pdf", ops, attachments=[big])
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "payload_too_large"


def test_concurrent_requests(client):
    """PDFium is not thread-safe; the API serialises calls into it."""
    from concurrent.futures import ThreadPoolExecutor

    def work(i: int) -> int:
        if i % 3 == 0:
            return inspect(client, "multipage.pdf").status_code
        if i % 3 == 1:
            files = [("file", ("a.pdf", fixture("image.pdf"), "application/pdf"))]
            return client.post(f"{BASE}/render", files=files, data={"scale": "1"}).status_code
        info = inspect(client, "simple.pdf").json()
        rid = info["pages"][0]["text_runs"][0]["id"]
        ops = [{"op": "replace_text", "page": 1, "object_id": rid, "new_text": f"Run {i}"}]
        return apply(client, "simple.pdf", ops).status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert set(pool.map(work, range(18))) == {200}
