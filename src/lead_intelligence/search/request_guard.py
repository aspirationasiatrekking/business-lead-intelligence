"""Worker-scoped guard executed before every outbound Serper HTTP attempt."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_guard: ContextVar[Callable[[], None] | None] = ContextVar(
    "serper_request_guard", default=None
)


def before_serper_request() -> None:
    guard = _guard.get()
    if guard is not None:
        guard()


@contextmanager
def guard_serper_requests(guard: Callable[[], None]) -> Iterator[None]:
    token = _guard.set(guard)
    try:
        yield
    finally:
        _guard.reset(token)
