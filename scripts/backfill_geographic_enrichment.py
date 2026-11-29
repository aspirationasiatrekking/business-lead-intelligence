"""Preview or apply missing geography for one job via restricted runtime role."""

import argparse
import json
from pathlib import Path
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from src.lead_intelligence.database.engine import create_database_engine
from src.lead_intelligence.database.mappers.business import (
    complete_record_to_business,
    record_to_business,
)
from src.lead_intelligence.database.models import (
    BusinessContactRecord,
    BusinessRecord,
    SearchResultRecord,
)
from src.lead_intelligence.database.services.persistent_deduplication import WRITE_LOCK
from src.lead_intelligence.database.settings import DatabaseSettings
from src.lead_intelligence.services.geographic_enrichment import (
    GeographicEnrichmentService,
)

FIELDS = ("city", "district", "state", "country", "country_code")


def proposed_changes(
    record: BusinessRecord, service: GeographicEnrichmentService
) -> tuple[dict[str, str], dict[str, list[str]]] | None:
    candidate = record_to_business(record)
    if candidate.geographic_conflicts:
        return None
    service.enrich(candidate)
    if candidate.geographic_conflicts:
        return None
    changes = {
        field: getattr(candidate, field)
        for field in FIELDS
        if getattr(record, field) is None and getattr(candidate, field) is not None
    }
    return (changes, candidate.geographic_sources) if changes else None


def backfill(session: Session, job_id: UUID, *, apply: bool = False) -> int:
    if session.scalar(text("SELECT current_user")) != "bli_app":
        raise RuntimeError("Backfill requires runtime role")
    if apply:
        if session.scalar(text("SHOW transaction_isolation")) != "read committed":
            raise RuntimeError("Backfill requires READ COMMITTED")
        session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": WRITE_LOCK})
    statement = (
        select(BusinessRecord)
        .where(
            BusinessRecord.id.in_(
                select(SearchResultRecord.business_id).where(
                    SearchResultRecord.job_id == job_id
                )
            )
        )
        .options(
            selectinload(BusinessRecord.contacts).selectinload(
                BusinessContactRecord.sources
            ),
            selectinload(BusinessRecord.sources),
        )
        .order_by(BusinessRecord.id)
    )
    if apply:
        statement = statement.with_for_update()
    records = session.scalars(statement).all()
    service = GeographicEnrichmentService()
    changed = 0
    for record in records:
        proposal = proposed_changes(record, service)
        if proposal is None:
            continue
        changes, sources = proposal
        print(json.dumps({"id": str(record.id), "changes": changes}, ensure_ascii=True))
        changed += 1
        if apply:
            for field, value in changes.items():
                setattr(record, field, value)
            record.geographic_sources = sources
            business = complete_record_to_business(record)
            record.lead_score = business.lead_score
            record.score_version = business.score_version
    if apply:
        session.flush()
    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job-id", type=UUID, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    env_file = Path(__file__).resolve().parents[1] / ".env"
    engine = create_database_engine(DatabaseSettings.load(env_file))
    try:
        with Session(engine) as session, session.begin():
            changed = backfill(session, args.job_id, apply=args.apply)
        mode = "Updated" if args.apply else "Previewed changes for"
        print(f"{mode} {changed} businesses.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
