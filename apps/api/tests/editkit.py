"""Helpers for edit engine tests."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pikepdf
import pypdfium2 as pdfium

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "pdf"
BASE = "/api/v1/pdf/edit"
USER_PASSWORD = "fixture-password"
OWNER_PASSWORD = "fixture-owner"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _files(pdf: bytes, attachments: list[tuple[str, bytes]] | None) -> list[Any]:
    files: list[Any] = [("file", ("in.pdf", pdf, "application/pdf"))]
    for name, data in attachments or []:
        files.append(("attachments", (name, data, "application/octet-stream")))
    return files


def inspect(client, pdf: bytes | str, password: str | None = None):
    data = fixture(pdf) if isinstance(pdf, str) else pdf
    form = {"password": password} if password is not None else {}
    return client.post(f"{BASE}/inspect", files=_files(data, None), data=form)


def apply(
    client,
    pdf: bytes | str,
    ops: list[dict[str, Any]],
    attachments: list[tuple[str, bytes]] | None = None,
    password: str | None = None,
):
    data = fixture(pdf) if isinstance(pdf, str) else pdf
    form: dict[str, str] = {"operations": json.dumps(ops)}
    if password is not None:
        form["password"] = password
    return client.post(f"{BASE}/apply", files=_files(data, attachments), data=form)


def ok_pdf(resp) -> bytes:
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/pdf"
    return resp.content


def warnings(resp) -> list[str]:
    return json.loads(resp.headers.get("x-warnings", "[]"))


def error(resp, status: int, code: str) -> dict[str, Any]:
    assert resp.status_code == status, resp.text
    body = resp.json()["error"]
    assert body["code"] == code, body
    return body


def page_texts(data: bytes, password: str | None = None) -> list[str]:
    doc = pdfium.PdfDocument(data, password=password)
    return [doc[i].get_textpage().get_text_range() for i in range(len(doc))]


def open_pdf(data: bytes, password: str = "") -> pikepdf.Pdf:
    return pikepdf.open(io.BytesIO(data), password=password)


def run_of(info: dict[str, Any], page: int, text: str) -> dict[str, Any]:
    runs = info["pages"][page - 1]["text_runs"]
    return next(r for r in runs if r["text"] == text)
