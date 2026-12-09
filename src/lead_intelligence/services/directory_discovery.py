"""Offline discovery of candidate business links from reviewed directory markup."""

from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from src.lead_intelligence.utils.url_utils import is_public_ip, normalize_website_url
from src.lead_intelligence.utils.website_policy import is_candidate_business_website

MAX_HTML_BYTES = 5 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class DirectoryCandidate:
    name: str
    website: str | None
    source_url: str
    address: str | None = None
    emails: tuple[str, ...] = ()
    phone_numbers: tuple[str, ...] = ()
    evidence_url: str | None = None


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").rstrip(".").lower().removeprefix("www.")


def _candidate_url(url: str) -> str | None:
    if not is_candidate_business_website(url):
        return None
    parsed = urlsplit(url)
    if parsed.port not in (None, 80, 443):
        return None
    host = _host(url)
    if ":" in host or all(c.isdigit() or c == "." for c in host):
        if not is_public_ip(host):
            return None
    if host.endswith((".local", ".internal", ".localhost", ".test")):
        return None
    return normalize_website_url(url)


def discover_candidates(
    html: str, source_url: str, *, selector: str, limit: int = 100
) -> list[DirectoryCandidate]:
    """Parse explicitly selected member anchors; never perform network I/O.

    Candidates require human review. Link text is not proof of business identity.
    """
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100")
    if not selector.strip() or len(selector) > 200:
        raise ValueError("Provide a bounded member-link CSS selector")
    if len(html.encode("utf-8")) > MAX_HTML_BYTES:
        raise ValueError("Directory HTML exceeds size limit")
    if not _candidate_url(source_url):
        raise ValueError("Invalid directory URL")
    soup = BeautifulSoup(html, "html.parser")
    for element in soup(["script", "style", "template", "nav", "footer", "header"]):
        element.decompose()
    candidates = []
    seen = set()
    for anchor in soup.select(selector):
        if anchor.name != "a":
            continue
        href = anchor.get("href")
        if not isinstance(href, str) or not href.strip():
            continue
        try:
            website = _candidate_url(urljoin(source_url, href.strip()))
        except ValueError:
            continue
        if not website or _host(website) == _host(source_url):
            continue
        name = " ".join(anchor.get_text(" ", strip=True).split())
        if not name or len(name) > 250:
            continue
        key = (name.casefold(), website)
        if key in seen:
            continue
        seen.add(key)
        candidates.append(DirectoryCandidate(name, website, source_url))
        if len(candidates) == limit:
            break
    return candidates
