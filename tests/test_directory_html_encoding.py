import time

import httpx
import pytest

from src.lead_intelligence.services import live_directory as live


class Body(httpx.SyncByteStream):
    def __init__(self, data):
        self.data = data

    def __iter__(self):
        yield self.data


def read(raw, content_type, *, html=True):
    response = httpx.Response(
        200, headers={"content-type": content_type}, stream=Body(raw)
    )
    return live._read_listing(response, time.monotonic() + 5, html=html)


@pytest.mark.parametrize("charset", ["ISO-8859-1", "windows-1252", "latin1"])
def test_declared_legacy_html_encoding(charset):
    assert (
        read(b"<p>caf\xe9\xa0</p>", f"text/html; charset={charset}")
        == "<p>café\u00a0</p>"
    )


def test_bom_overrides_html_charset():
    assert (
        read(b"\xef\xbb\xbf<p>caf\xc3\xa9</p>", "text/html; charset=ISO-8859-1")
        == "<p>café</p>"
    )


@pytest.mark.parametrize("charset", ["utf-8", "unknown-codec"])
def test_invalid_or_unsupported_encoding(charset):
    with pytest.raises(live.DirectoryResponseError, match="encoding"):
        read(b"\xa0", f"text/html; charset={charset}")


def test_non_html_remains_strict_utf8():
    with pytest.raises(live.DirectoryResponseError, match="encoding"):
        read(b"\xa0", "application/json; charset=ISO-8859-1", html=False)
