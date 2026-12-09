# ruff: noqa: E501
from src.lead_intelligence.services.generic_directory import discover_generic

BASE = "https://association.example.org/members"
PROFILE = "https://association.example.org/tour-operator-details.php?tour=123&agency=First+Travel"
HTML = """<table><thead><tr><th>Agency</th><th>Address</th></tr></thead>
<tbody><tr><td><a href='/tour-operator-details.php?tour=123&amp;agency=First Travel'>First Travel</a></td>
<td>10 Market Road</td></tr></tbody></table>"""


def test_profile_enriches_at_result_limit():
    calls = []

    def detail(url):
        calls.append(url)
        return '<main><h1>First Travel</h1><a href="mailto:info@example.org">Email</a></main>'

    (row,) = discover_generic(BASE, lambda _: HTML, 1, fetch_profile=detail)
    assert calls == [PROFILE]
    assert row.emails == ("info@example.org",)
    assert row.address == "10 Market Road"
    assert row.evidence_url == PROFILE


def test_profile_mismatch_keeps_listing():
    (row,) = discover_generic(
        BASE,
        lambda _: HTML,
        1,
        fetch_profile=lambda _: (
            '<main><h1>Other Travel</h1><a href="mailto:other@example.org">Email</a></main>'
        ),
    )
    assert row.emails == ()
    assert row.evidence_url == BASE


def test_disallowed_query_never_fetched():
    html = HTML.replace("agency=First Travel", "redirect=https://other.example.org")

    def fail(_):
        raise AssertionError("Unexpected profile request")

    (row,) = discover_generic(BASE, lambda _: html, 1, fetch_profile=fail)
    assert row.emails == ()


def test_profile_failure_preserves_row():
    (row,) = discover_generic(BASE, lambda _: HTML, 1, fetch_profile=lambda _: None)
    assert row.name == "First Travel"
    assert row.evidence_url == BASE


def test_geographic_path_normalizes_local_phone():
    html = """<article class='business-row'><span class='record__name'>First Travel</span>
    <span class='record__address'>10 Market Road</span><a href='tel:18601906978'>Call</a></article>
    <article class='business-row'><span class='record__name'>Second Travel</span>
    <span class='record__address'>20 Market Road</span><a href='tel:02885593923'>Call</a></article>"""
    rows = discover_generic(
        "https://directory.example.org/business/asia/china/operators/",
        lambda _: html,
        10,
    )
    assert rows[0].phone_numbers == ("+8618601906978",)
    assert rows[1].phone_numbers == ("+862885593923",)
    rows = discover_generic(BASE, lambda _: html, 10)
    assert all(not row.phone_numbers for row in rows)
