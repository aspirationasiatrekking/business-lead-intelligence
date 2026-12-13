# ruff: noqa: E501
import pytest

from src.lead_intelligence.services.generic_directory import discover_generic

TAASL = "https://taasl.lk/members-directory/"
SATSA = "https://www.satsa.co.za/membership-directory/corporate"
AD = '<a href="https://1.envato.market/4ekr0r">Unlock Your Online Growth</a>'


def test_taasl_records_exclude_ad_and_contact_person():
    html = f"""<main>{AD}<div id="tam-results"><div class="tam-wrapper">
    <div class="tam-row"><div><div class="tam-name">First Travel</div>
    <div>12 Market Road, Colombo</div></div><div>Contact Name: Example Person</div></div>
    <div class="tam-row"><div><div class="tam-name">Second Travel</div>
    <div>45 Main Street, Colombo</div></div></div>
    <div class="tam-row"><div><div class="tam-name">Missing Address</div>
    <div></div></div></div></div></div></main>"""
    rows = discover_generic(TAASL, lambda _: html, 100)
    assert [row.name for row in rows] == ["First Travel", "Second Travel"]
    assert rows[0].address == "12 Market Road, Colombo"
    assert all(
        row.website is None and not row.emails and not row.phone_numbers for row in rows
    )
    assert len(discover_generic(TAASL, lambda _: html, 1)) == 1


@pytest.mark.parametrize(
    "source",
    [
        TAASL,
        SATSA,
        "https://kcta.co.ke/tour-operators/",
        "https://www.atta.or.th/members-directory/",
        "https://www.tourismexportcouncil.org.nz/members/inbound-members/",
    ],
)
def test_empty_reviewed_listing_does_not_admit_promotional_links(source):
    assert discover_generic(source, lambda _: AD, 100) == []


def test_satsa_observed_profile_and_identity_match():
    html = f"""<main>{AD}<div class="membership-listing-content">
    <div class="membership-listing-title"><h2><a href="/membership-directory/corporate/123#page-member-ajax">First Travel</a></h2></div></div>
    <div class="membership-listing-content"><div class="membership-listing-title"><h2><a href="/membership-directory/corporate/456#page-member-ajax">Second Travel</a></h2></div></div>
    <div class="membership-listing-content"><div class="membership-listing-title"><h2><a href="https://other.example.com/membership-directory/corporate/789#page-member-ajax">Third Travel</a></h2></div></div></main>"""
    calls = []

    def profile(url):
        calls.append(url)
        name = "First Travel" if url.endswith("123") else "Unrelated Company"
        return f"<article><h2>{name}</h2><p>Email: info@first.example.com</p></article>"

    rows = discover_generic(SATSA, lambda _: html, 100, fetch_profile=profile)
    assert calls == [SATSA + "/123", SATSA + "/456"]
    assert [row.name for row in rows] == ["First Travel"]
    assert rows[0].evidence_url == SATSA + "/123"


def test_sponsored_external_anchor_is_not_a_lead():
    html = '<a rel="sponsored" href="https://advertiser.example.com">Example Advertiser</a>'
    assert (
        discover_generic("https://directory.example.org/members", lambda _: html, 100)
        == []
    )
