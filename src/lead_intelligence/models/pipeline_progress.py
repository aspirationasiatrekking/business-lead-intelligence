from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class PipelineProgress:
    stage: Literal["searching", "processing", "completed"]
    processed: int = 0
    total: int | None = None
    website_failures: int = 0
    processing_failures: int = 0
    email_count: int = 0
    phone_count: int = 0
    reported_credits: int | None = None
    unknown_credit_responses: int | None = None

    @property
    def percent(self) -> float | None:
        if self.total is None:
            return None
        if self.total == 0:
            return 100.0
        return 100.0 * self.processed / self.total
