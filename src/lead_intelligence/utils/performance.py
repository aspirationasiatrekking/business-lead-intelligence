"""Job-local, aggregate-only diagnostics; never retain request contents."""

from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from time import monotonic


class PerformanceProfile:
    def __init__(self) -> None:
        self._lock = Lock()
        self._seconds: Counter[str] = Counter()
        self._counts: Counter[str] = Counter()
        self._website_failures: Counter[str] = Counter()

    @contextmanager
    def measure(self, stage: str) -> Iterator[None]:
        start = monotonic()
        try:
            yield
        finally:
            with self._lock:
                self._seconds[stage] += monotonic() - start
                self._counts[stage] += 1

    def failure(self, reason: str) -> None:
        with self._lock:
            self._website_failures[reason] += 1

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "seconds": {k: round(v, 6) for k, v in self._seconds.items()},
                "counts": dict(self._counts),
                "website_fetch_failures": dict(self._website_failures),
            }


_active: ContextVar[PerformanceProfile | None] = ContextVar(
    "active_performance_profile", default=None
)


@contextmanager
def activate(profile: PerformanceProfile) -> Iterator[None]:
    token = _active.set(profile)
    try:
        yield
    finally:
        _active.reset(token)


@contextmanager
def timed(stage: str) -> Iterator[None]:
    profile = _active.get()
    if profile is None:
        yield
    else:
        with profile.measure(stage):
            yield


def record_website_failure(reason: str) -> None:
    profile = _active.get()
    if profile is not None:
        profile.failure(reason)
