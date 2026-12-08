"""Preview or explicitly approve one conservative development geography repair."""

import argparse
import json
import os
from pathlib import Path
from uuid import UUID

from dotenv import dotenv_values
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from src.lead_intelligence.database.engine import create_database_engine
from src.lead_intelligence.database.models import BusinessRecord
from src.lead_intelligence.database.services.directory_export import eligible_ids
from src.lead_intelligence.database.services.directory_geography_repair import (
    apply_proposal,
    proposal,
)
from src.lead_intelligence.database.services.guarded_worker import (
    require_no_running_jobs,
)
from src.lead_intelligence.database.services.persistent_deduplication import (
    WRITE_LOCK,
)
from src.lead_intelligence.database.services.worker import exclusive_worker
from src.lead_intelligence.database.settings import DatabaseSettings
from src.lead_intelligence.models.directory_request import (
    CATO_DIRECTORY,
    DirectoryRequest,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--development", action="store_true", required=True)
    parser.add_argument("--business-id", type=UUID, required=True)
    parser.add_argument("--directory-url", default=CATO_DIRECTORY)
    parser.add_argument("--apply-token")
    parser.add_argument("--confirm-workers-stopped", action="store_true")
    args = parser.parse_args()
    if args.apply_token and not args.confirm_workers_stopped:
        parser.error("Applying requires --confirm-workers-stopped")
    # A development flag is an operator declaration, not a database identity check.
    env_file = Path(".env")
    configured_env = dotenv_values(env_file, interpolate=False).get("BLI_ENV")
    if os.getenv("BLI_ENV", configured_env or "").strip().lower() == "production":
        parser.error("This repair command is development-only")
    directory_url = DirectoryRequest(args.directory_url).directory_url
    engine = create_database_engine(DatabaseSettings.load(env_file))
    factory = sessionmaker(bind=engine)
    try:

        def check(session, *, apply):
            if not apply:
                session.execute(text("SET TRANSACTION READ ONLY"))
            if session.scalar(text("SELECT current_user")) != "bli_app":
                raise RuntimeError("Use restricted application credentials")
            if apply:
                isolation = session.scalar(text("SHOW transaction_isolation"))
                if isolation != "read committed":
                    raise RuntimeError("Repair requires READ COMMITTED")
                session.execute(
                    text("SELECT pg_advisory_xact_lock(:key)"), {"key": WRITE_LOCK}
                )
            statement = select(BusinessRecord).where(
                BusinessRecord.id == args.business_id,
                BusinessRecord.id.in_(eligible_ids(directory_url)),
            )
            if apply:
                statement = statement.with_for_update()
            record = session.scalar(statement)
            if record is None:
                raise ValueError("No eligible business for this directory")
            report = proposal(record, directory_url)
            if apply:
                if report is None:
                    raise ValueError("No eligible repair; preview again")
                report = apply_proposal(record, report, args.apply_token)
                session.flush()
            return {"applied": apply, "proposal": report}

        if args.apply_token:
            with exclusive_worker(engine):
                require_no_running_jobs(factory)
                with factory.begin() as session:
                    result = check(session, apply=True)
        else:
            with factory() as session:
                result = check(session, apply=False)
        print(json.dumps(result, ensure_ascii=True, indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
