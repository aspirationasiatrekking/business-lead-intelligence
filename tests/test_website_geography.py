import json

import pytest

from src.lead_intelligence.models.business import Business
from src.lead_intelligence.services.website_geography import enrich_website_geography

URL = "https://example.com/"


def organization(**address):
    return {
        "@type": "TravelAgency",
        "name": "Example Travel",
        "address": {
            "@type": "PostalAddress",
            "addressCountry": "AU",
            "addressLocality": "Sydney",
            "addressRegion": "NSW",
            **address,
        },
    }


def page(*nodes):
    return '<script type="application/ld+json">' + json.dumps(nodes) + "</script>"


def test_named_structured_address():
    business = Business(name="Example Travel")
    enrich_website_geography(business, page(organization()), URL)
    assert (business.country_code, business.city, business.state) == (
        "AU",
        "Sydney",
        "NSW",
    )
    assert business.geographic_sources["country_code"] == [URL]
    assert business.address is None
    enrich_website_geography(business, page(organization()), URL)
    assert business.geographic_sources["country_code"] == [URL]


@pytest.mark.parametrize(
    "nodes",
    [
        [{**organization(), "name": "Unrelated Business"}],
        [organization(), organization(addressLocality="Melbourne")],
        [organization(addressCountry="unknown")],
        [organization(addressCountry="in")],
        [organization(addressLocality="")],
        [organization(), {**organization(), "address": []}],
        [{"@type": "Person", "name": "Example Travel", "address": {}}],
    ],
)
def test_ambiguous_or_invalid_evidence_abstains(nodes):
    business = Business(name="Example Travel")
    enrich_website_geography(business, page(*nodes), URL)
    assert business.country_code is None
    assert business.city is None


def test_existing_conflicting_country_is_preserved():
    business = Business(name="Example Travel", country_code="NZ")
    enrich_website_geography(business, page(organization()), URL)
    assert business.country_code == "NZ"
    assert business.city is None


def test_graph_and_malformed_json():
    business = Business(name="Example Travel")
    html = '<script type="application/ld+json">{invalid}</script>'
    enrich_website_geography(business, html, URL)
    assert business.country_code is None
    enrich_website_geography(business, page({"@graph": [organization()]}), URL)
    assert business.country_code == "AU"


def test_malformed_structured_locality_is_not_persisted():
    business = Business(name="Example Travel")
    html = page(organization(addressLocality="321 Kent St", addressRegion="Sydney"))
    enrich_website_geography(business, html, URL)
    assert business.country_code == "AU"
    assert business.city is None
    assert business.state is None


def test_complete_structured_address_repairs_malformed_fields():
    business = Business(name="Example Travel")
    html = page(
        organization(
            addressLocality="321 Kent St",
            addressRegion="Sydney",
            streetAddress="Level 21/321 Kent St, Sydney NSW 2000",
        )
    )
    enrich_website_geography(business, html, URL)
    assert (business.city, business.state) == ("Sydney", "New South Wales")
    assert business.address is None


def test_structured_and_full_address_conflict_abstains():
    business = Business(name="Example Travel")
    html = page(organization(streetAddress="123 Collins St, Melbourne VIC 3000"))
    enrich_website_geography(business, html, URL)
    assert business.country_code is None
    assert business.city is None


def test_existing_bad_fields_not_overwritten_by_ordinary_enrichment():
    business = Business(name="Example Travel", city="321 Kent St", state="Sydney")
    enrich_website_geography(business, page(organization()), URL)
    assert business.city == "321 Kent St"
    assert business.state == "Sydney"


def test_structured_address_conflicting_country_abstains():
    business = Business(name="Example Travel")
    html = page(organization(streetAddress="123 Main St, Auckland, New Zealand"))
    enrich_website_geography(business, html, URL)
    assert business.country_code is None


def test_city_may_have_same_name_as_state():
    business = Business(name="Example Travel")
    html = page(
        organization(
            addressCountry="US", addressLocality="New York", addressRegion="NY"
        )
    )
    enrich_website_geography(business, html, URL)
    assert business.city == "New York"
    assert business.state == "NY"
