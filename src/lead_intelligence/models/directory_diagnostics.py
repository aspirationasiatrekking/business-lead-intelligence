"""Closed, employee-safe directory diagnostic vocabulary.

Raw exception text and arbitrary job metadata must not cross the API boundary.
"""

import re

FAILURE_MESSAGES = {
    "invalid_request": (
        "The directory request is invalid. Check the URL and result limit."
    ),
    "source_not_approved": (
        "This directory URL is not approved by the worker. Ask an administrator "
        "to review and configure the source."
    ),
    "access_denied": (
        "The source website denied access. Try another permitted directory."
    ),
    "rate_limited": "The source website rate-limited requests. Try again later.",
    "human_verification": (
        "The source website requires human verification. "
        "Use another permitted directory."
    ),
    "redirect_blocked": (
        "The directory returned a redirect. "
        "Check the final public HTTPS URL before submitting it."
    ),
    "source_rejected": (
        "The source website rejected the request. "
        "Check the directory URL or use another permitted source."
    ),
    "not_found": "The directory page was not found. Check the URL.",
    "source_unavailable": "The source website is unavailable. Try again later.",
    "timeout": "The source website took too long to respond. Try again later.",
    "network_error": (
        "The source website could not be reached. Check the URL or try again later."
    ),
    "unsupported_layout": (
        "No supported business listings could be identified. "
        "The page may use an unsupported layout or require JavaScript."
    ),
    "identity_unverified": (
        "No business listings could be verified against the directory's identity "
        "evidence."
    ),
    "unsupported_encoding": (
        "The directory uses an unsupported or invalid text encoding."
    ),
    "unsupported_content": "The directory returned an unsupported response format.",
    "response_limit": (
        "The directory response exceeded a safety limit. Try a smaller directory page."
    ),
    "unsafe_destination": (
        "The directory destination was rejected by website safety checks. "
        "Use a permitted public HTTPS directory."
    ),
    "pagination_unsupported": (
        "The directory uses a pagination format that is not supported."
    ),
}


def directory_failure_code(message: str) -> str | None:
    """Classify known rejection messages; never return raw exception text."""
    http = re.fullmatch(r"Directory request returned HTTP ([0-9]{3})", message)
    if http:
        status = int(http.group(1))
        if status in {401, 403, 407, 451}:
            return "access_denied"
        if status == 429:
            return "rate_limited"
        if status in {404, 410}:
            return "not_found"
        if 500 <= status <= 599:
            return "source_unavailable"
        if 300 <= status <= 399:
            return "redirect_blocked"
        return "source_rejected"
    if message == "Directory requires browser verification (CAPTCHA)":
        return "human_verification"
    if message == "Directory download deadline exceeded" or re.fullmatch(
        r"Directory network request failed "
        r"\((?:ConnectTimeout|ReadTimeout|WriteTimeout|PoolTimeout)\)",
        message,
    ):
        return "timeout"
    if re.fullmatch(r"Directory network request failed \([A-Za-z]{1,80}\)", message):
        return "network_error"
    if message == "No candidate businesses found in supported static HTML" or (
        message == "Reviewed directory layout yielded no business links"
    ):
        return "unsupported_layout"
    if message.startswith("No admissible candidate businesses returned."):
        # Optional-operation warnings may be appended to this fixed prefix.
        # Only attribute to identity when the specific evidence warning exists.
        if re.search(
            r"\b[0-9]+ directory profile\(s\) lacked matching business evidence\.",
            message,
        ):
            return "identity_unverified"
        return "unsupported_layout"
    if message in {
        "Unsupported directory character encoding",
        "Invalid directory text encoding",
        "Unsupported directory content encoding",
    }:
        return "unsupported_encoding"
    if message in {
        "Directory response exceeds size limit",
        "Directory HTML exceeds size limit",
        "Decoded directory response exceeds size limit",
    }:
        return "response_limit"
    if message == "Unsafe directory destination blocked":
        return "unsafe_destination"
    if message in {
        "Incomplete directory listing; pagination is unsupported",
        "Paginated HTML directories are not supported",
    }:
        return "pagination_unsupported"
    if message in {
        "Unsupported directory content type",
        "Invalid directory Content-Length",
        "Truncated gzip directory response",
        "Unexpected trailing gzip directory data",
        "Invalid gzip directory response",
        "Invalid CATO directory listing",
    }:
        return "unsupported_content"
    return None


def public_directory_diagnostics(metrics, warnings, status: str) -> dict | None:
    """Project only bounded counts and known codes from stored JSON metadata."""
    if status not in {"completed", "partial", "failed"} or not isinstance(
        metrics, dict
    ):
        return None

    def count(value, maximum=100):
        return value if type(value) is int and 0 <= value <= maximum else None

    result = {}
    code = metrics.get("directory_failure_code")
    if status == "failed" and isinstance(code, str) and code in FAILURE_MESSAGES:
        result["failure_code"] = code
        result["failure_message"] = FAILURE_MESSAGES[code]
    if status in {"completed", "partial"}:
        for key, maximum in (
            ("total_discovered", 100000),
            ("total_processed", 100),
            ("ambiguous_matches", 100),
            ("businesses_with_email", 100),
            ("businesses_with_phone", 100),
            ("businesses_with_website", 100),
            ("businesses_with_address", 100),
        ):
            value = count(metrics.get(key), maximum)
            if value is not None:
                result[key] = value
        extraction = metrics.get("extraction_counts")
        if isinstance(extraction, dict):
            failed = count(extraction.get("failed", 0))
            partial = count(extraction.get("partial", 0))
            if failed is not None and partial is not None and failed + partial <= 100:
                result["incomplete_contacts"] = failed + partial
            for key in ("no_contacts", "no_website"):
                value = count(extraction.get(key, 0))
                if value is not None:
                    result[key] = value
        diagnostics = metrics.get("directory_diagnostics")
        if isinstance(diagnostics, dict):
            for key, maximum in (
                ("listing_pages_fetched", 20),
                ("profiles_attempted", 100),
                ("profiles_unmatched", 100),
                ("profiles_unavailable", 100),
                ("profiles_not_attempted", 2000),
                ("retry_requests", 3),
            ):
                value = count(diagnostics.get(key), maximum)
                if value is not None:
                    result[key] = value
        if isinstance(warnings, list):
            result["warning_count"] = min(len(warnings), 1000)
    return result or None
