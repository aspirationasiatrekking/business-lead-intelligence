import pytest

from src.lead_intelligence.services.generic_directory import (
    DirectoryChallengeError,
    discover_generic,
)

BASE = "https://association.example.org/members"


def test_named_table_keeps_address_only_members_and_column_order():
    html = """<table><thead><tr><th>Address</th><th>Agency</th></tr></thead>
    <tbody><tr><td>10 Market Road</td><td><a href='/detail?id=1'>
    First Travel <span>(Active - 1)</span></a></td></tr>
    <tr><td>20 Market Road</td><td>Second Travel</td></tr></tbody></table>"""
    calls = []

    def fetch(url):
        calls.append(url)
        return html

    rows = discover_generic(BASE, fetch, 10)
    assert [row.name for row in rows] == ["First Travel", "Second Travel"]
    assert rows[0].address == "10 Market Road"
    assert all(row.website is None for row in rows)
    assert calls == [BASE]


def test_repeated_named_articles_without_headings():
    html = """<main><article class='business-row'><span class='record__name'>
    First Travel</span><span class='record__address'>10 Market Road</span>
    <a href='tel:+919879004565'>Call</a></article>
    <article class='business-row'><span class='record__name'>Second Travel</span>
    <span class='record__address'>20 Market Road</span></article>
    <a href='https://advertiser.example.net'>Advertiser</a></main>"""
    rows = discover_generic(BASE, lambda _: html, 10)
    assert [row.name for row in rows] == ["First Travel", "Second Travel"]
    assert rows[0].phone_numbers == ("+919879004565",)
    assert rows[1].phone_numbers == ()
    assert all(row.evidence_url == BASE for row in rows)


def test_challenge_rejected_without_fetching_scripts():
    html = """<title>Checking your browser</title>
    <form action='/.lsrecap/recaptcha?'></form>
    <a href='https://other.example.net'>Other</a>"""
    with pytest.raises(DirectoryChallengeError, match="CAPTCHA"):
        discover_generic(BASE, lambda _: html, 5)


def test_ordinary_captcha_widget_does_not_block_listing():
    html = """<title>Member listing</title><form id='challenge-form'></form>
    <a href='https://first.example.net'>First Travel</a>"""
    assert len(discover_generic(BASE, lambda _: html, 5)) == 1
