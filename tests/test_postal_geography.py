import pytest

from src.lead_intelligence.services.directory_quality import (
    off_host_email_domains,
    propose_geography,
)
from src.lead_intelligence.services.postal_geography import (
    PostalGeography,
    parse_postal_address,
    plausible_city,
)


@pytest.mark.parametrize(
    ("address", "country", "expected"),
    [
        (
            "Level 21/321 Kent St, Sydney NSW 2000",
            "AU",
            PostalGeography("AU", "Sydney", "New South Wales"),
        ),
        (
            "42 Example Road, Melbourne, VIC 3000, Australia",
            None,
            PostalGeography("AU", "Melbourne", "Victoria"),
        ),
        (
            "123 Main St, Seattle, WA 98101, United States",
            None,
            PostalGeography("US", "Seattle", "Washington"),
        ),
        (
            "123 Main St, New York NY 10001, United States",
            None,
            PostalGeography("US", "New York", "New York"),
        ),
        (
            "123 Main St, Toronto ON M5V 2T6, Canada",
            None,
            PostalGeography("CA", "Toronto", "Ontario"),
        ),
    ],
)
def test_supported_postal_formats(address, country, expected):
    assert parse_postal_address(address, country) == expected


@pytest.mark.parametrize(
    ("address", "country"),
    [
        ("Level 21/321 Kent St, Sydney NSW 2000", None),
        ("Level 21/321 Kent St, Sydney NSW 2000, Australia", "NZ"),
        ("123 Main St, Sydney NSW 200", "AU"),
        ("123 Main St, Sydney ZZ 2000", "AU"),
        ("123 Main St, 321 Kent St NSW 2000", "AU"),
        ("Sydney NSW 2000", "AU"),
        ("123 Main St, NSW 2000", "AU"),
        ("123 Main St, unknown NSW 2000", "AU"),
        ("123 Main St, Sydney NSW 2000\n", "AU"),
        ("123 Main St, Vancouver BC V6B 1A1", "US"),
        ("123 Main St, London SW1A 1AA, United Kingdom", None),
    ],
)
def test_unsupported_or_conflicting_formats_abstain(address, country):
    assert parse_postal_address(address, country) is None


@pytest.mark.parametrize("value", [None, "321 Kent St", "Main Road", "unknown", "_"])
def test_bad_city(value):
    assert not plausible_city(value)


def test_review_suggests_aat_kings_style_correction():
    address = "Level 21/321 Kent St, Sydney NSW 2000"
    expected = PostalGeography("AU", "Sydney", "New South Wales")
    assert propose_geography(address, "AU", "321 Kent St", "Sydney") == expected
    assert propose_geography(address, "AU", "Melbourne", "Sydney") is None
    assert propose_geography(address, "AU", "Sydney", "VIC") is None
    assert propose_geography(address, "AU", "Sydney", "New South Wales") is None


def test_email_domain_review_does_not_delete_or_claim_ownership():
    emails = [
        "sales@aatkings.com.au",
        "compliance@atas.com.au",
        "info@aatkings.com",
        "sales@mail.aatkings.com",
    ]
    original = emails.copy()
    assert off_host_email_domains("https://www.aatkings.com", emails) == [
        "aatkings.com.au",
        "atas.com.au",
    ]
    assert emails == original
