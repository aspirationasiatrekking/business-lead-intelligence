"""Dispatch approved directories through bounded, secure adapters."""

import logging
import time
import zlib
from collections import Counter
from dataclasses import asdict
from email.message import Message

import httpx
from bs4 import BeautifulSoup

from src.lead_intelligence.models.directory_request import (
    CATO_DIRECTORY,
    ECTAA_DIRECTORY,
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
from src.lead_intelligence.services.ectaa_directory import parse_ectaa_members
from src.lead_intelligence.services.generic_directory import (
    DirectoryChallengeError,
    GenericDiscoveryStats,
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
GENERIC_RETRY_LIMIT = 3  # Additional GETs across the entire directory job.
GENERIC_RETRY_DELAY = 1.0
MAX_HTML_DECODED_BYTES = 8 * 1024 * 1024


class DirectoryResponseError(ValueError):
    """Expected remote directory response rejection with a safe message."""


class DirectoryAccessDenied(DirectoryResponseError):
    """A server denied access or instructed clients to back off."""


def _read_listing(
    response: httpx.Response, deadline: float, *, html: bool = False
) -> str:
    """Bound wire bytes and decoded bytes before handing data to the parser."""
    check_download_deadline(deadline)
    if response.headers.get("cf-mitigated", "").strip().lower() == "challenge":
        raise DirectoryAccessDenied("Directory requires browser verification (CAPTCHA)")
    if response.status_code in {401, 403, 407, 429, 451, 503} or (
        response.status_code >= 500 and "retry-after" in response.headers
    ):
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

    charset = "utf-8-sig"

    if html:
        message = Message()
        message["Content-Type"] = response.headers.get("content-type", "")
        declared = message.get_content_charset()

        supported_charsets = {
            "utf-8": "utf-8-sig",
            "utf8": "utf-8-sig",
            "utf-8-sig": "utf-8-sig",
            "iso-8859-1": "cp1252",
            "latin-1": "cp1252",
            "latin1": "cp1252",
            "windows-1252": "cp1252",
            "cp1252": "cp1252",
            "ascii": "ascii",
            "us-ascii": "ascii",
        }

        if content.startswith(b"\xef\xbb\xbf"):
            charset = "utf-8-sig"
        elif declared is not None:
            charset = supported_charsets.get(declared.lower())

            if charset is None:
                raise DirectoryResponseError("Unsupported directory character encoding")

    try:
        decoded = content.decode(charset)
    except UnicodeDecodeError as exc:
        raise DirectoryResponseError("Invalid directory text encoding") from exc

    check_download_deadline(deadline)
    return decoded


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
        raise DirectoryResponseError(
            f"Directory network request failed ({type(exc).__name__})"
        ) from exc


def _discover_request(request: DirectoryRequest, deadline: float) -> WildApricotPreview:
    if request.directory_url == ECTAA_DIRECTORY:
        return _discover_ectaa(request, deadline)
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


def _discover_ectaa(request: DirectoryRequest, deadline: float) -> WildApricotPreview:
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
    try:
        candidates = parse_ectaa_members(html, request.directory_url)
    except ValueError as exc:
        raise DirectoryResponseError("Invalid ECTAA member listing") from exc
    check_download_deadline(deadline)
    if not candidates:
        raise DirectoryResponseError("ECTAA member layout yielded no associations")
    return WildApricotPreview(
        len(candidates),
        len(candidates),
        candidates[: request.max_results],
    )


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
    stats = GenericDiscoveryStats()
    failures: Counter[str] = Counter()
    unresolved: Counter[str] = Counter()
    request_count = 0
    retries = 0
    stop_reason = None
    with create_secure_client() as client:
        last_request = None

        def fetch_once(url: str) -> str:
            nonlocal last_request, request_count
            delay = (
                0.5 - (time.monotonic() - last_request)
                if last_request is not None
                else 0.0
            )
            if delay > 0:
                check_download_deadline(deadline - delay)
                time.sleep(delay)
            check_download_deadline(deadline)
            last_request = time.monotonic()
            remaining = deadline - last_request
            if remaining <= 0:
                raise DownloadDeadlineExceeded("Directory download deadline exceeded")
            # HTTPX timeouts bound individual I/O operations, not total wall time.
            # Keep the original limits and shrink them near the shared deadline.
            timeout = httpx.Timeout(
                connect=min(5.0, remaining),
                read=min(15.0, remaining),
                write=min(5.0, remaining),
                pool=min(5.0, remaining),
            )
            request_count += 1
            with client.stream(
                "GET",
                url,
                headers={
                    "Accept": "text/html, application/xhtml+xml",
                    "Accept-Encoding": "gzip, identity",
                },
                follow_redirects=False,
                timeout=timeout,
            ) as response:
                return _read_listing(response, deadline, html=True)

        def fetch(url: str) -> str:
            nonlocal retries
            # One retry for a transient timeout per URL, at most three extra
            # GETs per job. Never retry an access denial, unsafe DNS, redirect,
            # malformed body, TLS error or exhausted deadline.
            try:
                return fetch_once(url)
            except (httpx.ConnectTimeout, httpx.ReadTimeout) as exc:
                failures[type(exc).__name__] += 1
                if (
                    retries >= GENERIC_RETRY_LIMIT
                    or deadline - time.monotonic() <= GENERIC_RETRY_DELAY + 1.0
                ):
                    raise
                time.sleep(GENERIC_RETRY_DELAY)
                check_download_deadline(deadline)
                retries += 1
                try:
                    return fetch_once(url)
                except (httpx.ConnectTimeout, httpx.ReadTimeout) as retry_error:
                    failures[type(retry_error).__name__] += 1
                    raise

        def fetch_optional(url: str) -> str | None:
            nonlocal stop_reason
            if stop_reason is not None:
                return None
            try:
                return fetch(url)
            except (
                DirectoryResponseError,
                DownloadDeadlineExceeded,
                UnsafeDestinationError,
                httpx.RequestError,
            ) as exc:
                # Only internally generated response messages are safe to log.
                # Do not expose arbitrary exception strings or URL query values.
                reason = (
                    str(exc)
                    if isinstance(exc, DirectoryResponseError)
                    else type(exc).__name__
                )
                if not isinstance(exc, (httpx.ConnectTimeout, httpx.ReadTimeout)):
                    failures[reason] += 1
                unresolved[reason] += 1
                if isinstance(
                    exc,
                    (
                        DirectoryAccessDenied,
                        DownloadDeadlineExceeded,
                        UnsafeDestinationError,
                    ),
                ):
                    stop_reason = reason
                    warnings.append(f"Directory requests stopped: {reason}.")
                logging.getLogger(__name__).warning(
                    "Optional directory request skipped (%s)", reason
                )
                return None

        candidates = discover_generic(
            request.directory_url,
            fetch,
            request.max_results,
            fetch_profile=fetch_optional,
            fetch_next=fetch_optional,
            pagination_warnings=warnings,
            requests_stopped=lambda: stop_reason is not None,
            stats=stats,
        )
    if unresolved:
        common = unresolved.most_common(5)
        details = "; ".join(f"{reason}: {count}" for reason, count in common)
        other = sum(unresolved.values()) - sum(count for _, count in common)
        if other:
            details += f"; other failures: {other}"
        warnings.append(f"Unresolved directory requests ({details}).")
    if not candidates:
        if warnings:
            raise DirectoryResponseError(
                "No admissible candidate businesses returned. " + " ".join(warnings)
            )
        raise DirectoryResponseError(
            "No candidate businesses found in supported static HTML"
        )
    return WildApricotPreview(
        len(candidates),
        len(candidates),
        candidates,
        tuple(warnings),
        {
            **asdict(stats),
            "http_requests_attempted": request_count,
            "retry_requests": retries,
            "request_failures": dict(sorted(failures.items())),
        },
    )
