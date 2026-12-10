"""Offline regressions for bounded directory discovery and request accounting."""

import json
from collections import Counter
from unittest.mock import patch

import httpx
import pytest

from src.lead_intelligence.services import generic_directory as generic
from src.lead_intelligence.services import live_directory as live
from src.lead_intelligence.utils.secure_transport import UnsafeDestinationError

BASE = "https://directory.example.org/members"


def profile_url(index):
    return f"https://directory.example.org/company/business-{index}"


def listing(count, *, direct=False, next_page=False):
    html = '<a href="https://direct.example.net">Direct Business</a>' if direct else ""
    html += "".join(
        f'<div><a href="{profile_url(i)}">Business {i}</a></div>'
        for i in range(1, count + 1)
    )
    if next_page:
        html += '<a rel="next" href="?page=2">Next</a>'
    return html


def profile(index):
    return (
        f"<main><h1>Business {index}</h1>"
        f'<a href="https://business{index}.example.net">Website</a></main>'
    )


class Body(httpx.SyncByteStream):
    def __init__(self, html):
        self.html = html

    def __iter__(self):
        yield self.html.encode()


def response(html="", *, status=200, headers=None):
    return httpx.Response(
        status,
        headers={"content-type": "text/html", **(headers or {})},
        stream=Body(html),
    )


def run(monkeypatch, handler, limit=10):
    monkeypatch.setenv("BLI_GENERIC_DIRECTORIES", "1")
    monkeypatch.delenv("BLI_HTML_DIRECTORIES", raising=False)
    monkeypatch.setattr(live.time, "sleep", lambda _: None)
    with patch.object(live, "create_secure_client") as factory:
        factory.return_value = httpx.Client(transport=httpx.MockTransport(handler))
        return live.discover_live_directory(BASE, limit=limit)


def test_transient_timeout_recovers_and_failed_profile_is_not_a_lead(monkeypatch):
    attempts = Counter()

    def handler(request):
        url = str(request.url)
        attempts[url] += 1
        if url == BASE:
            return response(listing(3))
        if url == profile_url(1) and attempts[url] == 1:
            raise httpx.ConnectTimeout("temporary failure")
        if url == profile_url(2):
            raise httpx.ReadTimeout("temporary failure")
        return response(profile(1 if url == profile_url(1) else 3))

    result = run(monkeypatch, handler)
    assert [row.name for row in result.candidates] == ["Business 1", "Business 3"]
    assert result.diagnostics == {
        "listing_pages_fetched": 1,
        "profile_links_queued": 3,
        "profiles_attempted": 3,
        "profiles_unavailable": 1,
        "profiles_unmatched": 0,
        "profiles_resolved": 2,
        "profiles_not_attempted": 0,
        "http_requests_attempted": 6,
        "retry_requests": 2,
        "request_failures": {"ConnectTimeout": 1, "ReadTimeout": 2},
    }
    assert any("could not be fetched" in warning for warning in result.warnings)
    assert result.total_count == result.parsed_count == 2


def test_retry_budget_is_shared_across_profiles(monkeypatch):
    attempts = Counter()

    def handler(request):
        url = str(request.url)
        attempts[url] += 1
        if url == BASE:
            return response(listing(5, direct=True))
        raise httpx.ConnectTimeout("transient failure")

    result = run(monkeypatch, handler)
    assert len(result.candidates) == 1
    assert sum(attempts.values()) == 1 + 5 + live.GENERIC_RETRY_LIMIT
    assert max(attempts.values()) == 2
    assert result.diagnostics["retry_requests"] == live.GENERIC_RETRY_LIMIT
    assert result.diagnostics["profiles_unavailable"] == 5
    assert not any("profile request limit" in warning for warning in result.warnings)


@pytest.mark.parametrize(
    ("status", "headers", "reason"),
    [
        (401, {}, "HTTP 401"),
        (403, {}, "HTTP 403"),
        (429, {"retry-after": "120"}, "HTTP 429"),
        (503, {}, "HTTP 503"),
        (500, {"retry-after": "120"}, "HTTP 500"),
        (200, {"cf-mitigated": "challenge"}, "browser verification"),
    ],
)
def test_access_stop_does_not_count_unattempted_profiles_or_pages(
    monkeypatch, status, headers, reason
):
    calls = []

    def handler(request):
        url = str(request.url)
        calls.append(url)
        if url == BASE:
            return response(listing(5, direct=True, next_page=True))
        if url == profile_url(1):
            return response(profile(1))
        return response(status=status, headers=headers)

    result = run(monkeypatch, handler)
    assert calls == [BASE, profile_url(1), profile_url(2)]
    assert [row.name for row in result.candidates] == ["Direct Business", "Business 1"]
    assert result.diagnostics["profile_links_queued"] == 5
    assert result.diagnostics["profiles_attempted"] == 2
    assert result.diagnostics["profiles_unavailable"] == 1
    assert result.diagnostics["profiles_not_attempted"] == 3
    assert result.diagnostics["retry_requests"] == 0
    assert any(reason in warning for warning in result.warnings)
    assert not any("profile request limit" in warning for warning in result.warnings)


@pytest.mark.parametrize("status", [301, 404, 500])
def test_other_http_errors_are_reported_not_retried(monkeypatch, status):
    calls = []

    def handler(request):
        url = str(request.url)
        calls.append(url)
        if url == BASE:
            return response(listing(2))
        if url == profile_url(1):
            return response(status=status, headers={"location": "https://other.org/"})
        return response(profile(2))

    result = run(monkeypatch, handler)
    assert calls == [BASE, profile_url(1), profile_url(2)]
    assert [row.name for row in result.candidates] == ["Business 2"]
    assert result.diagnostics["request_failures"] == {
        f"Directory request returned HTTP {status}": 1
    }
    assert result.diagnostics["retry_requests"] == 0


def test_security_violation_stops_without_leaking_raw_exception(monkeypatch):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if str(request.url) == BASE:
            return response(listing(4, direct=True, next_page=True))
        raise UnsafeDestinationError("private sensitive destination details")

    result = run(monkeypatch, handler)
    assert calls == [BASE, profile_url(1)]
    assert result.diagnostics["profiles_not_attempted"] == 3
    assert result.diagnostics["retry_requests"] == 0
    assert "private sensitive" not in str(result.warnings)
    assert result.diagnostics["request_failures"] == {"UnsafeDestinationError": 1}


def test_html_challenge_stops_profile_and_listing_fetches(monkeypatch):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if str(request.url) == BASE:
            return response(listing(4, direct=True, next_page=True))
        return response(
            '<title>Checking your browser</title><form id="challenge-form"></form>'
        )

    result = run(monkeypatch, handler)
    assert calls == [BASE, profile_url(1)]
    assert len(result.candidates) == 1
    assert result.diagnostics["profiles_unavailable"] == 1
    assert result.diagnostics["profiles_not_attempted"] == 3
    assert any("browser verification" in warning for warning in result.warnings)


def test_timeout_near_deadline_is_clamped_and_not_retried(monkeypatch):
    monkeypatch.setattr(live, "GENERIC_REQUEST_SECONDS", 1.5)
    calls = []

    def handler(request):
        calls.append(str(request.url))
        timeout = request.extensions["timeout"]
        assert all(0 < value <= 1.5 for value in timeout.values())
        if str(request.url) == BASE:
            return response(listing(1, direct=True))
        raise httpx.ReadTimeout("transient failure")

    result = run(monkeypatch, handler)
    assert calls == [BASE, profile_url(1)]
    assert result.diagnostics["retry_requests"] == 0


def test_download_deadline_stops_remaining_profiles(monkeypatch):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if str(request.url) == BASE:
            return response(listing(4, direct=True, next_page=True))
        raise live.DownloadDeadlineExceeded("expired")

    result = run(monkeypatch, handler)
    assert calls == [BASE, profile_url(1)]
    assert result.diagnostics["profiles_attempted"] == 1
    assert result.diagnostics["profiles_not_attempted"] == 3
    assert any("DownloadDeadlineExceeded" in warning for warning in result.warnings)


def test_first_page_can_recover_from_one_timeout(monkeypatch):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if len(calls) == 1:
            raise httpx.ConnectTimeout("transient failure")
        return response(listing(0, direct=True))

    result = run(monkeypatch, handler)
    assert calls == [BASE, BASE]
    assert result.diagnostics["retry_requests"] == 1
    assert not result.warnings


def test_zero_results_explains_fetch_failure_instead_of_layout(monkeypatch):
    def handler(request):
        if str(request.url) == BASE:
            return response(listing(1))
        return response(status=429)

    with pytest.raises(live.DirectoryResponseError, match="HTTP 429"):
        run(monkeypatch, handler)


def test_unmatched_profile_remains_unverified():
    stats = generic.GenericDiscoveryStats()
    warnings = []
    rows = generic.discover_generic(
        BASE,
        lambda _: listing(1),
        10,
        fetch_profile=lambda _: profile(2),
        stats=stats,
        pagination_warnings=warnings,
    )
    assert rows == []
    assert stats.profiles_unmatched == 1
    assert stats.profiles_resolved == 0
    assert any("matching business evidence" in warning for warning in warnings)


def test_address_only_record_kept_when_optional_profile_fails():
    html = (
        "<table><thead><tr><th>Name</th><th>Address</th></tr></thead><tbody>"
        f'<tr><td><a href="{profile_url(1)}">Business 1</a></td>'
        "<td>10 Market Road</td></tr></tbody></table>"
    )
    stats = generic.GenericDiscoveryStats()
    warnings = []
    (row,) = generic.discover_generic(
        BASE,
        lambda _: html,
        1,
        fetch_profile=lambda _: None,
        stats=stats,
        pagination_warnings=warnings,
    )
    assert row.address == "10 Market Road"
    assert row.evidence_url == BASE
    assert stats.profiles_unavailable == 1
    assert warnings


def test_related_business_links_without_headings_are_not_contact_evidence():
    html = (
        "<html><body><main><div><h1>Business 1</h1></div>"
        f'<div><a href="{profile_url(2)}">Business 2</a>'
        '<a href="https://other.example.net">Website</a></div>'
        "</main></body></html>"
    )
    rows = generic.discover_generic(
        BASE, lambda _: listing(1), 10, fetch_profile=lambda _: html
    )
    assert rows == []


def test_real_profile_cap_counts_only_actual_fetches(monkeypatch):
    monkeypatch.setattr(generic, "MAX_PROFILES", 2)
    stats = generic.GenericDiscoveryStats()
    warnings = []
    calls = []

    def fetch(url):
        calls.append(url)
        return None

    rows = generic.discover_generic(
        BASE,
        lambda _: listing(5),
        10,
        fetch_profile=fetch,
        stats=stats,
        pagination_warnings=warnings,
    )
    assert not rows
    assert len(calls) == stats.profiles_attempted == 2
    assert any("profile request limit" in warning for warning in warnings)


def test_matching_profile_schema_telephone_uses_country_hint(monkeypatch):
    calls = []

    def normalize(raw, region):
        calls.append((raw, region))
        return "+12025550123"

    monkeypatch.setattr(generic, "normalize_phone_number", normalize)
    schema = {
        "@type": "LocalBusiness",
        "name": "Business 1",
        "url": profile_url(1),
        "address": {"addressCountry": "US"},
        "telephone": "202-555-0123",
    }
    html = '<script type="application/ld+json">' + json.dumps(schema) + "</script>"
    (row,) = generic.discover_generic(
        BASE, lambda _: listing(1), 10, fetch_profile=lambda _: html
    )
    assert calls == [("202-555-0123", "US")]
    assert row.phone_numbers == ("+12025550123",)
    assert row.evidence_url == profile_url(1)
