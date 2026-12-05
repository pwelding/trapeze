import io

import pikepdf
import pytest

from tests.pdfcheck import assert_valid_pdf


def _sizes(data: bytes) -> list[tuple[float, float]]:
    with pikepdf.open(io.BytesIO(data)) as pdf:
        return [(round(float(p.mediabox[2]), 1), round(float(p.mediabox[3]), 1)) for p in pdf.pages]


@pytest.mark.parametrize(
    ("body", "size"),
    [
        ({"page_size": "A4"}, (595.3, 841.9)),
        ({"page_size": "Letter"}, (612.0, 792.0)),
        ({"page_size": "Legal"}, (612.0, 1008.0)),
        ({"page_size": "A4", "orientation": "landscape"}, (841.9, 595.3)),
        ({"page_size": "custom", "width_mm": 100, "height_mm": 50}, (141.7, 283.5)),
        (
            {"page_size": "custom", "width_mm": 100, "height_mm": 50, "orientation": "landscape"},
            (283.5, 141.7),
        ),
    ],
)
def test_blank_sizes(client, body, size) -> None:
    res = client.post("/api/v1/pdf/create/blank", json={**body, "pages": 2})
    assert res.status_code == 200, res.text
    assert res.headers["content-type"] == "application/pdf"
    assert "x-warnings" not in res.headers
    assert_valid_pdf(res.content, pages=2)
    assert _sizes(res.content) == [size, size]


def test_blank_500_pages(client) -> None:
    res = client.post("/api/v1/pdf/create/blank", json={"pages": 500})
    assert res.status_code == 200
    assert_valid_pdf(res.content, pages=500)


@pytest.mark.parametrize(
    "body",
    [
        {"pages": 0},
        {"pages": 501},
        {"page_size": "custom", "width_mm": 100},
        {"page_size": "custom", "width_mm": 5, "height_mm": 100},
        {"page_size": "B5"},
        {"orientation": "sideways"},
    ],
)
def test_blank_rejects_bad_input(client, body) -> None:
    res = client.post("/api/v1/pdf/create/blank", json=body)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "invalid_request"
