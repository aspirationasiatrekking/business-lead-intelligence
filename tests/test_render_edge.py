"""Render beta authentication boundary; no database or paid requests."""

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from src.lead_intelligence.api.auth import AuthConfig, require_csrf

ORIGIN = "https://bli-test.onrender.com"
INTERNAL = "http://bli-test.onrender.com"


@pytest.fixture
def client():
    app = FastAPI()
    app.state.auth_config = AuthConfig(ORIGIN, render_edge=True)

    @app.get("/check", dependencies=[Depends(require_csrf)])
    @app.post("/check", dependencies=[Depends(require_csrf)])
    def check():
        return {"ok": True}

    return TestClient(app, base_url=INTERNAL)


def test_render_edge_accepts_exact_host(client):
    assert client.get("/check").status_code == 200
    response = client.post("/check", headers={"Origin": ORIGIN, "X-BLI-CSRF": "1"})
    assert response.status_code == 200


def test_render_edge_ignores_forged_forwarded_host(client):
    response = client.get(
        "/check",
        headers={
            "Host": "attacker.example",
            "X-Forwarded-Host": "bli-test.onrender.com",
            "X-Forwarded-Proto": "https",
        },
    )
    assert response.status_code == 403


@pytest.mark.parametrize(
    "origin", [None, "http://bli-test.onrender.com", "https://evil.example"]
)
def test_render_edge_requires_https_origin(client, origin):
    headers = {"X-BLI-CSRF": "1"}
    if origin is not None:
        headers["Origin"] = origin
    assert client.post("/check", headers=headers).status_code == 403


def test_render_edge_requires_csrf(client):
    assert client.post("/check", headers={"Origin": ORIGIN}).status_code == 403


def test_render_edge_rejects_cross_site(client):
    response = client.post(
        "/check",
        headers={
            "Origin": ORIGIN,
            "X-BLI-CSRF": "1",
            "Sec-Fetch-Site": "cross-site",
        },
    )
    assert response.status_code == 403


def test_render_edge_keeps_secure_cookie_name():
    assert AuthConfig(ORIGIN, render_edge=True).cookie_name == "__Host-bli_session"
    with pytest.raises(ValueError):
        AuthConfig("https://example.com", render_edge=True)
    with pytest.raises(ValueError):
        AuthConfig("http://127.0.0.1:8000", True, render_edge=True)


def test_render_edge_explicit_deployment_config(monkeypatch):
    monkeypatch.setenv("BLI_AUTH_ORIGIN", ORIGIN)
    monkeypatch.setenv("BLI_AUTH_DEV_HTTP", "0")
    monkeypatch.setenv("BLI_RENDER_EDGE", "1")
    monkeypatch.setenv("BLI_ENV", "production")
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)
    with pytest.raises(ValueError, match="deployed Render origin"):
        AuthConfig.load()
    monkeypatch.setenv("RENDER_EXTERNAL_URL", ORIGIN)
    assert AuthConfig.load().render_edge
    monkeypatch.setenv("BLI_ENV", "development")
    with pytest.raises(ValueError, match="deployed Render origin"):
        AuthConfig.load()
