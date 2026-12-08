"""Read-only review suggestions; never rewrite canonical records or contacts."""

from urllib.parse import urlsplit

from src.lead_intelligence.services.postal_geography import (
    PostalGeography,
    normalize_state,
    parse_postal_address,
    plausible_city,
)


def propose_geography(
    address: str | None,
    country_code: str | None,
    city: str | None,
    state: str | None,
) -> PostalGeography | None:
    """Suggest a complete address-derived pair only if it does not contradict
    a plausible existing locality or recognized subdivision.
    """
    parsed = parse_postal_address(address, country_code)
    if parsed is None:
        return None
    if plausible_city(city) and city.casefold() != parsed.city.casefold():
        return None
    existing_state = normalize_state(parsed.country_code, state)
    if existing_state and existing_state != parsed.state:
        return None
    if (city, state, country_code) == (
        parsed.city,
        parsed.state,
        parsed.country_code,
    ):
        return None
    return parsed


def off_host_email_domains(website: str | None, emails: list[str]) -> list[str]:
    """Flag domains for human review, not as proven unrelated contacts."""
    if not website:
        return []
    try:
        host = urlsplit(website).hostname
    except ValueError:
        return []
    if not host:
        return []
    host = host.lower().rstrip(".").removeprefix("www.")
    domains = set()
    for email in emails:
        if not isinstance(email, str) or "@" not in email:
            continue
        domain = email.rsplit("@", 1)[-1].lower().rstrip(".")
        if domain and domain != host and not domain.endswith("." + host):
            domains.add(domain)
    return sorted(domains)
