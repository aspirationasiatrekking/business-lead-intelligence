import pytest

from src.lead_intelligence.services.directory_discovery import discover_candidates

SOURCE = "https://directory.example.org/members"
HTML = """
<nav><a class="member" href="https://sponsor.example.org">Sponsor</a></nav>
<a class="member" href="https://alpha.example.org">Alpha Tours</a>
<a class="member" href="https://alpha.example.org/">Alpha Tours</a>
<a class="member" href="/profile/1">Profile</a>
<a class="member" href="https://facebook.com/alpha">Social</a>
<a class="member" href="http://127.0.0.1">Private</a>
<a class="member" href="https://beta.example.org">Beta Tours</a>
<a href="https://unrelated.example.org">Unrelated</a>
"""


def test_selected_external_candidates_only():
    result = discover_candidates(HTML, SOURCE, selector="a.member")
    assert [item.name for item in result] == ["Alpha Tours", "Beta Tours"]
    assert all(item.source_url == SOURCE for item in result)


def test_limit():
    assert len(discover_candidates(HTML, SOURCE, selector="a.member", limit=1)) == 1


@pytest.mark.parametrize("limit", [0, 101, True])
def test_invalid_limit(limit):
    with pytest.raises(ValueError):
        discover_candidates(HTML, SOURCE, selector="a.member", limit=limit)


def test_empty_directory_does_not_invent_members():
    assert (
        discover_candidates(
            "<script>loadMembers()</script>", SOURCE, selector="a.member"
        )
        == []
    )
