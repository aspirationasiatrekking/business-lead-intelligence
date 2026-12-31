from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from src.lead_intelligence.database.exceptions import PersistenceValidationError
from src.lead_intelligence.database.validation import validate_search_signature
from src.lead_intelligence.models.directory_request import DirectoryRequest
from src.lead_intelligence.models.search_request import SearchRequest

JobStatus = Literal["queued", "running", "completed", "partial", "failed", "cancelled"]


class SearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    country_code: str = Field(max_length=16)
    city: str = Field(default="", max_length=100)
    query: str = Field(max_length=1000)
    max_results: int = Field(default=10, ge=1, le=100)

    def to_domain(self) -> SearchRequest:
        try:
            request = SearchRequest(
                country_code=self.country_code,
                city=self.city,
                query=self.query,
                max_results=self.max_results,
            )
            validate_search_signature(request)
        except (TypeError, ValueError) as exc:
            raise PersistenceValidationError("Invalid search request.") from exc
        return request


class JobInput(SearchInput):
    refetch: bool = False


class BatchSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    country_codes: list[str] = Field(min_length=1, max_length=50)
    query: str = Field(max_length=250)
    max_results: int = Field(default=100, ge=1, le=100)

    def to_domains(self) -> list[SearchRequest]:
        requests = []
        seen: set[str] = set()
        try:
            for country_code in self.country_codes:
                request = SearchRequest(
                    country_code=country_code,
                    city="",
                    query=self.query,
                    max_results=self.max_results,
                )
                validate_search_signature(request)
                if request.country_code in seen:
                    raise ValueError("Duplicate country code")
                seen.add(request.country_code)
                requests.append(request)
        except (TypeError, ValueError, PersistenceValidationError) as exc:
            raise PersistenceValidationError("Invalid batch search request.") from exc
        return requests


class BatchCitySearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    country_code: str = Field(max_length=16)
    cities: list[str] = Field(min_length=1, max_length=50)
    query: str = Field(max_length=250)
    max_results: int = Field(default=100, ge=1, le=100)

    def to_domains(self) -> list[SearchRequest]:
        requests = []
        seen: set[str] = set()
        try:
            for city in self.cities:
                if not city.strip():
                    raise ValueError("City name cannot be empty.")

                request = SearchRequest(
                    country_code=self.country_code,
                    city=city,
                    query=self.query,
                    max_results=self.max_results,
                )
                validate_search_signature(request)
                if request.city.casefold() in seen:
                    raise ValueError("Duplicate city")
                seen.add(request.city.casefold())
                requests.append(request)
        except (TypeError, ValueError, PersistenceValidationError) as exc:
            raise PersistenceValidationError(
                "Invalid batch city search request."
            ) from exc
        return requests


class DirectoryInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    directory_url: str = Field(max_length=2048)
    max_results: int = Field(default=100, ge=1, le=100)

    def to_domain(self) -> DirectoryRequest:
        try:
            return DirectoryRequest(self.directory_url, self.max_results)
        except (TypeError, ValueError) as exc:
            raise PersistenceValidationError("Invalid directory request.") from exc


class DirectoryJobInput(DirectoryInput):
    refetch: bool = False


class JobProgress(BaseModel):
    stage: Literal["searching", "processing", "saving"]
    processed: int = Field(ge=0, le=100)
    total: int | None = Field(ge=0, le=100)
    website_failures: int = Field(ge=0, le=100)
    processing_failures: int = Field(ge=0)
    email_count: int = Field(ge=0)
    phone_count: int = Field(ge=0)
    updated_at: datetime


class DirectoryJobDiagnostics(BaseModel):
    failure_code: str | None = None
    failure_message: str | None = None
    total_discovered: int | None = None
    total_processed: int | None = None
    businesses_with_email: int | None = None
    businesses_with_phone: int | None = None
    businesses_with_website: int | None = None
    businesses_with_address: int | None = None
    incomplete_contacts: int | None = None
    no_contacts: int | None = None
    no_website: int | None = None
    ambiguous_matches: int | None = None
    warning_count: int | None = None
    listing_pages_fetched: int | None = None
    profiles_attempted: int | None = None
    profiles_unmatched: int | None = None
    profiles_unavailable: int | None = None
    profiles_not_attempted: int | None = None
    retry_requests: int | None = None


class JobResponse(BaseModel):
    id: UUID
    query_id: UUID
    country_code: str | None
    city: str | None
    query: str | None
    discovery_type: Literal["business_search", "website_directory"] = "business_search"
    directory_url: str | None = None
    max_results: int
    status: JobStatus
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    duration_seconds: float | None
    reported_credits: int | None
    unknown_credit_responses: int | None
    result_count: int
    failure_count: int
    progress: JobProgress | None = None
    directory_diagnostics: DirectoryJobDiagnostics | None = None


class BatchJobItem(BaseModel):
    country_code: str
    country_name: str
    outcome: Literal["queued", "skipped"]
    message: str | None = None
    job: JobResponse | None = None


class BatchCityJobItem(BaseModel):
    city: str
    outcome: Literal["queued", "skipped"]
    message: str | None = None
    job: JobResponse | None = None


class BatchJobResponse(BaseModel):
    items: list[BatchJobItem]


class BatchCityJobResponse(BaseModel):
    items: list[BatchCityJobItem]


class SearchCheckResponse(BaseModel):
    exists: bool
    active_job: bool
    refetch_allowed: bool
    latest_job: JobResponse | None


class JobPage(BaseModel):
    items: list[JobResponse]
    limit: int
    offset: int
    has_more: bool


class ErrorResponse(BaseModel):
    code: str
    message: str
