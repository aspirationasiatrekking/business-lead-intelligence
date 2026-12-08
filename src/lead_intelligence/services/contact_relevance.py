"""Rank likely first-party email addresses without removing contact evidence."""

from urllib.parse import urlsplit


def prioritize_website_emails(website: str | None, emails: list[str]) -> list[str]:
    """Stable ordering: same-host/subdomain email domains precede others.

    This is a conservative presentation hint, not proof of ownership. Related
    country domains and external mail providers remain in the export unchanged.
    """
    try:
        host = urlsplit(website or "").hostname
    except ValueError:
        return list(emails)
    if not host:
        return list(emails)
    host = host.lower().rstrip(".").removeprefix("www.")

    def priority(email: str) -> int:
        if "@" not in email:
            return 1
        domain = email.rsplit("@", 1)[-1].lower().rstrip(".")
        return int(not (domain == host or domain.endswith("." + host)))

    return sorted(emails, key=priority)
