from fastapi.testclient import TestClient

from pdfstudio.main import app

client = TestClient(app)


def test_health_ok() -> None:
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["limits"] == {"max_upload_mb": 50, "max_pages": 500}
    libs = body["engines"]["libraries"]
    for name in ("pikepdf", "pypdfium2", "reportlab", "pillow"):
        assert libs[name], f"{name} not installed"
    assert isinstance(body["engines"]["office_converter"], bool)


def test_unknown_route_uses_error_envelope() -> None:
    res = client.get("/api/v1/does-not-exist")
    assert res.status_code == 404
    assert res.json() == {"error": {"code": "not_found", "message": "Not Found"}}


def test_wrong_method_uses_error_envelope() -> None:
    res = client.post("/api/v1/health")
    assert res.status_code == 405
    assert res.json()["error"]["code"] == "http_405"


def test_cors_exposes_warning_header() -> None:
    res = client.get("/api/v1/health", headers={"Origin": "http://localhost:5173"})
    assert res.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "X-Warnings" in res.headers["access-control-expose-headers"]
