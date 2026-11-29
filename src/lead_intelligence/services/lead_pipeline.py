from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
from threading import Lock
from time import monotonic
from urllib.parse import urlparse

from src.lead_intelligence.models.business import Business
from src.lead_intelligence.models.extraction_status import ExtractionStatus
from src.lead_intelligence.models.pipeline_progress import PipelineProgress
from src.lead_intelligence.models.pipeline_result import PipelineResult
from src.lead_intelligence.models.processing_result import ProcessingFailure
from src.lead_intelligence.models.search_request import SearchRequest
from src.lead_intelligence.services.business_search import BusinessSearchService
from src.lead_intelligence.services.contact_discovery import ContactDiscoveryService
from src.lead_intelligence.services.lead_scoring import LeadScoringService
from src.lead_intelligence.utils.performance import PerformanceProfile, activate


class LeadPipelineService:
    """Synchronous orchestration; owns each search service created by its factory."""

    def __init__(
        self,
        search_factory: Callable[[], BusinessSearchService] = BusinessSearchService,
        contact_service: ContactDiscoveryService | None = None,
        scoring_service: LeadScoringService | None = None,
        *,
        contact_workers: int = 1,
    ) -> None:
        if type(contact_workers) is not int or not 1 <= contact_workers <= 5:
            raise ValueError("Contact workers must be between 1 and 5")
        self.contact_workers = contact_workers
        self.search_factory = search_factory
        self.contact_service = (
            contact_service
            if contact_service is not None
            else ContactDiscoveryService()
        )
        self.scoring_service = (
            scoring_service if scoring_service is not None else LeadScoringService()
        )

    def run(
        self,
        request: SearchRequest,
        on_progress: Callable[[PipelineProgress], None] | None = None,
    ) -> PipelineResult:
        if not isinstance(request, SearchRequest):
            raise TypeError("Expected a SearchRequest instance")
        started = monotonic()
        warnings: list[str] = []
        profile = PerformanceProfile()

        def emit(event: PipelineProgress) -> None:
            nonlocal on_progress
            if on_progress is not None:
                try:
                    with profile.measure("progress_callback"):
                        on_progress(event)
                except Exception as exc:
                    # A broken observer must not discard discovered leads.
                    warnings.append(f"Progress callback failed ({type(exc).__name__})")
                    on_progress = None

        emit(PipelineProgress("searching"))
        with activate(profile), profile.measure("discovery_wall"):
            with self.search_factory() as search:
                search_result = search.search_request(request)
        result = PipelineResult(request, search_result, warnings=warnings)
        total = search_result.total_returned
        ordered: dict[int, tuple[Business, list[ProcessingFailure]]] = {}
        locks: dict[str, Lock] = {}
        for original in search_result.businesses:
            if original.website:
                try:
                    host = urlparse(original.website).hostname or ""
                except ValueError:
                    host = ""
                locks.setdefault(host.lower().rstrip(".").removeprefix("www."), Lock())

        def process(index: int, original: Business):
            with activate(profile):
                return process_business(index, original)

        def process_business(index: int, original: Business):
            business = deepcopy(original)
            region = business.country_code or request.phone_region
            failures = []
            try:
                # Same-site redirects are already constrained to this hostname.
                # Keep www/non-www variants serial within the current job.
                host = urlparse(business.website or "").hostname or ""
                key = host.lower().rstrip(".").removeprefix("www.")
                if key in locks:
                    with locks[key]:
                        with profile.measure("contact_work"):
                            self.contact_service.discover(business, region=region)
                else:
                    with profile.measure("contact_work"):
                        self.contact_service.discover(business, region=region)
            except Exception as exc:
                business = deepcopy(original)
                business.extraction_status = ExtractionStatus.FAILED
                business.contact_page_urls = []
                business.invalidate_score()
                failures.append(
                    ProcessingFailure(
                        index, "contact_discovery", type(exc).__name__, original.name
                    )
                )
            try:
                with profile.measure("scoring_work"):
                    self.scoring_service.evaluate_business(business, region=region)
            except Exception as exc:
                business.invalidate_score()
                failures.append(
                    ProcessingFailure(
                        index, "scoring", type(exc).__name__, original.name
                    )
                )
            return business, failures

        def report(stage):
            businesses = [item[0] for item in ordered.values()]
            emit(
                PipelineProgress(
                    stage=stage,
                    processed=len(ordered),
                    total=total,
                    website_failures=sum(
                        b.extraction_status
                        in {ExtractionStatus.FAILED, ExtractionStatus.PARTIAL}
                        for b in businesses
                    ),
                    processing_failures=len(search_result.failures)
                    + sum(len(item[1]) for item in ordered.values()),
                    email_count=sum(len(b.emails) for b in businesses),
                    phone_count=sum(len(b.phone_numbers) for b in businesses),
                    reported_credits=search_result.reported_credits,
                    unknown_credit_responses=search_result.unknown_credit_responses,
                )
            )

        contact_start = monotonic()
        report("processing")
        if self.contact_workers == 1:
            for index, original in enumerate(search_result.businesses):
                ordered[index] = process(index, original)
                report("processing")
        else:
            with ThreadPoolExecutor(max_workers=self.contact_workers) as executor:
                futures = {
                    executor.submit(process, index, original): index
                    for index, original in enumerate(search_result.businesses)
                }
                for future in as_completed(futures):
                    ordered[futures[future]] = future.result()
                    report("processing")
        contact_wall = monotonic() - contact_start
        # Completion order must not alter canonical persistence or failure order.
        for index in sorted(ordered):
            business, failures = ordered[index]
            result.businesses.append(business)
            result.failures.extend(failures)
        report("completed")
        result.duration_seconds = monotonic() - started
        result.performance = profile.snapshot()
        result.performance["contact_phase_wall_seconds"] = round(contact_wall, 6)
        return result
