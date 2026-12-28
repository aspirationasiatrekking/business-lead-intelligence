"""Directory URL admission shared by API and worker."""

import json
import os
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

CATO_DIRECTORY = "https://www.cato.travel/our-members"
ECTAA_DIRECTORY = "https://www.ectaa.org/en/full-members"
CONFIG_NAME = "BLI_HTML_DIRECTORIES"
MAX_HTML_DIRECTORIES = 20
_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)
_PATH = re.compile(r"/[A-Za-z0-9_./~-]*", re.ASCII)
# Only simple descendant selectors ending in a named/classed anchor. The
# operator must review that anchor text is a company name and href its site.
_SELECTOR = re.compile(
    r"(?:[a-zA-Z][a-zA-Z0-9_-]*(?:[.#][a-zA-Z_][a-zA-Z0-9_-]*)? "
    r"|[.#][a-zA-Z_][a-zA-Z0-9_-]* ){0,3}"
    r"a[.#][a-zA-Z_][a-zA-Z0-9_-]*",
    re.ASCII,
)


class DirectoryRequestError(ValueError):
    """Permanent validation failure for one submitted directory job."""

    failure_code = "invalid_request"


class UnapprovedDirectoryURL(DirectoryRequestError):
    """The worker has no reviewed adapter or configuration for the URL."""

    failure_code = "source_not_approved"


def validate_html_directory_url(url: str) -> str:
    """Strict URL syntax only; the secure transport independently checks DNS."""
    if not isinstance(url, str) or not 9 <= len(url) <= 2048:
        raise ValueError("Invalid reviewed directory URL")
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    labels = host.split(".")
    if (
        parsed.scheme != "https"
        or parsed.netloc != host
        or len(host) > 253
        or len(labels) < 2
        or not all(_HOST_LABEL.fullmatch(label) for label in labels)
        or not labels[-1].isalpha()
        or host.endswith((".local", ".internal", ".localhost", ".test", ".onion"))
        or not _PATH.fullmatch(parsed.path)
        or parsed.path == "/"
        or "//" in parsed.path
        or any(part in (".", "..") for part in parsed.path.split("/"))
        or url != f"https://{host}{parsed.path}"
    ):
        raise ValueError("Invalid reviewed directory URL")
    return url


def html_directory_registry() -> dict[str, str]:
    """Return reviewed HTML URLs and selectors; malformed config fails closed."""
    raw = os.getenv(CONFIG_NAME, "{}")
    if len(raw) > 50000:
        raise ValueError("Directory registry is too large")
    try:
        registry = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Invalid directory registry") from exc
    if not isinstance(registry, dict) or len(registry) > MAX_HTML_DIRECTORIES:
        raise ValueError("Invalid directory registry")
    for url, selector in registry.items():
        validate_html_directory_url(url)
        if url.rstrip("/") in {CATO_DIRECTORY, ECTAA_DIRECTORY}:
            raise ValueError("Built-in directory adapters cannot be overridden")
        if (
            not isinstance(selector, str)
            or len(selector) > 200
            or not _SELECTOR.fullmatch(selector)
        ):
            raise ValueError("Invalid reviewed member-link selector")
    return registry


def generic_directory_enabled() -> bool:
    return os.getenv("BLI_GENERIC_DIRECTORIES", "0") == "1"


# Public listing filters only. Never admit credentials, redirect targets or
# arbitrary query expressions. Keep the existing HTTPS host/path policy.
PAGINATION_POSITION_KEYS = frozenset(
    {"page", "p", "paged", "pageno", "offset", "start"}
)
_PAGE_KEYS = PAGINATION_POSITION_KEYS | {"limit"}
_FILTER_KEYS = {
    "state",
    "statecode",
    "category",
    "categorycode",
    "subcategory",
    "country",
    "countrycode",
    "city",
    "citycode",
    "region",
    "regioncode",
    "district",
    "districtcode",
    "type",
    "industry",
}


def _valid_listing_query(query: str) -> bool:
    if not query:
        return True
    parts = query.split("&")
    if len(query) > 512 or len(parts) > 8:
        return False
    seen = set()
    for part in parts:
        key, sep, value = part.partition("=")
        key = key.lower()
        if not sep or key in seen:
            return False
        seen.add(key)
        if key in _PAGE_KEYS:
            if not re.fullmatch(r"[0-9]{1,6}", value):
                return False
        elif key in _FILTER_KEYS:
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value):
                return False
        else:
            return False
    return True


def validate_public_directory_url(url: str) -> str:
    """Conservative HTTPS admission; DNS is checked at connection time."""
    if not isinstance(url, str) or not 9 <= len(url) <= 2048:
        raise ValueError("Invalid directory URL")
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        raise ValueError("Invalid directory URL")
    parsed = urlsplit(url)
    path = parsed.path or "/"
    # Reuse strict host/path validation, allowing root pages and numeric pagination.
    validate_html_directory_url(
        f"https://{parsed.netloc}{path if path != '/' else '/members'}"
    )
    if (
        parsed.scheme != "https"
        or parsed.fragment
        or "#" in url
        or not _valid_listing_query(parsed.query)
        or "\\" in url
    ):
        raise ValueError("Invalid directory URL")
    return url


def approved_directory_urls() -> tuple[str, ...]:
    return (CATO_DIRECTORY, ECTAA_DIRECTORY, *sorted(html_directory_registry()))


@dataclass(frozen=True, slots=True)
class DirectoryRequest:
    directory_url: str
    max_results: int = 100

    def __post_init__(self) -> None:
        if not isinstance(self.directory_url, str):
            raise DirectoryRequestError("Directory URL must be a string")
        url = self.directory_url.strip()
        if url == CATO_DIRECTORY + "/":
            url = CATO_DIRECTORY
        if url not in approved_directory_urls():
            if not generic_directory_enabled():
                raise UnapprovedDirectoryURL(
                    "Unsupported directory URL; operator review required"
                )
            try:
                validate_public_directory_url(url)
            except ValueError as exc:
                raise DirectoryRequestError("Invalid directory URL") from exc
        if type(self.max_results) is not int or not 1 <= self.max_results <= 100:
            raise DirectoryRequestError("Max results must be between 1 and 100")
        object.__setattr__(self, "directory_url", url)
