"""Measure SQL on the save transaction only; no statements or values retained."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from time import monotonic

from sqlalchemy import event
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session


@dataclass
class SqlProfile:
    count: int = 0
    seconds: float = 0.0
    available: bool = False


@contextmanager
def profile_sql(session: Session, *, enabled: bool) -> Iterator[SqlProfile]:
    profile = SqlProfile()
    if not enabled:
        yield profile
        return
    connection = session.connection()
    if not isinstance(connection, Connection):
        yield profile
        return
    profile.available = True
    starts: dict[int, float] = {}

    def before(conn, cursor, statement, parameters, context, executemany):
        profile.count += 1
        starts[id(context)] = monotonic()

    def after(conn, cursor, statement, parameters, context, executemany):
        start = starts.pop(id(context), None)
        if start is not None:
            profile.seconds += monotonic() - start

    event.listen(connection, "before_cursor_execute", before)
    event.listen(connection, "after_cursor_execute", after)
    try:
        yield profile
    finally:
        event.remove(connection, "before_cursor_execute", before)
        event.remove(connection, "after_cursor_execute", after)
