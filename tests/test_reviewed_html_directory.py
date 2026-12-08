"""Mocked network tests for the new approved static HTML adapter."""

import json
from unittest.mock import patch

import httpx
import pytest

from src.lead_intelligence.models.business import Business
from src.lead_intelligence.models.directory_request import CONFIG_NAME
from src.lead_intelligence.services import live_directory as live
from src.lead_intelligence.services.business_deduplication import (
    BusinessDeduplicationService,
)

SOURCE = "https://association.example.org/members"
HTML = b"""
<nav><a class="member" href="https://sponsor.example.org">Sponsor</a></nav>
<div class="members">
<a class="member" href="https://alpha.example.org">Alpha Tours</a>
<a class="member" href="https://alpha.example.org/">Alpha Tours</a>
<a class="member" href="https://beta.example.org">Beta Travel</a>
<a class="member" href="/profile/1">Profile</a>
<a class="member" href="http://127.0.0.1">Private</a>
<a class="member" href="https://facebook.com/agency">Social</a>
<a href="https://sponsor.example.org">Unrelated</a>
</div>
"""


class Body(httpx.SyncByteStream):
    def __init__(self, body):
        self.body = body

    def __iter__(self):
        yield self.body


@pytest.fixture(autouse=True)
def registry(monkeypatch):
    monkeypatch.setenv(CONFIG_NAME, json.dumps({SOURCE: "div.members a.member"}))


def fetch(body=HTML, *, status=200, media="text/html", limit=100):
    calls = []

    def handler(request):
        calls.append((request.method, str(request.url)))
        assert len(calls) == 1
        return httpx.Response(
            status,
            headers={"content-type": media, "location": "http://127.0.0.1"},
            stream=Body(body),
        )

    with patch.object(live, "create_secure_client") as factory:
        factory.return_value = httpx.Client(transport=httpx.MockTransport(handler))
        result = live.discover_live_directory(SOURCE, limit=limit)
    assert calls == [("GET", SOURCE)]
    return result


def test_reviewed_html_members_only():
    result = fetch()
    assert result.total_count == result.parsed_count == 2
    assert [candidate.name for candidate in result.candidates] == [
        "Alpha Tours",
        "Beta Travel",
    ]
    assert all(candidate.source_url == SOURCE for candidate in result.candidates)


def test_selected_limit():
    result = fetch(limit=1)
    assert result.total_count == 2
    assert len(result.candidates) == 1


@pytest.mark.parametrize("status", [301, 302, 403, 429, 500])
def test_http_errors_and_redirects_are_not_followed(status):
    with pytest.raises(ValueError, match="HTTP"):
        fetch(status=status)


def test_unreviewed_rejected_before_client():
    with patch.object(live, "create_secure_client") as factory:
        with pytest.raises(ValueError, match="Unsupported"):
            live.discover_live_directory("https://not-reviewed.example.org/members")
        factory.assert_not_called()


@pytest.mark.parametrize(
    "body,media,error",
    [
        (b"<script>loadMembers()</script>", "text/html", "no business links"),
        (HTML + b'<a rel="next" href="?page=2">Next</a>', "text/html", "Paginated"),
        (HTML, "application/json", "content type"),
        (b"x" * (live.MAX_RESPONSE_BYTES + 1), "text/html", "size limit"),
    ],
)
def test_fail_closed_on_unsupported_response(body, media, error):
    with pytest.raises(ValueError, match=error):
        fetch(body, media=media)


def test_new_directory_dedup_preserves_distinct_names():
    first = Business(
        name="First", website="https://alpha.example.org", source_urls=[SOURCE]
    )
    second = Business(name="Second", website="https://alpha.example.org")
    dedup = BusinessDeduplicationService()
    assert not dedup.are_duplicates(first, second)
    second.name = first.name
    assert dedup.are_duplicates(first, second)
