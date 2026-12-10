from unittest.mock import patch

import pytest

from src.lead_intelligence.models.extraction_status import ExtractionStatus
from src.lead_intelligence.services import directory_pipeline as pipeline
from src.lead_intelligence.services.directory_discovery import DirectoryCandidate
from src.lead_intelligence.services.wild_apricot_directory import WildApricotPreview

SOURCE = "https://www.cato.travel/our-members"


@pytest.mark.parametrize("workers", [1, 5])
def test_extraction_preserves_order_sources_and_failures(workers):
    candidates = [
        DirectoryCandidate("First", "https://example.org", SOURCE),
        DirectoryCandidate("Second", "https://example.net", SOURCE),
    ]

    def discover(business):
        if business.name == "Second":
            business.emails.append("discard@example.net")
            raise RuntimeError("test failure")
        business.extraction_status = ExtractionStatus.SUCCESS
        business.emails.append("info@example.org")

    with (
        patch.object(pipeline, "discover_live_directory") as listing,
        patch.object(pipeline, "ContactDiscoveryService") as contacts,
        patch.object(pipeline, "LeadScoringService") as scoring,
    ):
        listing.return_value = WildApricotPreview(2, 2, candidates)
        contacts.return_value.discover.side_effect = discover
        result = pipeline.extract_directory(SOURCE, limit=2, contact_workers=workers)
        listing.assert_called_once_with(SOURCE, limit=2)
        assert scoring.return_value.evaluate_business.call_count == 2
    assert [b.name for b in result.businesses] == ["First", "Second"]
    assert all(b.source_urls == [SOURCE] for b in result.businesses)
    assert all(b.country_code is None and b.city is None for b in result.businesses)
    assert result.businesses[1].emails == []
    assert result.businesses[1].extraction_status == ExtractionStatus.FAILED
    assert result.processing_failures == [(1, "contact_discovery", "RuntimeError")]
    assert result.summary()["businesses_with_email"] == 1


@pytest.mark.parametrize("limit,workers", [(0, 1), (101, 1), (5, 0), (5, 6)])
def test_invalid_limits_do_not_discover(limit, workers):
    with patch.object(pipeline, "discover_live_directory") as listing:
        with pytest.raises(ValueError):
            pipeline.extract_directory(SOURCE, limit=limit, contact_workers=workers)
        listing.assert_not_called()


def test_progress_is_bounded_by_selected_members():
    candidates = [DirectoryCandidate("First", "https://example.org", SOURCE)]
    progress = []
    with (
        patch.object(pipeline, "discover_live_directory") as listing,
        patch.object(pipeline, "ContactDiscoveryService"),
        patch.object(pipeline, "LeadScoringService"),
    ):
        listing.return_value = WildApricotPreview(180, 180, candidates)
        pipeline.extract_directory(SOURCE, limit=1, on_progress=progress.append)
    assert [event.stage for event in progress] == [
        "searching",
        "processing",
        "processing",
        "completed",
    ]
    assert progress[-1].processed == progress[-1].total == 1
    assert all(event.reported_credits == 0 for event in progress)


def test_each_thread_denies_serper_and_progress_stays_on_caller():
    from threading import Barrier, get_ident

    from src.lead_intelligence.search.request_guard import before_serper_request

    candidates = [
        DirectoryCandidate("First", "https://example.org", SOURCE),
        DirectoryCandidate("Second", "https://example.net", SOURCE),
    ]
    barrier = Barrier(2, timeout=5)
    caller = get_ident()
    threads = []
    events = []

    def discover(business):
        threads.append(get_ident())
        barrier.wait()
        with pytest.raises(RuntimeError, match="cannot use Serper"):
            before_serper_request()
        business.extraction_status = ExtractionStatus.SUCCESS

    def progress(event):
        assert get_ident() == caller
        events.append(event)

    with (
        patch.object(pipeline, "discover_live_directory") as listing,
        patch.object(pipeline, "ContactDiscoveryService") as contacts,
        patch.object(pipeline, "LeadScoringService"),
    ):
        listing.return_value = WildApricotPreview(2, 2, candidates)
        contacts.return_value.discover.side_effect = discover
        result = pipeline.extract_directory(
            SOURCE, limit=2, contact_workers=2, on_progress=progress
        )
    assert len(set(threads)) == 2
    assert not result.processing_failures
    assert [b.name for b in result.businesses] == ["First", "Second"]
    assert [e.processed for e in events if e.stage == "processing"] == [0, 1, 2]
    assert all(e.reported_credits == 0 for e in events)
    before_serper_request()  # No guard leaked into the caller.


def test_progress_failure_does_not_schedule_remaining_candidates():
    candidates = [
        DirectoryCandidate(f"Member {i}", f"https://example{i}.org", SOURCE)
        for i in range(5)
    ]
    contacted = []

    def discover(business):
        contacted.append(business.name)

    def progress(event):
        if event.stage == "processing" and event.processed:
            raise RuntimeError("lost ownership")

    with (
        patch.object(pipeline, "discover_live_directory") as listing,
        patch.object(pipeline, "ContactDiscoveryService") as contacts,
        patch.object(pipeline, "LeadScoringService"),
        pytest.raises(RuntimeError, match="lost ownership"),
    ):
        listing.return_value = WildApricotPreview(5, 5, candidates)
        contacts.return_value.discover.side_effect = discover
        pipeline.extract_directory(
            SOURCE, limit=5, contact_workers=2, on_progress=progress
        )
    assert contacted
    assert set(contacted) <= {"Member 0", "Member 1"}


def test_listing_discovery_is_guarded():
    from src.lead_intelligence.search.request_guard import before_serper_request

    def discover(*args, **kwargs):
        before_serper_request()

    with (
        patch.object(pipeline, "discover_live_directory", side_effect=discover),
        pytest.raises(RuntimeError, match="cannot use Serper"),
    ):
        pipeline.extract_directory(SOURCE)


def test_listing_warning_survives_contact_enrichment():
    warning = "Directory pagination stopped: a later page could not be fetched."
    candidates = [
        DirectoryCandidate("First", None, SOURCE, emails=("info@example.org",))
    ]
    with (
        patch.object(pipeline, "discover_live_directory") as listing,
        patch.object(pipeline, "LeadScoringService"),
    ):
        listing.return_value = WildApricotPreview(
            1, 1, candidates, (warning,), {"profiles_attempted": 3}
        )
        result = pipeline.extract_directory(SOURCE, limit=10)
    assert result.warnings == (warning,)
    assert result.summary()["warnings"] == [warning]
    assert result.diagnostics == {"profiles_attempted": 3}
    assert result.summary()["directory_diagnostics"] == result.diagnostics
    assert len(result.businesses) == 1
