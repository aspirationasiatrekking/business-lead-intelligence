"""Review and apply a conservative single-record city/state correction."""

import hashlib
import json

from src.lead_intelligence.database.validation import validate_business_city
from src.lead_intelligence.services.directory_quality import propose_geography


def proposal(record, directory_url):
    """Only repair city/state; do not change country, identity or contact evidence."""
    if not record.country_code or record.geographic_conflicts:
        return None
    suggested = propose_geography(
        record.address, record.country_code, record.city, record.state
    )
    if suggested is None or suggested.country_code != record.country_code:
        return None
    validate_business_city(suggested.city)
    before = {"city": record.city, "state": record.state}
    after = {"city": suggested.city, "state": suggested.state}
    if before == after:
        return None
    report = {
        "business_id": str(record.id),
        "directory_url": directory_url,
        "name": record.name,
        "address": record.address,
        "country_code": record.country_code,
        "updated_at": record.updated_at.isoformat(),
        "before": before,
        "after": after,
        "previous_geographic_sources": record.geographic_sources,
        "basis": "stored postal address; operator review required",
    }
    report["approval_token"] = hashlib.sha256(
        json.dumps(report, sort_keys=True, ensure_ascii=True).encode("utf-8")
    ).hexdigest()
    return report


def apply_proposal(record, report, token):
    """Recompute under locks so an old or altered preview cannot be applied."""
    current = proposal(record, report["directory_url"])
    if current is None or current["approval_token"] != token:
        raise ValueError("Repair preview is stale or does not match the record")
    sources = dict(record.geographic_sources)
    for field, value in current["after"].items():
        if getattr(record, field) != value:
            setattr(record, field, value)
            # Historical source claims for the old value must not be attributed
            # to the corrected value. They remain in the operator preview.
            sources.pop(field, None)
    record.geographic_sources = sources
    return current
