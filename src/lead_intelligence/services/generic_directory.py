"""Bounded heuristic discovery of public static business directories."""

import json
import re
from collections.abc import Callable
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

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
    r"next|previous|download|login|sign in)",
    re.I,
)
_PROFILE = re.compile(
    r"/(?:members?|companies|businesses|profiles?|directory|listings?)/[^/]+/?$", re.I
)
_FILE = re.compile(r"\.(?:pdf|zip|png|jpg|jpeg|svg|gif|docx?|xlsx?)$", re.I)


def _name(text: str) -> str | None:
    text = " ".join(text.split())
    if not 2 <= len(text) <= 250 or not any(c.isalpha() for c in text):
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
    for node in soup(
        ["script", "style", "template", "nav", "footer", "header", "aside", "form"]
    ):
        node.decompose()
    return soup, href if isinstance(href, str) else None, structured


def _context(anchor):
    for parent in anchor.parents:
        if parent.name in {"body", "html", "main", "section", "[document]"}:
            break
        if parent.name in {"tr", "li", "article"} or any(
            re.search(r"member|company|business|listing|card|profile", str(c), re.I)
            for c in parent.get("class", [])
        ):
            for heading in parent.select("h2,h3,h4,th,strong")[:20]:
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


def discover_generic(source: str, fetch: Callable[[str], str], limit: int):
    """Fetch at most five listings and twenty same-origin profiles; no guessing URLs."""
    validate_public_directory_url(source)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid result limit")
    candidates = []
    seen = set()
    visited = set()
    profiles = {}

    def add(name, website):
        if (
            name
            and website
            and (name.casefold(), _host(website)) not in seen
            and len(candidates) < limit
        ):
            seen.add((name.casefold(), _host(website)))
            candidates.append(DirectoryCandidate(name, website, source))

    url = source
    for _ in range(MAX_LISTINGS):
        if not url or url in visited or len(candidates) >= limit:
            break
        visited.add(url)
        soup, next_href, structured = _page(fetch(url), structured_base=url)
        for anchor in soup.select("a[href]")[:MAX_ANCHORS]:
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
        url = _internal(url, next_href) if next_href else None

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
