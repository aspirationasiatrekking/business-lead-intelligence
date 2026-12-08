"""Pure row comparison for the rollback-only directory smoke test."""

from collections import Counter


def assert_export_additions(before, after, names):
    """Require every preexisting row unchanged, plus exactly the synthetic rows."""
    assert before[0] == after[0]
    assert not any(row[0] in names for row in before[1:])
    added = [row for row in after[1:] if row[0] in names]
    assert Counter(row[0] for row in added) == Counter(names)
    remaining = [row for row in after[1:] if row[0] not in names]
    assert Counter(remaining) == Counter(before[1:])
