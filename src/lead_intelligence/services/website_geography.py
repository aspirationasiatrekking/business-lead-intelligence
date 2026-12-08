"""Read conservative, name-matched JSON-LD geography from an existing page."""

import json
from dataclasses import dataclass
from unicodedata import category

from bs4 import BeautifulSoup

from src.lead_intelligence.models.business import Business
from src.lead_intelligence.services.postal_geography import (
    POSTAL_PATTERNS,
    explicit_address_country,
    normalize_state,
    parse_postal_address,
    plausible_city,
    region_abbreviation,
)
from src.lead_intelligence.utils.country_utils import (
    find_country_code,
    get_country_name,
)

MAX_JSONLD_BYTES = 128 * 1024
MAX_SCRIPTS = 32
ORGANIZATION_TYPES = {"Organization", "LocalBusiness", "TravelAgency"}


def _text(value, limit=250):
    if not isinstance(value, str) or len(value) > limit:
        return None
    if any(category(char).startswith("C") for char in value):
        return None
    return " ".join(value.split()) or None


def _key(value):
    return value.casefold() if value else None


def _types(node):
    values = node.get("@type")
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return set()
    return {
        item.removeprefix("https://schema.org/").removeprefix("http://schema.org/")
        for item in values
        if isinstance(item, str)
    }


@dataclass(frozen=True, slots=True)
class AddressEvidence:
    country_code: str
    city: str | None
    state: str | None
    street: str | None
    postcode: str | None


def _address(node):
    address = node.get("address")
    if not isinstance(address, dict) or "PostalAddress" not in _types(address):
        return None
    raw_country = address.get("addressCountry")
    if isinstance(raw_country, dict):
        raw_country = raw_country.get("name")
    country = _text(raw_country)
    city = _text(address.get("addressLocality"))
    if not country or not city:
        return None
    # Do not interpret arbitrary abbreviations as countries.
    if len(country) == 2 and not (country.isascii() and country.isupper()):
        return None
    code = find_country_code(country)
    if not code:
        return None
    state = _text(address.get("addressRegion"))
    street = _text(address.get("streetAddress"))
    postcode = _text(address.get("postalCode"), 32)
    street_country = explicit_address_country(street)
    if street_country and street_country != code:
        return None
    valid_city = city if plausible_city(city) else None
    # Validate known postal regions. Unknown formats keep the original region
    # only when it is not an obvious street fragment or placeholder.
    if code in POSTAL_PATTERNS:
        canonical_state = normalize_state(code, state)
        # Preserve the original valid abbreviation for compatibility. For an
        # independently parsed address use its canonical region name instead.
        valid_state = state if canonical_state else None
        if region_abbreviation(code, valid_city):
            valid_city = None
        parsed = parse_postal_address(street, code)
        if parsed is not None:
            if valid_city and _key(valid_city) != _key(parsed.city):
                return None
            if canonical_state and _key(canonical_state) != _key(parsed.state):
                return None
            # A malformed locality/region pair may be repaired only by a
            # complete postal ending in the same structured address.
            valid_city = parsed.city
            valid_state = parsed.state
    else:
        valid_state = state if plausible_city(state) else None
    return AddressEvidence(code, valid_city, valid_state, street, postcode)


def enrich_website_geography(business: Business, html: str, source_url: str) -> None:
    """Fill missing geography only from one unambiguous named organization.

    Caller must supply HTML from the already validated official website.
    This function performs no network I/O and never overwrites known values.
    """
    if business.geographic_conflicts or not html or len(html) > 5 * 1024 * 1024:
        return
    soup = BeautifulSoup(html, "html.parser")
    matches = set()
    scripts = soup.find_all("script", type="application/ld+json", limit=MAX_SCRIPTS + 1)
    if len(scripts) > MAX_SCRIPTS:
        return
    for script in scripts:
        raw = script.string
        if not raw or len(raw.encode("utf-8", errors="replace")) > MAX_JSONLD_BYTES:
            continue
        try:
            document = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        roots = document if isinstance(document, list) else [document]
        for root in roots:
            if not isinstance(root, dict):
                continue
            graph = root.get("@graph")
            nodes = [root, *graph] if isinstance(graph, list) else [root]
            for node in nodes:
                if not isinstance(node, dict):
                    continue
                if not (_types(node) & ORGANIZATION_TYPES):
                    continue
                if _key(_text(node.get("name"))) != _key(business.name):
                    continue
                if "address" not in node:
                    continue
                evidence = _address(node)
                if evidence is None:
                    # A matching organization with unresolved address is ambiguous.
                    return
                matches.add(evidence)
    if len(matches) != 1:
        return
    evidence = next(iter(matches))
    fields = {
        "country_code": evidence.country_code,
        "country": get_country_name(evidence.country_code),
        "city": evidence.city,
        "state": evidence.state,
    }
    if any(
        getattr(business, field)
        and value
        and not (
            _key(getattr(business, field)) == _key(value)
            or (
                field == "state"
                and normalize_state(evidence.country_code, value) is not None
                and normalize_state(evidence.country_code, value)
                == normalize_state(evidence.country_code, getattr(business, field))
            )
        )
        for field, value in fields.items()
    ):
        return
    for field, value in fields.items():
        if value and getattr(business, field) is None:
            setattr(business, field, value)
            business.geographic_sources.setdefault(field, []).append(source_url)
            business.invalidate_score()
    # Do not synthesize a new street address: it participates in canonical identity.
