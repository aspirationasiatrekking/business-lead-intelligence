import pytest

from src.lead_intelligence.models.directory_diagnostics import (
    FAILURE_MESSAGES,
    directory_failure_code,
    public_directory_diagnostics,
)


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ("Directory request returned HTTP 403", "access_denied"),
        ("Directory request returned HTTP 429", "rate_limited"),
        ("Directory request returned HTTP 404", "not_found"),
        ("Directory request returned HTTP 503", "source_unavailable"),
        ("Directory request returned HTTP 301", "redirect_blocked"),
        ("Directory request returned HTTP 406", "source_rejected"),
        ("Directory requires browser verification (CAPTCHA)", "human_verification"),
        ("Directory network request failed (ConnectTimeout)", "timeout"),
        ("Directory network request failed (ConnectError)", "network_error"),
        ("Directory download deadline exceeded", "timeout"),
        (
            "No candidate businesses found in supported static HTML",
            "unsupported_layout",
        ),
        (
            "No admissible candidate businesses returned. "
            "1 directory profile(s) lacked matching business evidence.",
            "identity_unverified",
        ),
        ("Invalid directory text encoding", "unsupported_encoding"),
        ("Unsupported directory content type", "unsupported_content"),
        ("Decoded directory response exceeds size limit", "response_limit"),
        ("Unsafe directory destination blocked", "unsafe_destination"),
        ("Paginated HTML directories are not supported", "pagination_unsupported"),
    ],
)
def test_expected_rejection_classification(message, code):
    assert directory_failure_code(message) == code
    assert code in FAILURE_MESSAGES


@pytest.mark.parametrize(
    "message",
    [
        "unknown exception",
        "password=private",
        "Directory request returned HTTP 403 token",
    ],
)
def test_unknown_error_never_reaches_public_output(message):
    assert directory_failure_code(message) is None
    assert (
        public_directory_diagnostics(
            {"directory_failure_code": message}, [message], "failed"
        )
        is None
    )


@pytest.mark.parametrize("code", ["access_denied", "source_not_approved"])
def test_failed_job_only_exposes_fixed_code_and_message(code):
    data = public_directory_diagnostics(
        {"directory_failure_code": code, "private": "token"},
        ["secret exception"],
        "failed",
    )
    assert data == {
        "failure_code": code,
        "failure_message": FAILURE_MESSAGES[code],
    }


def test_partial_job_separates_discovery_contact_and_warning_counts():
    metrics = {
        "total_discovered": 100,
        "total_processed": 100,
        "ambiguous_matches": 2,
        "businesses_with_email": 60,
        "extraction_counts": {"partial": 13, "failed": 7, "no_contacts": 4},
        "directory_diagnostics": {
            "listing_pages_fetched": 2,
            "profiles_unmatched": 3,
            "request_failures": {"private information": 8},
        },
    }
    data = public_directory_diagnostics(metrics, ["private warning"], "partial")
    assert data == {
        "total_discovered": 100,
        "total_processed": 100,
        "ambiguous_matches": 2,
        "businesses_with_email": 60,
        "incomplete_contacts": 20,
        "no_contacts": 4,
        "no_website": 0,
        "listing_pages_fetched": 2,
        "profiles_unmatched": 3,
        "warning_count": 1,
    }


def test_invalid_metadata_is_ignored():
    data = public_directory_diagnostics(
        {
            "total_processed": True,
            "total_discovered": -1,
            "businesses_with_phone": "secret",
            "directory_diagnostics": {"listing_pages_fetched": 99},
            "extraction_counts": {"failed": 100, "partial": 100},
        },
        None,
        "partial",
    )
    assert data == {"no_contacts": 0, "no_website": 0}


@pytest.mark.parametrize("status", ["queued", "running", "cancelled"])
def test_nonterminal_and_cancelled_jobs_have_no_diagnostics(status):
    assert public_directory_diagnostics({"total_discovered": 10}, [], status) is None
