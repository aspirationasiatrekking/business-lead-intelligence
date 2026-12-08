from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from src.lead_intelligence.database.services.directory_geography_repair import (
    apply_proposal,
    proposal,
)
from src.lead_intelligence.models.directory_request import CATO_DIRECTORY


@pytest.fixture
def record():
    return SimpleNamespace(
        id=uuid4(),
        name="AAT Kings style example",
        address="Level 21/321 Kent St, Sydney NSW 2000",
        city="321 Kent St",
        state="Sydney",
        country_code="AU",
        country="Australia",
        website="https://example.com",
        geographic_conflicts=[],
        geographic_sources={"city": ["https://example.com"], "country_code": ["a"]},
        updated_at=datetime.now(UTC),
        lead_score=100,
    )


def test_preview_does_not_mutate_record_and_apply_is_single_record(record):
    report = proposal(record, CATO_DIRECTORY)
    assert record.city == "321 Kent St"
    assert report["after"] == {"city": "Sydney", "state": "New South Wales"}
    assert apply_proposal(record, report, report["approval_token"]) == report
    assert (record.city, record.state) == ("Sydney", "New South Wales")
    assert record.geographic_sources == {"country_code": ["a"]}
    assert report["previous_geographic_sources"]["city"] == ["https://example.com"]
    assert record.lead_score == 100
    assert record.country_code == "AU" and record.country == "Australia"
    assert record.website == "https://example.com"
    assert proposal(record, CATO_DIRECTORY) is None


@pytest.mark.parametrize("changed", ["updated_at", "address", "city", "state", "name"])
def test_stale_preview_cannot_apply(record, changed):
    report = proposal(record, CATO_DIRECTORY)
    setattr(
        record,
        changed,
        record.updated_at + timedelta(seconds=1)
        if changed == "updated_at"
        else "Changed",
    )
    before = vars(record).copy()
    with pytest.raises(ValueError, match="stale"):
        apply_proposal(record, report, report["approval_token"])
    assert vars(record) == before


@pytest.mark.parametrize(
    "fields",
    [
        {"country_code": None},
        {"country_code": "NZ"},
        {"city": "Melbourne"},
        {"state": "VIC"},
        {"geographic_conflicts": ["conflict"]},
        {"address": None},
    ],
)
def test_conflicting_or_insufficient_evidence_is_not_repaired(record, fields):
    for key, value in fields.items():
        setattr(record, key, value)
    assert proposal(record, CATO_DIRECTORY) is None


def test_wrong_token_is_rejected(record):
    report = proposal(record, CATO_DIRECTORY)
    with pytest.raises(ValueError, match="stale"):
        apply_proposal(record, report, "bad token")
    assert record.city == "321 Kent St"
