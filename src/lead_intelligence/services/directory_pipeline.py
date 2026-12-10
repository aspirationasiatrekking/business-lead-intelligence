"""Local directory enrichment; independent of Serper and persistent jobs."""

from collections import Counter
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from threading import Lock
from urllib.parse import urlsplit

from src.lead_intelligence.models.business import Business
from src.lead_intelligence.models.extraction_status import ExtractionStatus
from src.lead_intelligence.models.pipeline_progress import PipelineProgress
from src.lead_intelligence.search.request_guard import guard_serper_requests
from src.lead_intelligence.services.contact_discovery import ContactDiscoveryService
from src.lead_intelligence.services.lead_scoring import LeadScoringService
from src.lead_intelligence.services.live_directory import discover_live_directory


@dataclass(slots=True)
class DirectoryExtraction:
    total_count: int
    parsed_count: int
    businesses: list[Business]
    processing_failures: list[tuple[int, str, str]]
    warnings: tuple[str, ...] = ()
    diagnostics: dict[str, int | dict[str, int]] | None = None

    def summary(self) -> dict:
        return {
            "total_count": self.total_count,
            "parsed_count": self.parsed_count,
            "business_count": len(self.businesses),
            "businesses_with_email": sum(bool(b.emails) for b in self.businesses),
            "businesses_with_phone": sum(
                bool(b.phone_numbers) for b in self.businesses
            ),
            "extraction_counts": dict(
                Counter(b.extraction_status.value for b in self.businesses)
            ),
            "processing_failures": self.processing_failures,
            "warnings": list(self.warnings),
            **(
                {"directory_diagnostics": self.diagnostics}
                if self.diagnostics is not None
                else {}
            ),
        }


def extract_directory(
    url: str,
    *,
    limit: int = 5,
    contact_workers: int = 1,
    on_progress: Callable[[PipelineProgress], None] | None = None,
) -> DirectoryExtraction:
    """Enrich reviewed directory candidates without assuming their geography."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100")
    if type(contact_workers) is not int or not 1 <= contact_workers <= 5:
        raise ValueError("Contact workers must be between 1 and 5")

    def emit(stage, results, total=None):
        if on_progress is not None:
            on_progress(
                PipelineProgress(
                    stage=stage,
                    processed=len(results),
                    total=total,
                    website_failures=sum(
                        b.extraction_status == ExtractionStatus.FAILED
                        for b, _ in results
                    ),
                    processing_failures=sum(len(f) for _, f in results),
                    email_count=sum(len(b.emails) for b, _ in results),
                    phone_count=sum(len(b.phone_numbers) for b, _ in results),
                    reported_credits=0,
                    unknown_credit_responses=0,
                )
            )

    def deny_provider():
        raise RuntimeError("Directory jobs cannot use Serper")

    emit("searching", [])
    with guard_serper_requests(deny_provider):
        listing = discover_live_directory(url, limit=limit)
    locks = {}

    def host(website: str | None) -> str:
        return (
            (urlsplit(website or "").hostname or "")
            .lower()
            .rstrip(".")
            .removeprefix("www.")
        )

    for candidate in listing.candidates:
        locks.setdefault(host(candidate.website), Lock())

    def process(item):
        # ContextVars do not automatically propagate to executor threads.
        with guard_serper_requests(deny_provider):
            return enrich(item)

    def enrich(item):
        index, candidate = item

        def original():
            evidence = candidate.evidence_url or candidate.source_url
            return Business(
                name=candidate.name,
                website=candidate.website,
                address=candidate.address,
                emails=list(candidate.emails),
                phone_numbers=list(candidate.phone_numbers),
                source_urls=list(dict.fromkeys([candidate.source_url, evidence])),
                email_sources={value: [evidence] for value in candidate.emails},
                phone_sources={value: [evidence] for value in candidate.phone_numbers},
            )

        business = original()
        failures = []
        try:
            if candidate.website:
                with locks[host(candidate.website)]:
                    ContactDiscoveryService(enrich_geography=True).discover(business)
                if (
                    candidate.emails or candidate.phone_numbers
                ) and business.extraction_status in (
                    ExtractionStatus.FAILED,
                    ExtractionStatus.NO_CONTACTS,
                ):
                    business.extraction_status = ExtractionStatus.PARTIAL
            else:
                business.extraction_status = (
                    ExtractionStatus.SUCCESS
                    if business.emails or business.phone_numbers
                    else ExtractionStatus.NO_WEBSITE
                )
        except Exception as exc:
            business = original()
            business.extraction_status = (
                ExtractionStatus.PARTIAL
                if business.emails or business.phone_numbers
                else ExtractionStatus.FAILED
            )
            failures.append((index, "contact_discovery", type(exc).__name__))
        try:
            LeadScoringService().evaluate_business(business)
        except Exception as exc:
            business.invalidate_score()
            failures.append((index, "scoring", type(exc).__name__))
        return business, failures

    results = []
    total = len(listing.candidates)
    emit("processing", results, total)
    if contact_workers == 1:
        for item in enumerate(listing.candidates):
            results.append(process(item))
            emit("processing", results, total)
    else:
        with ThreadPoolExecutor(max_workers=contact_workers) as executor:
            items = iter(enumerate(listing.candidates))
            futures = {}
            ordered = {}

            def submit_next():
                item = next(items, None)
                if item is not None:
                    futures[executor.submit(process, item)] = item[0]

            try:
                for _ in range(contact_workers):
                    submit_next()
                while futures:
                    finished, _ = wait(futures, return_when=FIRST_COMPLETED)
                    for future in finished:
                        index = futures.pop(future)
                        result = future.result()
                        ordered[index] = result
                        results.append(result)
                        emit("processing", results, total)
                    # No new work if a progress/ownership check failed.
                    for _ in finished:
                        submit_next()
            finally:
                for future in futures:
                    future.cancel()
            results = [ordered[index] for index in range(total)]
    emit("completed", results, total)
    return DirectoryExtraction(
        listing.total_count,
        listing.parsed_count,
        [business for business, _ in results],
        [failure for _, failures in results for failure in failures],
        listing.warnings,
        listing.diagnostics,
    )
