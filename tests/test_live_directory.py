import gzip
import json
from unittest.mock import patch

import httpx
import pytest

from src.lead_intelligence.services import live_directory as live


class Body(httpx.SyncByteStream):
    def __init__(self, data):
        self.data = data

    def __iter__(self):
        yield self.data


def listing(total=1):
    inner = "{members:[[{c2:[{v:'Example'}],c4:[{v:'example.org'}]}]]}"
    return (
        "while(1); " + json.dumps({"TotalCount": total, "JsonStructure": inner})
    ).encode()


def run(
    body, *, encoding="identity", status=200, content_type="application/json", **kwargs
):
    def handler(request):
        assert request.method == "POST"
        assert str(request.url) == live.CATO_ENDPOINT
        assert request.content == b"formId=4681823"
        return httpx.Response(
            status,
            headers={"content-type": content_type, "content-encoding": encoding},
            stream=Body(body),
        )

    with patch.object(live, "create_secure_client") as factory:
        factory.return_value = httpx.Client(transport=httpx.MockTransport(handler))
        return live.discover_live_directory(live.CATO_DIRECTORY, **kwargs)


@pytest.mark.parametrize("compressed", [False, True])
def test_success(compressed):
    raw = listing()
    result = run(
        gzip.compress(raw) if compressed else raw,
        encoding="gzip" if compressed else "identity",
    )
    assert result.parsed_count == result.total_count == 1
    assert result.candidates[0].website == "https://example.org"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1",
        "https://evil.example/our-members",
        live.CATO_DIRECTORY + "?x=1",
    ],
)
def test_unsupported_before_network(url):
    with patch.object(live, "create_secure_client") as factory:
        with pytest.raises(ValueError, match="Unsupported directory"):
            live.discover_live_directory(url)
        factory.assert_not_called()


@pytest.mark.parametrize("status", [301, 302, 307, 403, 429, 500])
def test_status_rejected(status):
    with pytest.raises(ValueError, match="HTTP"):
        run(listing(), status=status)


def test_incomplete_listing():
    with pytest.raises(ValueError, match="Incomplete"):
        run(listing(2))


def test_decoded_size_limit():
    with pytest.raises(ValueError, match="oversized|size limit"):
        run(gzip.compress(b"x" * (live.MAX_RESPONSE_BYTES + 1)), encoding="gzip")


def test_wire_size_limit():
    with pytest.raises(ValueError, match="size limit"):
        run(b"x" * (live.MAX_RESPONSE_BYTES + 1))


@pytest.mark.parametrize(
    "body",
    [
        b"not gzip",
        gzip.compress(b"hello")[:-2],
        gzip.compress(b"a") + gzip.compress(b"b"),
    ],
)
def test_invalid_gzip(body):
    with pytest.raises(ValueError, match="gzip"):
        run(body, encoding="gzip")


def test_unsupported_encoding():
    with pytest.raises(ValueError, match="encoding"):
        run(listing(), encoding="br")


def test_unsupported_content_type():
    with pytest.raises(ValueError, match="content type"):
        run(listing(), content_type="text/html")


def test_large_html_has_separate_bounded_decoded_limit():
    raw = b"x" * (live.MAX_RESPONSE_BYTES + 1)
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "text/html", "content-encoding": "gzip"},
                stream=Body(gzip.compress(raw)),
            )
        )
    ) as client:
        with client.stream("GET", "https://example.org") as response:
            assert live._read_listing(response, float("inf"), html=True) == raw.decode()


def test_html_decoded_limit_is_still_enforced():
    raw = b"x" * (live.MAX_HTML_DECODED_BYTES + 1)
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "text/html", "content-encoding": "gzip"},
                stream=Body(gzip.compress(raw)),
            )
        )
    ) as client:
        with client.stream("GET", "https://example.org") as response:
            with pytest.raises(live.DirectoryResponseError, match="size limit"):
                live._read_listing(response, float("inf"), html=True)


@pytest.mark.parametrize("status", [301, 403, 429, 500])
def test_later_generic_page_rejection_keeps_first_page(monkeypatch, status):
    monkeypatch.setenv("BLI_GENERIC_DIRECTORIES", "1")
    monkeypatch.delenv("BLI_HTML_DIRECTORIES", raising=False)
    monkeypatch.setattr(live.time, "sleep", lambda _: None)
    base = "https://directory.example.org/country/uk/"
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if str(request.url) == base:
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                stream=Body(
                    b'<a href="https://travel.example.net">First Travel</a>'
                    b'<a rel="next" href="?page=2">Next</a>'
                ),
            )
        return httpx.Response(
            status,
            headers={
                "content-type": "text/html",
                "location": "https://other.example.org/",
            },
            stream=Body(b"Rejected"),
        )

    with patch.object(live, "create_secure_client") as factory:
        factory.return_value = httpx.Client(transport=httpx.MockTransport(handler))
        result = live.discover_live_directory(base, limit=10)
    assert [row.name for row in result.candidates] == ["First Travel"]
    assert calls == [base, base + "?page=2"]
    assert result.warnings
