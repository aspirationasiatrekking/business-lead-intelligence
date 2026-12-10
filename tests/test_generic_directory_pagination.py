from src.lead_intelligence.services.generic_directory import (
    MAX_LISTINGS,
    discover_generic,
)

BASE = "https://directory.example.org/country/uk/"
CHALLENGE = '<title>Checking your browser</title><form id="challenge-form"></form>'


def listing(first, count, next_page=None):
    html = "".join(
        f'<a href="https://company{i}.example.net">Travel Company {i}</a>'
        for i in range(first, first + count)
    )
    if next_page is not None:
        html += (
            '<nav class="pagination">'
            f'<a href="{BASE}page/{next_page}/">{next_page}</a></nav>'
        )
    return html


def test_collect_100_from_six_pages_and_preserve_page_evidence():
    calls = []

    def fetch(url):
        calls.append(url)
        page = 1 if url == BASE else int(url.rstrip("/").rsplit("/", 1)[1])
        return listing((page - 1) * 18 + 1, 18, page + 1)

    rows = discover_generic(BASE, fetch, 100)
    assert len(rows) == 100
    assert calls == [BASE, *(f"{BASE}page/{page}/" for page in range(2, 7))]
    assert len({row.name for row in rows}) == 100
    assert all(row.source_url == BASE for row in rows)
    assert rows[18].evidence_url == BASE + "page/2/"
    assert rows[-1].evidence_url == BASE + "page/6/"


def test_duplicates_do_not_consume_result_limit():
    pages = {
        BASE: listing(1, 2, 2),
        BASE + "page/2/": listing(2, 2, 3),
        BASE + "page/3/": listing(3, 2),
    }
    rows = discover_generic(BASE, pages.__getitem__, 4)
    assert [row.name for row in rows] == [f"Travel Company {i}" for i in range(1, 5)]


def test_limit_reached_on_first_page_does_not_fetch_next():
    calls = []

    def fetch(url):
        calls.append(url)
        return listing(1, 18, 2)

    assert len(discover_generic(BASE, fetch, 10)) == 10
    assert calls == [BASE]


def test_listing_cap_warns_when_more_pages_exist():
    calls = []
    warnings = []

    def fetch(url):
        calls.append(url)
        page = len(calls)
        return listing(page, 1, page + 1)

    rows = discover_generic(BASE, fetch, 100, pagination_warnings=warnings)
    assert len(calls) == len(rows) == MAX_LISTINGS == 20
    assert any("page limit" in warning for warning in warnings)


def test_later_page_failure_keeps_previous_results():
    warnings = []
    rows = discover_generic(
        BASE,
        lambda _: listing(1, 2, 2),
        10,
        fetch_next=lambda _: None,
        pagination_warnings=warnings,
    )
    assert len(rows) == 2
    assert any("later page" in warning for warning in warnings)


def test_later_page_challenge_stops_all_directory_requests():
    warnings = []
    calls = []
    pages = {BASE: listing(1, 2, 2), BASE + "page/2/": CHALLENGE}

    def fetch(url):
        calls.append(url)
        return pages[url]

    rows = discover_generic(BASE, fetch, 10, pagination_warnings=warnings)
    assert len(rows) == 2
    assert calls == list(pages)
    assert any("browser verification" in warning for warning in warnings)


def test_profile_only_listings_reach_more_than_old_twenty_profile_cap():
    calls = []

    def fetch(url):
        calls.append(url)
        if "/vendor/" in url:
            i = int(url.rsplit("/", 1)[1])
            return (
                f"<main><h1>Travel Company {i}</h1>"
                f'<a href="https://company{i}.example.net">Website</a></main>'
            )
        page = 1 if url == BASE else int(url.rstrip("/").rsplit("/", 1)[1])
        html = "".join(
            f'<article><h3><a href="/vendor/{i}">Travel Company {i}</a></h3></article>'
            for i in range((page - 1) * 18 + 1, page * 18 + 1)
        )
        return html + f'<a rel="next" href="{BASE}page/{page + 1}/">Next</a>'

    rows = discover_generic(BASE, fetch, 25)
    assert len(rows) == 25
    assert len(calls) == 27
    assert BASE + "page/3/" not in calls
    assert rows[-1].evidence_url == "https://directory.example.org/vendor/25"


def test_repeated_listing_content_stops_even_with_numbered_links():
    warnings = []
    calls = []
    html = listing(1, 2) + '<a rel="next" href="?page=2">Next</a>'

    def fetch(url):
        calls.append(url)
        return html

    rows = discover_generic(BASE, fetch, 10, pagination_warnings=warnings)
    assert len(rows) == 2
    assert calls == [BASE, BASE + "?page=2"]
    assert any("repeated listing content" in warning for warning in warnings)
