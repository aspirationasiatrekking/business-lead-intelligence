"""Restricted live discovery for the reviewed CATO member directory."""

import time
import zlib

import httpx

from src.lead_intelligence.scrapers.website_scraper import (
    check_download_deadline,
    create_secure_client,
)
from src.lead_intelligence.services.wild_apricot_directory import (
    MAX_RESPONSE_BYTES,
    WildApricotPreview,
    parse_wild_apricot_response,
)

CATO_DIRECTORY = "https://www.cato.travel/our-members"
CATO_ENDPOINT = "https://www.cato.travel/Sys/MemberDirectory/LoadMembers"
CATO_FORM_ID = "4681823"
REQUEST_SECONDS = 30.0


def _read_listing(response: httpx.Response, deadline: float) -> str:
    """Bound wire bytes and decoded bytes before handing data to the parser."""
    check_download_deadline(deadline)
    if response.status_code != 200:
        raise ValueError(f"Directory request returned HTTP {response.status_code}")
    media_type = response.headers.get("content-type", "").split(";", 1)[0]
    if media_type.strip().lower() not in {
        "application/json",
        "text/json",
        "text/plain",
        "application/javascript",
        "text/javascript",
    }:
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
    """Fetch only the explicitly supported directory; no arbitrary POST targets."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100")
    if source_url not in {CATO_DIRECTORY, CATO_DIRECTORY + "/"}:
        raise ValueError("Unsupported directory URL; only CATO is supported")
    deadline = time.monotonic() + REQUEST_SECONDS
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
