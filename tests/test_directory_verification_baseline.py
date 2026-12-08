import pytest

from scripts.directory_verification_helpers import assert_export_additions


@pytest.mark.parametrize("existing", [[], [("Existing agency", "old@example.com")]])
def test_exact_additions_allow_populated_or_empty_directory(existing):
    before = [("Business Name", "Emails"), *existing]
    after = [*before, ("Synthetic 1", "x"), ("Synthetic 2", "y")]
    assert_export_additions(before, after, {"Synthetic 1", "Synthetic 2"})


@pytest.mark.parametrize(
    "after",
    [
        [("Existing agency", "changed"), ("Synthetic 1", "x"), ("Synthetic 2", "y")],
        [("Synthetic 1", "x"), ("Synthetic 2", "y")],
        [
            ("Existing agency", "old"),
            ("Synthetic 1", "x"),
            ("Synthetic 2", "y"),
            ("Synthetic 2", "y"),
        ],
        [("Existing agency", "old"), ("Synthetic 1", "x")],
    ],
)
def test_missing_changed_or_duplicate_rows_are_rejected(after):
    header = ("Business Name", "Emails")
    before = [header, ("Existing agency", "old")]
    with pytest.raises(AssertionError):
        assert_export_additions(
            before, [header, *after], {"Synthetic 1", "Synthetic 2"}
        )
