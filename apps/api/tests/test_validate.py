import pytest

from pdfstudio.create.blank import BlankRequest, create_blank
from pdfstudio.errors import ApiError
from pdfstudio.validate import validate_pdf


def test_valid_pdf_passes() -> None:
    validate_pdf(create_blank(BlankRequest(pages=2)))


def test_corrupt_pdf_fails() -> None:
    data = create_blank(BlankRequest(pages=1))
    broken = data.replace(b"/Type /Pages", b"/Type /Pagez", 1).replace(
        b"/Type/Pages", b"/Type/Pagez", 1
    )
    with pytest.raises(ApiError) as exc:
        validate_pdf(broken[: len(broken) // 2])
    assert exc.value.code == "output_validation_failed"


def test_api_returns_500_when_output_is_invalid(client, monkeypatch) -> None:
    import pdfstudio.create.router as router

    monkeypatch.setattr(router, "create_blank", lambda req: b"%PDF-1.7\nnot really a pdf")
    res = client.post("/api/v1/pdf/create/blank", json={"pages": 1})
    assert res.status_code == 500
    assert res.json()["error"]["code"] == "output_validation_failed"


def test_missing_qpdf_is_reported(monkeypatch) -> None:
    import pdfstudio.validate as v

    monkeypatch.setattr(v.shutil, "which", lambda _: None)
    with pytest.raises(ApiError) as exc:
        validate_pdf(b"%PDF-1.7")
    assert exc.value.code == "validator_unavailable"
