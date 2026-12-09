import pytest

from src.lead_intelligence.models.directory_request import DirectoryRequest


@pytest.mark.parametrize(
    "url",
    [
        "https://association.example.org/",
        "https://association.example.org/members?page=2",
        "https://association.example.org/members",
    ],
)
def test_generic_opt_in(monkeypatch, url):
    monkeypatch.delenv("BLI_GENERIC_DIRECTORIES", raising=False)
    with pytest.raises(ValueError):
        DirectoryRequest(url)
    monkeypatch.setenv("BLI_GENERIC_DIRECTORIES", "1")
    assert DirectoryRequest(url).directory_url == url


@pytest.mark.parametrize(
    "url",
    [
        "http://association.example.org/members",
        "https://127.0.0.1/members",
        "https://localhost/members",
        "https://[::1]/members",
        "https://a.internal/members",
        "https://user@association.example.org/members",
        "https://association.example.org:8443/members",
        "https://association.example.org/members?token=secret",
        "https://association.example.org/members#fragment",
        "https://association.example.org/%2e%2e/members",
        "https://association.example.org/../members",
    ],
)
def test_generic_rejects_unsafe_syntax(monkeypatch, url):
    monkeypatch.setenv("BLI_GENERIC_DIRECTORIES", "1")
    with pytest.raises(ValueError):
        DirectoryRequest(url)


def test_filtered_public_url(monkeypatch):
    monkeypatch.setenv("BLI_GENERIC_DIRECTORIES", "1")
    url = (
        "https://nidhi.tourism.gov.in/home/directory"
        "?stateCode=DL&categoryCode=02&pageno=3"
    )
    assert DirectoryRequest(url).directory_url == url


@pytest.mark.parametrize(
    "query",
    ["stateCode=DL&token=secret", "page=2&page=3", "page=two", "city=%2f", "next=evil"],
)
def test_query_filter_rejections(monkeypatch, query):
    monkeypatch.setenv("BLI_GENERIC_DIRECTORIES", "1")
    with pytest.raises(ValueError):
        DirectoryRequest("https://registry.example.gov.in/directory?" + query)
