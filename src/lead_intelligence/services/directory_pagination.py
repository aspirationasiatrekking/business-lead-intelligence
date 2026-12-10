"""Follow explicit static listing links, never invent or broaden a crawl."""

import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from src.lead_intelligence.models.directory_request import (
    PAGINATION_POSITION_KEYS,
    validate_public_directory_url,
)

MAX_PAGINATION_LINKS = 2000
_PAGE_PATH = re.compile(r"(.*)/page/([0-9]{1,6})/?$")
_NUMBER = re.compile(r"(?:page\s+)?([0-9]{1,6})", re.I)
_NEXT = re.compile(r"next(?:\s+page)?", re.I)
_PAGINATION_SELECTOR = (
    'a[rel~="next"], link[rel~="next"], a[rel~="prev"], '
    'a[aria-label="Next page" i], a[aria-label="Previous page" i], '
    ".pagination a[href], .pager a[href], .page-numbers a[href], "
    ".wp-pagenavi a[href], .pagination-links a[href], "
    ".pagination-container a[href], a.page-numbers[href], a.page-link[href], "
    'nav[aria-label*="pagination" i] a[href], '
    'nav[aria-label*="page navigation" i] a[href]'
)


@dataclass(frozen=True, slots=True)
class _ListingState:
    origin: str
    route: str
    filters: tuple[tuple[str, str], ...]
    mode: str | None
    position: int | None


def _state(url: str) -> _ListingState | None:
    parsed = urlsplit(validate_public_directory_url(url))
    path = parsed.path.rstrip("/") or "/"
    path_page = _PAGE_PATH.fullmatch(path)
    query = parse_qsl(parsed.query)
    positions = [
        (key, int(value))
        for key, value in query
        if key.lower() in PAGINATION_POSITION_KEYS
    ]
    if len(positions) > 1 or (path_page and positions):
        return None
    filters = tuple(
        sorted(
            (key, value)
            for key, value in query
            if key.lower() not in PAGINATION_POSITION_KEYS
        )
    )
    mode = None
    position = None
    if path_page:
        path = path_page.group(1).rstrip("/") or "/"
        mode = "path"
        position = int(path_page.group(2))
    elif positions:
        mode, position = positions[0]
    return _ListingState(parsed.netloc, path, filters, mode, position)


def pagination_links(soup: BeautifulSoup) -> list[Tag]:
    """Identify controls before generic parsing strips navigation elements."""
    return soup.select(_PAGINATION_SELECTOR, limit=MAX_PAGINATION_LINKS)


def _link_priority(link: Tag) -> tuple[int, int | None] | None:
    rel = link.get("rel", [])
    if "prev" in rel or "previous" in rel:
        return None
    for node in (link, link.parent):
        if node is not None and (
            str(node.get("aria-disabled", "")).lower() == "true"
            or "disabled" in node.get("class", [])
            or "current" in node.get("class", [])
            or str(node.get("aria-current", "")).lower() == "page"
        ):
            return None
    if "next" in rel:
        return 0, None
    labels = [
        str(link.get("aria-label", "")),
        str(link.get("title", "")),
        link.get_text(" ", strip=True),
    ]
    for raw in labels:
        label = " ".join(raw.split())
        if _NEXT.fullmatch(label.strip(" →»›>")) or label in {"»", "›", "→", ">"}:
            return 1, None
        match = _NUMBER.fullmatch(label)
        if match:
            return 2, int(match.group(1))
    return None


def next_listing_url(current: str, links: list[Tag]) -> str | None:
    """Choose only a forward link on the same route with unchanged filters.

    Numbered pages must advance exactly one. Offsets require an explicit next
    control and must increase. Ambiguous controls fail closed.
    """
    state = _state(current)
    if state is None:
        return None
    choices: dict[int, dict[_ListingState, str]] = {}
    for link in links:
        priority = _link_priority(link)
        href = link.get("href")
        if (
            priority is None
            or not isinstance(href, str)
            or not href
            or "\\" in href
            or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in href)
        ):
            continue
        try:
            url = urljoin(current, href)
            target = _state(url)
        except ValueError:
            continue
        if (
            target is None
            or target.origin != state.origin
            or target.route != state.route
            or target.filters != state.filters
            or target.mode is None
            or target.position is None
            or (state.mode is not None and target.mode != state.mode)
        ):
            continue
        rank, label_number = priority
        offset = target.mode.lower() in {"offset", "start"}
        previous = (
            state.position if state.position is not None else (0 if offset else 1)
        )
        if offset:
            if rank == 2 or target.position <= previous:
                continue
        elif target.position != previous + 1 or (
            label_number is not None and label_number != target.position
        ):
            continue
        choices.setdefault(rank, {}).setdefault(target, url)
    if not choices:
        return None
    best = choices[min(choices)]
    return next(iter(best.values())) if len(best) == 1 else None
