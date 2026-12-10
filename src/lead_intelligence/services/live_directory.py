"""Dispatch approved directories through bounded, secure adapters."""

import logging
import time
import zlib

import httpx
from bs4 import BeautifulSoup

from src.lead_intelligence.models.directory_request import (
    CATO_DIRECTORY,
    DirectoryRequest,
    html_directory_registry,
)
from src.lead_intelligence.scrapers.website_scraper import (
    DownloadDeadlineExceeded,
    check_download_deadline,
    create_secure_client,
)
from src.lead_intelligence.services.directory_discovery import (
    MAX_HTML_BYTES,
    discover_candidates,
)
from src.lead_intelligence.services.generic_directory import (
    DirectoryChallengeError,
    discover_generic,
)
from src.lead_intelligence.services.wild_apricot_directory import (
    MAX_RESPONSE_BYTES,
    WildApricotPreview,
    parse_wild_apricot_response,
)
from src.lead_intelligence.utils.secure_transport import UnsafeDestinationError

CATO_ENDPOINT = "https://www.cato.travel/Sys/MemberDirectory/LoadMembers"
CATO_FORM_ID = "4681823"
REQUEST_SECONDS = 30.0
GENERIC_REQUEST_SECONDS = 120.0
MAX_HTML_DECODED_BYTES = 8 * 1024 * 1024


class DirectoryResponseError(ValueError):
    """Expected remote directory response rejection with a safe message."""


class DirectoryAccessDenied(DirectoryResponseError):
    """A server explicitly denied or rate-limited access."""


def _read_listing(
    response: httpx.Response, deadline: float, *, html: bool = False
) -> str:
    """Bound wire bytes and decoded bytes before handing data to the parser."""
    check_download_deadline(deadline)
    if response.status_code in {401, 403, 407, 429, 451}:
        raise DirectoryAccessDenied(
            f"Directory request returned HTTP {response.status_code}"
        )
    if response.status_code != 200:
        raise DirectoryResponseError(
            f"Directory request returned HTTP {response.status_code}"
        )
    media_type = response.headers.get("content-type", "").split(";", 1)[0]
    allowed_types = {
        "application/json",
        "text/json",
        "text/plain",
        "application/javascript",
        "text/javascript",
    }
    if html:
        allowed_types = {"text/html", "application/xhtml+xml"}
    if media_type.strip().lower() not in allowed_types:
        raise DirectoryResponseError("Unsupported directory content type")
    encoding = response.headers.get("content-encoding", "identity").strip().lower()
    if encoding not in {"", "identity", "gzip"}:
        raise DirectoryResponseError("Unsupported directory content encoding")
    length = response.headers.get("content-length")
    if length is not None:
        if not length.isascii() or not length.isdecimal() or len(length) > 12:
            raise DirectoryResponseError("Invalid directory Content-Length")
        if int(length) > MAX_RESPONSE_BYTES:
            raise DirectoryResponseError("Directory response exceeds size limit")
    decoded_limit = MAX_HTML_DECODED_BYTES if html else MAX_RESPONSE_BYTES
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS) if encoding == "gzip" else None
    content = bytearray()
    wire_size = 0
    try:
        for chunk in response.iter_raw():
            check_download_deadline(deadline)
            wire_size += len(chunk)
            if wire_size > MAX_RESPONSE_BYTES:
                raise DirectoryResponseError("Directory response exceeds size limit")
            if decoder is not None:
                chunk = decoder.decompress(chunk, decoded_limit - len(content) + 1)
                if decoder.unconsumed_tail:
                    raise DirectoryResponseError(
                        "Decoded directory response exceeds size limit"
                    )
                if decoder.unused_data:
                    raise DirectoryResponseError(
                        "Unexpected trailing gzip directory data"
                    )
            content.extend(chunk)
            if len(content) > decoded_limit:
                raise DirectoryResponseError("Directory response exceeds size limit")
        if decoder is not None and not decoder.eof:
            raise DirectoryResponseError("Truncated gzip directory response")
    except zlib.error as exc:
        raise DirectoryResponseError("Invalid gzip directory response") from exc
    check_download_deadline(deadline)
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DirectoryResponseError("Invalid directory text encoding") from exc


def discover_live_directory(source_url: str, *, limit: int = 100) -> WildApricotPreview:
    """Fetch an approved URL, using CATO POST or a reviewed static HTML GET."""
    request = DirectoryRequest(source_url, limit)
    deadline = time.monotonic() + REQUEST_SECONDS
    try:
        return _discover_request(request, deadline)
    except DirectoryChallengeError as exc:
        raise DirectoryResponseError(str(exc)) from exc
    except DownloadDeadlineExceeded as exc:
        raise DirectoryResponseError("Directory download deadline exceeded") from exc
    except UnsafeDestinationError as exc:
        raise DirectoryResponseError("Unsafe directory destination blocked") from exc
    except httpx.RequestError as exc:
        raise DirectoryResponseError("Directory network request failed") from exc


def _discover_request(request: DirectoryRequest, deadline: float) -> WildApricotPreview:
    if request.directory_url != CATO_DIRECTORY:
        return _discover_html(request, deadline)
    with create_secure_client() as client:
        with client.stream(
            "POST",
            CATO_ENDPOINT,
            data={"formId": CATO_FORM_ID},
            headers={
                "Accept": "application/json, text/plain, */*",
                "Accept-Encoding": "gzip, identity",
                "User-Agent": "BusinessLeadIntelligence/0.1",
            },
            follow_redirects=False,
        ) as response:
            text = _read_listing(response, deadline)
    try:
        result = parse_wild_apricot_response(
            text, CATO_DIRECTORY, limit=request.max_results
        )
    except ValueError as exc:
        raise DirectoryResponseError("Invalid CATO directory listing") from exc
    check_download_deadline(deadline)
    if result.parsed_count != result.total_count:
        raise DirectoryResponseError(
            "Incomplete directory listing; pagination is unsupported"
        )
    return result


def _discover_html(request: DirectoryRequest, deadline: float) -> WildApricotPreview:
    selector = html_directory_registry().get(request.directory_url)
    if selector is None:
        return _discover_generic(
            request, deadline + GENERIC_REQUEST_SECONDS - REQUEST_SECONDS
        )
    with create_secure_client() as client:
        with client.stream(
            "GET",
            request.directory_url,
            headers={
                "Accept": "text/html, application/xhtml+xml",
                "Accept-Encoding": "gzip, identity",
            },
            follow_redirects=False,
        ) as response:
            html = _read_listing(response, deadline, html=True)
    if len(html.encode("utf-8")) > MAX_HTML_BYTES:
        raise DirectoryResponseError("Directory HTML exceeds size limit")
    # Do not silently follow arbitrary pagination, profile or script URLs.
    soup = BeautifulSoup(html, "html.parser")
    if soup.select_one('[rel~="next"]') is not None:
        raise DirectoryResponseError("Paginated HTML directories are not supported")
    candidates = discover_candidates(
        html, request.directory_url, selector=selector, limit=100
    )
    check_download_deadline(deadline)
    if not candidates:
        raise DirectoryResponseError(
            "Reviewed directory layout yielded no business links"
        )
    # Count is capped at 100 (the public job maximum), not a site-wide total.
    return WildApricotPreview(
        len(candidates), len(candidates), candidates[: request.max_results]
    )


def _discover_generic(request: DirectoryRequest, deadline: float) -> WildApricotPreview:
    warnings: list[str] = []
    with create_secure_client() as client:
        last_request = 0.0
        requests_blocked = False

        def fetch(url: str) -> str:
            nonlocal last_request
            delay = 0.5 - (time.monotonic() - last_request)
            if delay > 0:
                time.sleep(delay)
            check_download_deadline(deadline)
            last_request = time.monotonic()
            with client.stream(
                "GET",
                url,
                headers={
                    "Accept": "text/html, application/xhtml+xml",
                    "Accept-Encoding": "gzip, identity",
                },
                follow_redirects=False,
            ) as response:
                return _read_listing(response, deadline, html=True)

        def fetch_optional(url: str) -> str | None:
            nonlocal requests_blocked
            if requests_blocked:
                return None
            try:
                return fetch(url)
            except (
                DirectoryResponseError,
                DownloadDeadlineExceeded,
                UnsafeDestinationError,
                httpx.RequestError,
            ) as exc:
                if isinstance(
                    exc,
                    (
                        DirectoryAccessDenied,
                        DownloadDeadlineExceeded,
                        UnsafeDestinationError,
                    ),
                ):
                    requests_blocked = True
                    warnings.append(
                        "Directory requests stopped after an access or safety limit."
                    )
                logging.getLogger(__name__).warning(
                    "Optional directory request skipped (%s)", type(exc).__name__
                )
                return None

        candidates = discover_generic(
            request.directory_url,
            fetch,
            request.max_results,
            fetch_profile=fetch_optional,
            fetch_next=fetch_optional,
            pagination_warnings=warnings,
        )
    if not candidates:
        raise DirectoryResponseError(
            "No candidate businesses found in supported static HTML"
        )
    return WildApricotPreview(
        len(candidates), len(candidates), candidates, tuple(warnings)
    )
