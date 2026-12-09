"""Bounded heuristic discovery of public static business directories."""

import json
import re
from collections.abc import Callable
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

from bs4 import BeautifulSoup

from src.lead_intelligence.extractors.contact_extractor import (
    extract_emails,
    extract_phone_numbers,
    normalize_phone_number,
)
from src.lead_intelligence.models.directory_request import validate_public_directory_url
from src.lead_intelligence.services.directory_discovery import (
    DirectoryCandidate,
    _candidate_url,
    _host,
)

MAX_LISTINGS = 5
MAX_PROFILES = 20
MAX_ANCHORS = 2000
MAX_JSONLD_BYTES = 256 * 1024
MAX_JSONLD_NODES = 1000
_ORGANIZATION_TYPES = {
    "Organization",
    "LocalBusiness",
    "TravelAgency",
    "Corporation",
    "TouristInformationCenter",
    "LodgingBusiness",
    "Hotel",
}
_GENERIC = re.compile(
    r"(?:visit (?:our |the )?website|website|web site|"
    r"view (?:profile|details)|read more|learn more|click here|"
    r"more|details|here|home|contact|about|privacy|terms|"
    r"next|previous|download|login|sign in|contact us|about us|"
    r"get in touch|customer support|support|directory|members)",
    re.I,
)
_PROFILE = re.compile(
    r"/(?:members?|companies|businesses|profiles?|directory|listings?)/[^/]+/?$", re.I
)
_FILE = re.compile(r"\.(?:pdf|zip|png|jpg|jpeg|svg|gif|docx?|xlsx?)$", re.I)


def _name(text: str) -> str | None:
    text = " ".join(text.split())
    if (
        not 2 <= len(text) <= 250
        or len(text.casefold().encode("utf-8")) > 512
        or "\x00" in text
        or "@" in text
        or not any(c.isalpha() for c in text)
    ):
        return None
    # Decorative link arrows must not turn a generic label into a name.
    label = text.strip(" ↗↘→←↑↓»›«‹➜➔⤴⤢\ufe0f")
    if _GENERIC.fullmatch(label) or text.lower().startswith(
        ("http://", "https://", "www.")
    ):
        return None
    return text


def _internal(base: str, href: str) -> str | None:
    try:
        url = validate_public_directory_url(urljoin(base, href))
        return url if urlsplit(url).netloc == urlsplit(base).netloc else None
    except ValueError:
        return None


def _external(base: str, href: str) -> str | None:
    try:
        href = href.strip()
        if re.fullmatch(r"www\.[A-Za-z0-9.-]+(?:/[^\s]*)?", href, re.I):
            href = "https://" + href
        url = _candidate_url(urljoin(base, href))
        if url and _host(url) != _host(base) and not _FILE.search(urlsplit(url).path):
            return url
    except ValueError:
        pass
    return None


def _types(node):
    values = node.get("@type", [])
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return set()
    return {
        value.removeprefix("https://schema.org/").removeprefix("http://schema.org/")
        for value in values
        if isinstance(value, str)
    }


def _structured_candidates(soup, base: str):
    """Use explicit organizations inside ItemList, not publisher/site metadata."""
    remaining_bytes = MAX_JSONLD_BYTES
    remaining_nodes = MAX_JSONLD_NODES
    for script in soup.find_all("script", type="application/ld+json", limit=20):
        raw = script.string
        if not isinstance(raw, str):
            continue
        size = len(raw.encode("utf-8"))
        if size > remaining_bytes:
            continue
        remaining_bytes -= size
        try:
            root = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        stack = [root]
        while stack and remaining_nodes:
            remaining_nodes -= 1
            node = stack.pop()
            if isinstance(node, list):
                available = max(0, remaining_nodes - len(stack))
                stack.extend(reversed(node[:available]))
                continue
            if not isinstance(node, dict):
                continue
            graph = node.get("@graph")
            if isinstance(graph, list):
                stack.append(graph)
            if "ItemList" not in _types(node):
                continue
            items = node.get("itemListElement")
            if not isinstance(items, list):
                continue
            for entry in items[:remaining_nodes]:
                remaining_nodes -= 1
                if not isinstance(entry, dict):
                    continue
                item = entry.get("item") if "ListItem" in _types(entry) else entry
                if not isinstance(item, dict) or not (
                    _types(item) & _ORGANIZATION_TYPES
                ):
                    continue
                label, href = item.get("name"), item.get("url")
                if isinstance(label, str) and isinstance(href, str):
                    name, website = _name(label), _external(base, href)
                    if name and website:
                        yield name, website
        if not remaining_nodes:
            break


def _page(html: str, *, structured_base: str | None = None):
    soup = BeautifulSoup(html, "html.parser")
    next_link = soup.select_one('a[rel~="next"], link[rel~="next"]')
    href = next_link.get("href") if next_link else None
    structured = (
        list(_structured_candidates(soup, structured_base)) if structured_base else []
    )
    for node in soup(["script", "style", "template", "nav", "footer", "aside", "form"]):
        if node.parent is not None:
            node.decompose()
    for header in soup.find_all("header"):
        if header.parent is not None and not header.find_parent(
            ["article", "li", "section", "main"]
        ):
            header.decompose()
    return soup, href if isinstance(href, str) else None, structured


def _context(anchor):
    for parent in anchor.parents:
        if parent.name in {"body", "html", "main", "section", "[document]"}:
            break
        if parent.name in {"tr", "li", "article"} or any(
            re.search(r"member|company|business|listing|card|profile", str(c), re.I)
            for c in parent.get("class", [])
        ):
            headings = parent.select("h2,h3,h4,th,strong", limit=21)
            # A wrapper containing multiple named headings is not one member.
            if len(parent.select("h2,h3,h4", limit=2)) > 1:
                continue
            for heading in headings[:20]:
                name = _name(heading.get_text(" ", strip=True))
                if name:
                    return name
            if parent.name == "tr":
                cell = parent.select_one("td")
                if cell:
                    name = _name(cell.get_text(" ", strip=True))
                    if name:
                        return name
            # Keep looking past nested button wrappers for the member heading.
    return None


def _contact_fields(node, base: str, name: str):
    """Read explicitly labelled contact fields within one bounded listing."""
    emails = extract_emails(node.get_text(" ", strip=True))[:10]
    phones = []
    address = None
    # National government registry suffix is a phone-parsing hint only.
    # Ordinary country domains do not establish a member's location.
    match = re.search(r"\.gov\.([a-z]{2})$", _host(base))
    region = match.group(1).upper() if match else None
    websites = set()
    for link in node.select("a[href]", limit=50):
        href = link.get("href", "")
        if not isinstance(href, str):
            continue
        scheme, _, target = href.partition(":")
        if scheme.lower() == "mailto":
            emails.extend(extract_emails(unquote(target.split("?", 1)[0])))
        elif scheme.lower() == "tel":
            phone = normalize_phone_number(unquote(target.split(";", 1)[0]), region)
            if phone:
                phones.append(phone)
        else:
            label = link.get_text(" ", strip=True).lower()
            icon = link.select_one("img[alt]")
            if icon:
                label += " " + str(icon.get("alt", "")).lower()
            if (
                "website" in label
                or label.startswith(("www.", "http"))
                or label == name.casefold()
            ):
                website = _external(base, href)
                if website:
                    websites.add(website)
    for field in node.select("p,li,td,div,span,address", limit=150):
        text = field.get_text(" ", strip=True)
        if not text or len(text) > 500:
            continue
        icon = field.select_one("img[alt]")
        label = str(icon.get("alt", "")).strip().lower() if icon else ""
        # Only leaf-like fields: do not treat a whole contact card as a phone.
        if len(field.select("img[alt]", limit=2)) > 1:
            continue
        phone_label = re.match(
            r"^(?:phone|telephone|tel|mobile|call)\s*[:\-]\s*", text, re.I
        )
        if label in {"call", "phone", "telephone", "mobile"} or phone_label:
            value = text[phone_label.end() :] if phone_label else text
            if len(value) <= 80:
                phones.extend(extract_phone_numbers(value, region=region))
        address_label = re.match(r"^(?:address|location)\s*[:\-]\s*", text, re.I)
        if address is None and (
            field.name == "address" or label in {"location", "address"} or address_label
        ):
            value = text[address_label.end() :] if address_label else text
            if (
                5 <= len(value) <= 500
                and len(value.casefold().encode("utf-8")) <= 1024
                and "@" not in value
                and "\x00" not in value
            ):
                address = value
        if len(text) <= 250 and (
            label == "website" or text.lower().startswith("website:")
        ):
            value = re.sub(r"^website:\s*", "", text, flags=re.I)
            if value.startswith(("https://", "http://", "www.")):
                website = _external(base, value)
                if website:
                    websites.add(website)
    return (
        tuple(dict.fromkeys(emails))[:10],
        tuple(dict.fromkeys(phones))[:10],
        address,
        next(iter(websites)) if len(websites) == 1 else None,
    )


def _direct_candidates(soup, base: str, source: str):
    """Discover contact-bearing cards/rows without requiring a website link."""
    for heading in soup.select("h2,h3,h4,h5", limit=MAX_ANCHORS):
        name = _name(heading.get_text(" ", strip=True))
        if not name:
            continue
        best = None
        for depth, parent in enumerate(heading.parents):
            if depth >= 6 or parent.name in {
                "body",
                "html",
                "main",
                "section",
                "[document]",
            }:
                break
            if len(parent.select("h2,h3,h4,h5", limit=2)) != 1:
                break
            if len(parent.get_text(" ", strip=True)) > 2500:
                break
            # A record must have a semantic container, recognizable record class,
            # or same-level repeated headings. Never read the whole page as a card.
            siblings = parent.find_next_siblings(parent.name, limit=10)
            siblings += parent.find_previous_siblings(parent.name, limit=10)
            record_scope = (
                parent.name in {"article", "li", "tr"}
                or any(
                    re.search(
                        r"member|company|business|listing|card|profile", str(c), re.I
                    )
                    for c in parent.get("class", [])
                )
                or any(sibling.select_one("h2,h3,h4,h5") for sibling in siblings)
            )
            if not record_scope:
                continue
            emails, phones, address, website = _contact_fields(parent, base, name)
            if emails or phones:
                best = DirectoryCandidate(
                    name, website, source, address, emails, phones, base
                )
                break
        if best:
            yield best
    # Table layouts often use the first cell as the business name.
    for row in soup.select("tr", limit=MAX_ANCHORS):
        cells = row.find_all("td", recursive=False, limit=20)
        if len(cells) < 2 or row.select_one("h2,h3,h4,h5"):
            continue
        name = _name(cells[0].get_text(" ", strip=True))
        if not name or "@" in name:
            continue
        if len(row.get_text(" ", strip=True)) > 2500:
            continue
        emails, phones, address, website = _contact_fields(row, base, name)
        if emails or phones:
            yield DirectoryCandidate(
                name, website, source, address, emails, phones, base
            )


def discover_generic(source: str, fetch: Callable[[str], str], limit: int):
    """Fetch at most five listings and twenty same-origin profiles; no guessing URLs."""
    validate_public_directory_url(source)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid result limit")
    candidates = []
    seen = set()
    visited = set()
    profiles = {}

    def filters(url):
        return {
            key.lower(): value
            for key, value in parse_qsl(urlsplit(url).query)
            if key.lower() not in {"page", "p", "pageno", "offset", "start", "limit"}
        }

    def add(name, website, candidate=None):
        if not name or len(candidates) >= limit:
            return
        candidate = candidate or DirectoryCandidate(name, website, source)
        if not website and not (candidate.emails or candidate.phone_numbers):
            return
        key = (
            name.casefold(),
            _host(website) if website else "",
            ()
            if website
            else (candidate.address, candidate.emails, candidate.phone_numbers),
        )
        if key not in seen:
            seen.add(key)
            candidates.append(candidate)

    url = source
    for _ in range(MAX_LISTINGS):
        if not url or url in visited or len(candidates) >= limit:
            break
        visited.add(url)
        soup, next_href, structured = _page(fetch(url), structured_base=url)
        for candidate in _direct_candidates(soup, url, source):
            add(candidate.name, candidate.website, candidate)
            if len(candidates) >= limit:
                break
        for anchor in soup.select("a[href]", limit=MAX_ANCHORS):
            if len(candidates) >= limit:
                break
            href = anchor.get("href")
            if (
                not isinstance(href, str)
                or "next" in anchor.get("rel", [])
                or "prev" in anchor.get("rel", [])
            ):
                continue
            label = anchor.get_text(" ", strip=True)
            text = _name(label)
            website = _external(url, href)
            if website:
                name = _context(anchor) or text
                if not name and label.lower().startswith(
                    ("https://", "http://", "www.")
                ):
                    visible = label if "://" in label else f"https://{label}"
                    try:
                        if _host(visible) == _host(website):
                            name = _host(website)
                    except ValueError:
                        pass
                add(name, website)
            else:
                profile = _internal(url, href)
                if (
                    profile
                    and profile not in visited
                    and _PROFILE.search(urlsplit(profile).path)
                    and len(profiles) < MAX_PROFILES
                ):
                    profiles.setdefault(profile, _context(anchor) or text)
        for name, website in structured:
            add(name, website)
        next_url = _internal(url, next_href) if next_href else None
        # Never silently drop or change a user's directory filters.
        url = next_url if next_url and filters(next_url) == filters(source) else None

    for profile, name in profiles.items():
        if len(candidates) >= limit:
            break
        if profile in visited:
            continue
        visited.add(profile)
        soup, _, _ = _page(fetch(profile))
        heading = soup.select_one("h1")
        name = name or (_name(heading.get_text(" ", strip=True)) if heading else None)
        # Only explicitly labelled website links on profile pages.
        websites = set()
        for anchor in soup.select("a[href]")[:MAX_ANCHORS]:
            label = anchor.get_text(" ", strip=True).lower()
            href = anchor.get("href")
            if isinstance(href, str) and (
                "website" in label or label.startswith(("http", "www."))
            ):
                website = _external(profile, href)
                if website:
                    websites.add(website)
        if len(websites) == 1:
            add(name, websites.pop())
    return candidates
