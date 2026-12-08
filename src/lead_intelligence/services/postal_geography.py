"""Conservative parsing of explicit country-specific postal address endings."""

import re
from dataclasses import dataclass
from functools import lru_cache
from unicodedata import category

import pycountry

from src.lead_intelligence.utils.country_utils import find_country_code

# Support only formats for which we have explicit rules. Never guess a country
# from a telephone number, website suffix, postcode, or association membership.
POSTAL_PATTERNS = {
    "AU": r"[0-9]{4}",
    "US": r"[0-9]{5}(?:-[0-9]{4})?",
    "CA": r"[A-Z][0-9][A-Z] ?[0-9][A-Z][0-9]",
}
PLACEHOLDERS = {"unknown", "none", "n/a", "na", "not available", "null"}
STREET_SUFFIX = re.compile(
    r"\b(?:street|st|road|rd|avenue|ave|lane|ln|boulevard|blvd|drive|dr|"
    r"suite|floor|unit|level)\.?$",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class PostalGeography:
    country_code: str
    city: str
    state: str


def plausible_city(value: str | None) -> bool:
    """Reject obvious street fragments, placeholders and control characters."""
    if not isinstance(value, str) or not 1 <= len(value) <= 100:
        return False
    if value.casefold() in PLACEHOLDERS or STREET_SUFFIX.search(value):
        return False
    # Abstain on numeric locality names rather than guessing they are streets.
    return any(char.isalpha() for char in value) and all(
        char.isalpha() or category(char).startswith("M") or char in " -.'’"
        for char in value
    )


@lru_cache(maxsize=3)
def subdivisions(code: str) -> dict[str, str]:
    if code not in POSTAL_PATTERNS:
        return {}
    # Limit the lookup to first-level subdivisions of the explicit country.
    names = {}
    for item in pycountry.subdivisions.get(country_code=code) or []:
        if item.parent_code is None:
            names[item.code.split("-", 1)[1].casefold()] = item.name
            names[item.name.casefold()] = item.name
    return names


def normalize_state(code: str, value: str | None) -> str | None:
    if value is None:
        return None
    return subdivisions(code).get(value.casefold())


def region_abbreviation(code: str, value: str | None) -> bool:
    return bool(
        value
        and value.isascii()
        and value.isupper()
        and len(value) <= 3
        and normalize_state(code, value)
    )


def explicit_address_country(address: str | None) -> str | None:
    if not isinstance(address, str) or "," not in address:
        return None
    suffix = address.rsplit(",", 1)[-1].strip()
    if len(suffix) == 2 and not (suffix.isascii() and suffix.isupper()):
        return None
    return find_country_code(suffix)


def parse_postal_address(
    address: str | None, country_code: str | None = None
) -> PostalGeography | None:
    """Require a known country, comma-delimited street, city, state and postcode.

    This is syntax/evidence validation, not postal deliverability verification.
    Ambiguous addresses and unsupported country formats remain unchanged.
    """
    if not isinstance(address, str) or not 1 <= len(address) <= 1000:
        return None
    if any(category(char).startswith("C") for char in address):
        return None
    parts = [" ".join(part.split()) for part in address.split(",")]
    if len(parts) < 2 or any(not part for part in parts):
        return None
    # A country must be a separate final component. Never interpret a trailing
    # region/postcode component as a country name.
    suffix_code = explicit_address_country(address)
    if suffix_code:
        if country_code and country_code != suffix_code:
            return None
        country_code = suffix_code
        parts.pop()
    if country_code not in POSTAL_PATTERNS or len(parts) < 2:
        return None
    # A final component can be "Sydney NSW 2000" or "NSW 2000" with the
    # preceding comma-separated component supplying the city.
    tail = parts[-1]
    postal = POSTAL_PATTERNS[country_code]
    for region, state in sorted(
        subdivisions(country_code).items(), key=lambda pair: -len(pair[0])
    ):
        match = re.fullmatch(
            rf"(?:(?P<city>.+) )?{re.escape(region)} (?P<postal>{postal})",
            tail,
            re.IGNORECASE,
        )
        if not match:
            continue
        city = match.group("city")
        if city is None:
            if len(parts) < 3:
                return None
            city = parts[-2]
        if not plausible_city(city) or region_abbreviation(country_code, city):
            return None
        return PostalGeography(country_code, city, state)
    return None
