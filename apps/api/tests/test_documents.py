"""Hand-off of a PDF to the editor: POST /documents, GET /documents/{id}."""

from __future__ import annotations

from tests.editkit import fixture

URL = "/api/v1/documents"


def _post(client, data: bytes):
    return client.post(URL, files=[("file", ("doc.pdf", data, "application/pdf"))])


def test_round_trip(client):
    pdf = fixture("simple.pdf")
    r = _post(client, pdf)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["edit_path"] == f"/edit?doc={body['id']}"
    assert len(body["id"]) >= 20
    got = client.get(body["url"])
    assert got.status_code == 200
    assert got.headers["content-type"] == "application/pdf"
    assert got.content == pdf
    # Still available for a reload of the editor.
    assert client.get(body["url"]).status_code == 200


def test_rejects_non_pdf_and_unknown_ids(client):
    r = _post(client, b"PK\x03\x04 not a pdf")
    assert r.status_code == 415
    assert r.json()["error"]["code"] == "unsupported_media_type"
    r = client.get(f"{URL}/nope")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "document_not_found"


def test_expiry_and_cap(client, monkeypatch):
    from pdfstudio.settings import settings

    monkeypatch.setattr(settings, "max_handoff_documents", 2)
    ids = [_post(client, fixture("simple.pdf")).json()["id"] for _ in range(3)]
    assert client.get(f"{URL}/{ids[0]}").status_code == 404
    assert client.get(f"{URL}/{ids[2]}").status_code == 200
    monkeypatch.setattr(settings, "handoff_ttl_s", -1)
    assert client.get(f"{URL}/{ids[2]}").status_code == 404
