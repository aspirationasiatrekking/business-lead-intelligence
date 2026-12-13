from bs4 import BeautifulSoup

from src.lead_intelligence.services.generic_directory import (
    _named_div_records,
    discover_generic,
)

SOURCE = "https://association.example.org/members"


def card(name, address, extra="", css="member-card"):
    return f"""<div class='{css}'>
        <h3 class='member-name'>{name}</h3>
        <p class='member-address'>{address}</p>
        {extra}
        </div>"""


def cards():
    return (
        card("First Travel", "10 Market Road", "<p>Contact Name: A Person</p>")
        + card("Second Travel", "20 Market Road")
        + card("Third Travel", "30 Market Road")
    )


def records(html):
    soup = BeautifulSoup(html, "html.parser")
    return list(_named_div_records(soup, SOURCE, SOURCE, {}))


def test_repeated_explicit_cards_without_website_are_admitted():
    result = discover_generic(SOURCE, lambda _: "<main>" + cards() + "</main>", 100)
    assert [row.name for row in result] == [
        "First Travel",
        "Second Travel",
        "Third Travel",
    ]
    assert [row.address for row in result] == [
        "10 Market Road",
        "20 Market Road",
        "30 Market Road",
    ]
    assert all(row.website is None and not row.emails for row in result)
    assert all(row.evidence_url == SOURCE for row in result)


def test_requested_limit_still_applies():
    assert len(discover_generic(SOURCE, lambda _: cards(), 2)) == 2


def test_contact_fields_are_confined_to_each_card():
    html = (
        card("First Travel", "10 Market Road", "<p>Email: sales@first.example.com</p>")
        + card("Second Travel", "20 Market Road")
        + card("Third Travel", "30 Market Road")
    )
    rows = records(html)
    assert rows[0].emails == ("sales@first.example.com",)
    assert not rows[1].emails and not rows[2].emails


def test_different_parent_groups_are_not_combined():
    html = "".join(
        f"<section>{card(f'Agency {i}', f'{i} Market Road')}</section>"
        for i in range(3)
    )
    assert records(html) == []


def test_ambiguous_names_and_nested_records_are_not_admitted():
    html = cards().replace(
        "<p class='member-address'>",
        "<h4 class='member-name'>Ambiguous</h4><p class='member-address'>",
    )
    assert records(html) == []
    assert records(card("Wrapper", "100 Road", cards())) == []


def test_generic_nonbusiness_cards_are_not_admitted():
    assert records(cards().replace("member-card", "news-card")) == []


def test_same_address_for_all_names_does_not_establish_listing_group():
    html = "".join(card(f"Agency {i}", "10 Market Road") for i in range(3))
    assert records(html) == []
