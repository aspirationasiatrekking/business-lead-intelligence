from copy import deepcopy
from datetime import UTC, datetime
from unittest.mock import MagicMock, Mock, patch
from uuid import uuid4

import pytest
import requests
from sqlalchemy.orm import Session

from src.lead_intelligence.database.exceptions import PersistenceValidationError
from src.lead_intelligence.database.models import SearchJobRecord
from src.lead_intelligence.database.repositories.search import SearchRepository
from src.lead_intelligence.database.services.persistent_deduplication import (
    PersistenceResult,
    PersistentDeduplicationService,
)
from src.lead_intelligence.models.business import Business
from src.lead_intelligence.scrapers.website_scraper import (
    WebsiteRejection,
    fetch_website_page,
    validate_redirect_destination,
)
from src.lead_intelligence.services.business_search import BusinessSearchService
from src.lead_intelligence.utils.performance import PerformanceProfile, activate


def page(index):
    return {
        "places": [
            {
                "title": f"Travel company {index}",
                "cid": str(1000 + index),
                "website": f"https://www.google.com/goto?url=company{index}",
                "address": f"{index} High Street, London, United Kingdom",
            }
        ],
        "credits": 1,
    }


def provider_for(responses):
    provider = Mock()
    events = []

    def search_places(**kwargs):
        number = kwargs["page"]
        events.append(("places", number))
        response = responses[number - 1]
        if isinstance(response, Exception):
            raise response
        return deepcopy(response)

    def resolve_links(response):
        item = response["places"][0]
        number = int(item["title"].split()[-1])
        events.append(("resolve", number))
        resolved = deepcopy(response)
        resolved["places"][0]["website"] = f"https://travel-company-{number}.co.uk"
        resolved["credits"] = 0
        return resolved

    provider.search_places.side_effect = search_places
    provider.resolve_links.side_effect = resolve_links
    return provider, events


def test_deferred_resolution_preserves_order_limit_and_credits():
    provider, events = provider_for([page(1), page(2), page(3)])
    result = BusinessSearchService(provider).search_with_report(
        "travel agencies", "gb", max_results=3
    )
    assert events == [
        ("places", 1),
        ("places", 2),
        ("places", 3),
        ("resolve", 1),
        ("resolve", 2),
        ("resolve", 3),
    ]
    assert result.stop_reason == "result_limit_reached"
    assert result.reported_credits == 3
    assert result.resolve_requests == 3
    assert result.total_discovered == result.total_mapped == 3
    assert [b.name for b in result.businesses] == [
        "Travel company 1",
        "Travel company 2",
        "Travel company 3",
    ]
    assert all(b.website_source == "resolve" for b in result.businesses)


def test_missing_cid_does_not_defer():
    first = page(1)
    del first["places"][0]["cid"]
    provider, events = provider_for([first, page(2)])
    result = BusinessSearchService(provider).search_with_report(
        "travel agencies", "gb", max_results=2
    )
    assert events == [("places", 1), ("resolve", 1), ("places", 2), ("resolve", 2)]
    assert result.total_mapped == 2


@pytest.mark.parametrize(
    ("last_page", "stop_reason"),
    [
        ({"places": [], "credits": 1}, "empty_page"),
        (requests.Timeout(), "provider_error"),
        (page(1), "repeated_page"),
    ],
)
def test_pending_results_survive_early_stop(last_page, stop_reason):
    provider, events = provider_for([page(1), last_page])
    result = BusinessSearchService(provider).search_with_report(
        "travel agencies", "gb", max_results=5
    )
    assert events == [("places", 1), ("places", 2), ("resolve", 1)]
    assert result.stop_reason == stop_reason
    assert result.total_mapped == 1
    assert len(result.businesses) == 1
    assert result.businesses[0].website_source == "resolve"


def test_batch_persistence_uses_one_lock_and_clock():
    session = MagicMock(spec=Session)
    now = datetime(2026, 11, 29, tzinfo=UTC)
    session.scalar.return_value = now
    service = PersistentDeduplicationService(session)
    observations = [Business(name="First"), Business(name="Second")]
    module = "src.lead_intelligence.database.services.persistent_deduplication"
    records = [Mock(), Mock()]
    outcomes = [PersistenceResult(uuid4(), True), PersistenceResult(uuid4(), False)]
    with (
        patch(f"{module}.business_to_complete_record", side_effect=records),
        patch(f"{module}.complete_record_to_business", side_effect=observations),
        patch.object(service, "_lock") as lock,
        patch.object(service, "_persist_locked", side_effect=outcomes) as persist,
    ):
        assert service.persist_many(observations, region="GB") == outcomes
    lock.assert_called_once_with()
    session.scalar.assert_called_once()
    assert persist.call_count == 2
    assert persist.call_args_list[0].args == (records[0], observations[0])
    assert persist.call_args_list[1].args == (records[1], observations[1])
    assert all(call.kwargs == {"observed_at": now} for call in persist.call_args_list)
    session.commit.assert_not_called()


def test_result_associations_flush_once_and_preserve_order():
    session = MagicMock(spec=Session)
    repository = SearchRepository(session)
    job_id = uuid4()
    ids = [uuid4(), uuid4()]
    observations = [(ids[0], Business(name="A")), (ids[1], Business(name="B"))]
    job = SearchJobRecord(id=job_id, status="running", max_results=2)
    with patch.object(repository, "_require_job", return_value=job) as require_job:
        result = repository.add_results(job_id, observations)
    require_job.assert_called_once_with(job_id, ("running",))
    session.add_all.assert_called_once_with(result)
    session.flush.assert_called_once_with()
    assert [record.position for record in result] == [1, 2]
    assert [record.business_id for record in result] == ids
    assert all(record.job_id == job_id for record in result)


def test_duplicate_associations_rejected_before_insert():
    session = MagicMock(spec=Session)
    repository = SearchRepository(session)
    job_id, business_id = uuid4(), uuid4()
    job = SearchJobRecord(id=job_id, status="running", max_results=2)
    with (
        patch.object(repository, "_require_job", return_value=job),
        pytest.raises(PersistenceValidationError, match="Duplicate"),
    ):
        repository.add_results(
            job_id,
            [(business_id, Business(name="A")), (business_id, Business(name="B"))],
        )
    session.add_all.assert_not_called()
    session.flush.assert_not_called()


def test_website_policy_rejection_is_sanitized():
    with pytest.raises(WebsiteRejection) as error:
        validate_redirect_destination("https://example.com", "http://example.com")
    assert error.value.reason == "HTTPS_DOWNGRADE_BLOCKED"
    profile = PerformanceProfile()
    with (
        patch(
            "src.lead_intelligence.scrapers.website_scraper._request_website_html",
            side_effect=WebsiteRejection("UNSAFE_WEBSITE_BLOCKED", "secret URL"),
        ),
        activate(profile),
    ):
        assert fetch_website_page("https://example.com") is None
    assert profile.snapshot()["website_fetch_failures"] == {"UNSAFE_WEBSITE_BLOCKED": 1}
    assert "secret URL" not in str(profile.snapshot())
