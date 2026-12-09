import base64
import time

import httpx
import pytest

from src.lead_intelligence.services import browser_render as render

SOURCE = "https://directory.example.org/operators"


@pytest.mark.parametrize(
    ("url", "method", "resource"),
    [
        ("https://127.0.0.1/", "GET", "fetch"),
        ("http://directory.example.org/script.js", "GET", "script"),
        ("https://other.example.org/app.js", "GET", "script"),
        (SOURCE, "POST", "fetch"),
        (SOURCE + "/other", "GET", "document"),
        ("https://directory.example.org:8443/a", "GET", "fetch"),
        ("https://user@directory.example.org/a", "GET", "fetch"),
        ("https://directory.example.org/a#b", "GET", "fetch"),
        ("https://directory.example.org/a", "GET", "image"),
        ("file:///etc/passwd", "GET", "document"),
    ],
)
def test_request_policy_blocks_unsafe_requests(url, method, resource):
    assert not render.allowed_request(SOURCE, url, method, resource)


def test_same_origin_get_is_allowed():
    assert render.allowed_request(SOURCE, SOURCE, "GET", "document")
    assert render.allowed_request(
        SOURCE, "https://directory.example.org/data?page=2", "GET", "fetch"
    )


def test_development_only(monkeypatch):
    monkeypatch.setenv("BLI_BROWSER_FALLBACK", "1")
    monkeypatch.setenv("BLI_ENV", "production")
    assert not render.browser_enabled()
    monkeypatch.setenv("BLI_ENV", "development")
    assert render.browser_enabled()
    monkeypatch.delenv("BLI_BROWSER_FALLBACK")
    assert not render.browser_enabled()


def test_native_command_and_secret_filter(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "secret")
    monkeypatch.setenv("SERPER_API_KEY", "secret")
    assert render._command()[1] == "-I"
    assert "DATABASE_URL" not in render._child_env()
    assert "SERPER_API_KEY" not in render._child_env()


def test_native_rejects_public_url(monkeypatch):
    monkeypatch.setenv("BLI_ENV", "development")
    monkeypatch.setenv("BLI_BROWSER_FALLBACK", "1")
    with httpx.Client(transport=httpx.MockTransport(lambda _: None)) as client:
        with pytest.raises(render.BrowserRenderError, match="synthetic"):
            render.render_html("https://real.example.org/", "", client)


class Stream(httpx.SyncByteStream):
    def __init__(self, body):
        self.body = body

    def __iter__(self):
        yield self.body


def event(url=SOURCE, resource="document", method="GET"):
    return {"url": url, "resource": resource, "method": method}


def test_initial_html_is_reused_without_network():
    def handler(_):
        pytest.fail("Unexpected network call")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        broker = render.RenderBroker(
            SOURCE, "<main>Hello</main>", client, time.monotonic() + 5
        )
        result = broker.reply(event())
        assert base64.b64decode(result["body"]) == b"<main>Hello</main>"
        assert broker.reply(event()) == {"blocked": True}
        assert broker.reply(event("https://other.example.org/", "fetch")) == {
            "blocked": True
        }


@pytest.mark.parametrize("status", [301, 302, 403, 429, 500])
def test_no_redirect_or_refusal_bypass(status):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(status, headers={"location": "https://other.org/"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        broker = render.RenderBroker(SOURCE, "", client, time.monotonic() + 5)
        assert broker.reply(event(SOURCE + "/api", "fetch")) == {"blocked": True}
        assert calls == [SOURCE + "/api"]


def test_asset_bounded_and_no_cookies():
    def handler(request):
        assert "cookie" not in request.headers
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(
            200, headers={"content-type": "application/json"}, stream=Stream(b"{}")
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        client.cookies.set("secret", "not-forwarded")
        broker = render.RenderBroker(SOURCE, "", client, time.monotonic() + 5)
        result = broker.reply(event(SOURCE + "/api", "fetch"))
        assert base64.b64decode(result["body"]) == b"{}"


def test_oversized_asset_rejected(monkeypatch):
    monkeypatch.setattr(render, "MAX_ASSET", 2)

    def handler(_):
        return httpx.Response(
            200, headers={"content-type": "application/json"}, stream=Stream(b"123")
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        broker = render.RenderBroker(SOURCE, "", client, time.monotonic() + 5)
        with pytest.raises(render.BrowserRenderError, match="budget"):
            broker.reply(event(SOURCE + "/api", "fetch"))


def test_request_budget(monkeypatch):
    monkeypatch.setattr(render, "MAX_REQUESTS", 1)

    def handler(_):
        pytest.fail("Unexpected network call")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        broker = render.RenderBroker(SOURCE, "", client, time.monotonic() + 5)
        broker.reply(event())
        with pytest.raises(render.BrowserRenderError, match="budget"):
            broker.reply(event())
