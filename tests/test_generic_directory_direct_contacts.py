from unittest.mock import patch

from src.lead_intelligence.models.extraction_status import ExtractionStatus
from src.lead_intelligence.services import directory_pipeline
from src.lead_intelligence.services.generic_directory import discover_generic
from src.lead_intelligence.services.wild_apricot_directory import WildApricotPreview

SOURCE = (
    "https://registry.example.gov.in/directory?stateCode=DL&categoryCode=02&pageno=3"
)


def test_contact_cards_without_websites_keep_separate_evidence():
    html = """<main><div class="card"><h2>First Travel</h2>
    <p><img alt="location">10 Market Road, Delhi 110001</p>
    <p><img alt="mail">first@example.org</p>
    <p><img alt="call">9811083254</p></div>
    <div class="card"><h2>Second Travel</h2>
    <a href="mailto:second@example.net">Email</a>
    <a href="tel:+919879004565">Call</a></div>
    <footer>publisher@example.org</footer></main>"""
    rows = discover_generic(SOURCE, lambda _: html, 5)
    assert [row.name for row in rows] == ["First Travel", "Second Travel"]
    assert rows[0].website is None
    assert rows[0].address == "10 Market Road, Delhi 110001"
    assert rows[0].emails == ("first@example.org",)
    assert rows[0].phone_numbers == ("+919811083254",)
    assert rows[1].emails == ("second@example.net",)
    assert rows[1].phone_numbers == ("+919879004565",)
    assert all(row.evidence_url == SOURCE for row in rows)
    with (
        patch.object(directory_pipeline, "discover_live_directory") as discover,
        patch.object(directory_pipeline, "ContactDiscoveryService") as contacts,
    ):
        discover.return_value = WildApricotPreview(2, 2, rows)
        result = directory_pipeline.extract_directory(SOURCE, limit=5)
        contacts.assert_not_called()
    assert result.businesses[0].email_sources == {"first@example.org": [SOURCE]}
    assert result.businesses[0].extraction_status == ExtractionStatus.SUCCESS
    assert result.businesses[0].lead_score is not None


def test_named_links_in_record_headers_and_bare_www():
    html = """<header><a href="https://publisher.example.org">Publisher</a></header>
    <article><header><a href="www.first.example.org">First Travel</a></header>
    <p>Travel company.</p></article>
    <article><a href=" https://second.example.org ">Second Travel</a></article>"""
    rows = discover_generic(SOURCE, lambda _: html, 5)
    assert [row.name for row in rows] == ["First Travel", "Second Travel"]
    assert rows[0].website == "https://www.first.example.org"


def test_publisher_contact_is_not_a_business_record():
    html = """<main><h2>Get in touch</h2><p>info@example.org</p></main>"""
    assert discover_generic(SOURCE, lambda _: html, 5) == []
