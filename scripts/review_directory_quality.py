"""Read-only audit of CATO geography and email domains on a development DB."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from src.lead_intelligence.database.engine import create_database_engine
from src.lead_intelligence.database.models import BusinessContactRecord, BusinessRecord
from src.lead_intelligence.database.services.directory_export import eligible_ids
from src.lead_intelligence.database.settings import DatabaseSettings
from src.lead_intelligence.models.directory_request import CATO_DIRECTORY
from src.lead_intelligence.services.directory_quality import (
    off_host_email_domains,
    propose_geography,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--development", action="store_true", required=True)
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    if not 1 <= args.limit <= 1000:
        parser.error("--limit must be between 1 and 1000")
    engine = create_database_engine(DatabaseSettings.load(Path(".env")))
    try:
        with sessionmaker(bind=engine)() as session:
            # Enforce read-only at the database level as well as in the code.
            session.execute(text("SET TRANSACTION READ ONLY"))
            if session.scalar(text("SELECT current_user")) != "bli_app":
                raise RuntimeError("Use restricted application credentials")
            records = session.scalars(
                select(BusinessRecord)
                .where(BusinessRecord.id.in_(eligible_ids(CATO_DIRECTORY)))
                .order_by(BusinessRecord.id)
                .limit(args.limit + 1)
            ).all()
            selected = records[: args.limit]
            emails_by_business = defaultdict(list)
            for business_id, email in session.execute(
                select(
                    BusinessContactRecord.business_id,
                    BusinessContactRecord.normalized_value,
                ).where(
                    BusinessContactRecord.business_id.in_(
                        [record.id for record in selected]
                    ),
                    BusinessContactRecord.contact_type == "email",
                )
            ):
                emails_by_business[business_id].append(email)
            report = []
            for record in selected:
                suggestion = None
                if not record.geographic_conflicts:
                    suggestion = propose_geography(
                        record.address, record.country_code, record.city, record.state
                    )
                domains = off_host_email_domains(
                    record.website, emails_by_business[record.id]
                )
                if suggestion or domains:
                    report.append(
                        {
                            "business_id": str(record.id),
                            "name": record.name,
                            "current_city": record.city,
                            "current_state": record.state,
                            "current_country_code": record.country_code,
                            "suggested_city": suggestion.city if suggestion else None,
                            "suggested_state": suggestion.state if suggestion else None,
                            "suggested_country_code": (
                                suggestion.country_code if suggestion else None
                            ),
                            "review_email_domains": domains,
                        }
                    )
            print(
                json.dumps(
                    {
                        "read_only": True,
                        "records_reviewed": min(len(records), args.limit),
                        "truncated": len(records) > args.limit,
                        "suggestions": report,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
