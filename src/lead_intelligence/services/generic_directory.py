"""Bounded heuristic discovery of public static business directories."""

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
    if _GENERIC.fullmatch(text) or text.lower().startswith(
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


def _page(html: str):
    soup = BeautifulSoup(html, "html.parser")
    next_link = soup.select_one('a[rel~="next"], link[rel~="next"]')
    href = next_link.get("href") if next_link else None
    for node in soup(
        ["script", "style", "template", "nav", "footer", "header", "aside", "form"]
    ):
        node.decompose()
    return soup, href if isinstance(href, str) else None


def _context(anchor):
    for parent in anchor.parents:
        if parent.name in {"body", "html", "main", "section", "[document]"}:
            break
        if parent.name in {"tr", "li", "article"} or any(
            re.search(r"member|company|business|listing|card|profile", str(c), re.I)
            for c in parent.get("class", [])
        ):
            heading = parent.select_one("h2,h3,h4,th,strong")
            if heading:
                name = _name(heading.get_text(" ", strip=True))
                if name:
                    return name
            if parent.name == "tr":
                cell = parent.select_one("td")
                if cell:
                    return _name(cell.get_text(" ", strip=True))
            break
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
            and (name.casefold(), website) not in seen
            and len(candidates) < limit
        ):
            seen.add((name.casefold(), website))
            candidates.append(DirectoryCandidate(name, website, source))

    url = source
    for _ in range(MAX_LISTINGS):
        if not url or url in visited or len(candidates) >= limit:
            break
        visited.add(url)
        soup, next_href = _page(fetch(url))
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
        url = _internal(url, next_href) if next_href else None

    for profile, name in profiles.items():
        if len(candidates) >= limit:
            break
        if profile in visited:
            continue
        visited.add(profile)
        soup, _ = _page(fetch(profile))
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
