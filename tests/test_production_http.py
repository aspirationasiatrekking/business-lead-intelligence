"""Offline regression tests for the production HTTP boundary."""

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from src.lead_intelligence.api.production import (
    MAX_BODY_BYTES,
    ProductionConfig,
    SecurityMiddleware,
    mount_frontend,
)


@pytest.fixture
def client():
    app = FastAPI()
    app.add_middleware(SecurityMiddleware, production=True)

    @app.post("/api/echo")
    async def echo(request: Request):
        return {"length": len(await request.body())}

    return TestClient(app)


def test_body_replayed(client):
    response = client.post("/api/echo", content=b"abc")
    assert response.json() == {"length": 3}
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_large_body_rejected(client):
    response = client.post("/api/echo", content=b"x" * (MAX_BODY_BYTES + 1))
    assert response.status_code == 413
    assert response.headers["x-content-type-options"] == "nosniff"


def test_chunked_large_body_rejected(client):
    response = client.post("/api/echo", content=iter([b"x" * MAX_BODY_BYTES, b"y"]))
    assert response.status_code == 413


def test_production_requires_https(tmp_path):
    config = ProductionConfig(True, tmp_path)
    with pytest.raises(ValueError, match="HTTPS"):
        config.validate("http://127.0.0.1:8000", True)
    with pytest.raises(ValueError, match="compiled frontend"):
        config.validate("https://example.com", False)


def test_frontend_routes(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>Frontend</html>", encoding="utf-8")
    (tmp_path / "assets" / "app.js").write_text("const x = 1;", encoding="utf-8")
    config = ProductionConfig(True, tmp_path)
    config.validate("https://example.com", False)
    app = FastAPI()
    mount_frontend(app, tmp_path)
    client = TestClient(app)
    for path in ("/", "/extract", "/jobs/123", "/password", "/employees"):
        assert client.get(path).text == "<html>Frontend</html>"
    assert client.get("/assets/app.js").status_code == 200
    assert client.get("/api/v1/unknown").status_code == 404
    assert client.get("/assets/missing.js").status_code == 404
