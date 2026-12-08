"""Dispatch approved directories through bounded, secure adapters."""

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
    check_download_deadline,
    create_secure_client,
)
from src.lead_intelligence.services.directory_discovery import discover_candidates
from src.lead_intelligence.services.wild_apricot_directory import (
    MAX_RESPONSE_BYTES,
    WildApricotPreview,
    parse_wild_apricot_response,
)

CATO_ENDPOINT = "https://www.cato.travel/Sys/MemberDirectory/LoadMembers"
CATO_FORM_ID = "4681823"
REQUEST_SECONDS = 30.0


def _read_listing(
    response: httpx.Response, deadline: float, *, html: bool = False
) -> str:
    """Bound wire bytes and decoded bytes before handing data to the parser."""
    check_download_deadline(deadline)
    if response.status_code != 200:
        raise ValueError(f"Directory request returned HTTP {response.status_code}")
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
        raise ValueError("Unsupported directory content type")
    encoding = response.headers.get("content-encoding", "identity").strip().lower()
    if encoding not in {"", "identity", "gzip"}:
        raise ValueError("Unsupported directory content encoding")
    length = response.headers.get("content-length")
    if length is not None:
        if not length.isascii() or not length.isdecimal() or len(length) > 12:
            raise ValueError("Invalid directory Content-Length")
        if int(length) > MAX_RESPONSE_BYTES:
            raise ValueError("Directory response exceeds size limit")
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS) if encoding == "gzip" else None
    content = bytearray()
    wire_size = 0
    try:
        for chunk in response.iter_raw():
            check_download_deadline(deadline)
            wire_size += len(chunk)
            if wire_size > MAX_RESPONSE_BYTES:
                raise ValueError("Directory response exceeds size limit")
            if decoder is not None:
                chunk = decoder.decompress(chunk, MAX_RESPONSE_BYTES - len(content) + 1)
                if decoder.unconsumed_tail or decoder.unused_data:
                    raise ValueError("Invalid or oversized gzip directory response")
            content.extend(chunk)
            if len(content) > MAX_RESPONSE_BYTES:
                raise ValueError("Directory response exceeds size limit")
        if decoder is not None and not decoder.eof:
            raise ValueError("Truncated gzip directory response")
    except zlib.error as exc:
        raise ValueError("Invalid gzip directory response") from exc
    check_download_deadline(deadline)
    return content.decode("utf-8-sig")


def discover_live_directory(source_url: str, *, limit: int = 100) -> WildApricotPreview:
    """Fetch an approved URL, using CATO POST or a reviewed static HTML GET."""
    request = DirectoryRequest(source_url, limit)
    deadline = time.monotonic() + REQUEST_SECONDS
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
    result = parse_wild_apricot_response(text, CATO_DIRECTORY, limit=limit)
    check_download_deadline(deadline)
    if result.parsed_count != result.total_count:
        raise ValueError("Incomplete directory listing; pagination is unsupported")
    return result


def _discover_html(request: DirectoryRequest, deadline: float) -> WildApricotPreview:
    selector = html_directory_registry()[request.directory_url]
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
    # Do not silently follow arbitrary pagination, profile or script URLs.
    soup = BeautifulSoup(html, "html.parser")
    if soup.select_one('[rel~="next"]') is not None:
        raise ValueError("Paginated HTML directories are not supported")
    candidates = discover_candidates(
        html, request.directory_url, selector=selector, limit=100
    )
    check_download_deadline(deadline)
    if not candidates:
        raise ValueError("Reviewed directory layout yielded no business links")
    # Count is capped at 100 (the public job maximum), not a site-wide total.
    return WildApricotPreview(
        len(candidates), len(candidates), candidates[: request.max_results]
    )
