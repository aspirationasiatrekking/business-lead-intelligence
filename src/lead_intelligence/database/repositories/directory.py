from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.lead_intelligence.database.exceptions import (
    PersistenceConflictError,
    PersistenceValidationError,
)
from src.lead_intelligence.database.models import SearchJobRecord, SearchQueryRecord
from src.lead_intelligence.database.repositories.search import ACTIVE
from src.lead_intelligence.models.directory_request import DirectoryRequest


class DirectoryRepository:
    """Internal submission primitive; caller owns the transaction.

    Do not expose submission until directory-aware workers and readers ship.
    """

    def __init__(self, session: Session):
        self.session = session

    @staticmethod
    def _conditions(request: DirectoryRequest):
        if not isinstance(request, DirectoryRequest):
            raise PersistenceValidationError("Directory request required.")
        return (
            SearchQueryRecord.discovery_type == "website_directory",
            SearchQueryRecord.directory_url == request.directory_url,
        )

    def find_query(self, request: DirectoryRequest) -> SearchQueryRecord | None:
        return self.session.scalar(
            select(SearchQueryRecord).where(*self._conditions(request))
        )

    def submit(
        self, request: DirectoryRequest, *, refetch: bool = False
    ) -> SearchJobRecord:
        conditions = self._conditions(request)
        if type(refetch) is not bool:
            raise PersistenceValidationError("Refetch must be a boolean.")
        # The unique URL and parent lock serialize competing submissions.
        self.session.execute(
            insert(SearchQueryRecord)
            .values(
                discovery_type="website_directory",
                directory_url=request.directory_url,
            )
            .on_conflict_do_nothing(constraint="uq_search_queries_directory_url")
        )
        parent = self.session.execute(
            select(SearchQueryRecord).where(*conditions).with_for_update()
        ).scalar_one()
        jobs = select(SearchJobRecord.id).where(SearchJobRecord.query_id == parent.id)
        if self.session.scalar(jobs.where(SearchJobRecord.status.in_(ACTIVE)).limit(1)):
            raise PersistenceConflictError("Directory already has an active job.")
        if not refetch and self.session.scalar(jobs.limit(1)):
            raise PersistenceConflictError("Directory already exists; confirm refetch.")
        job = SearchJobRecord(
            query_id=parent.id, max_results=request.max_results, status="queued"
        )
        self.session.add(job)
        self.session.flush()
        return job
