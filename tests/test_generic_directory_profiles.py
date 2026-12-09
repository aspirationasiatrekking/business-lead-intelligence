from src.lead_intelligence.services.generic_directory import discover_generic

BASE = "https://example.org/listing/travel"
FIRST = "https://example.org/vendor/first-123"
SECOND = "https://example.org/vendor/second-456"
LIST = """<main><article><h4><a href='/vendor/first-123'>First Travel</a></h4>
</article><article><a href='/vendor/second-456'><h4>Second Travel</h4></a>
</article></main>"""


def test_inferred_profiles_extract_website_and_direct_contacts():
    pages = {
        BASE: LIST,
        FIRST: """<main><h2>First Travel</h2>
        <a href='https://first.example.net'>Website</a></main>""",
        SECOND: """<main><h1>Second Travel</h1>
        <p>Address: 10 Market Road</p>
        <a href='mailto:info@second.example.net'>Email</a></main>""",
    }
    rows = discover_generic(BASE, pages.__getitem__, 5)
    assert [row.name for row in rows] == ["First Travel", "Second Travel"]
    assert rows[0].website == "https://first.example.net"
    assert rows[1].website is None
    assert rows[1].emails == ("info@second.example.net",)
    assert rows[1].address == "10 Market Road"
    assert rows[1].evidence_url == SECOND
    assert all(row.source_url == BASE for row in rows)


def test_profile_identity_mismatch_is_rejected():
    pages = {
        BASE: LIST,
        FIRST: "<h1>Unrelated</h1><a href='https://other.org'>Website</a>",
        SECOND: "<h1>Second Travel</h1>",
    }
    assert discover_generic(BASE, pages.__getitem__, 5) == []


def test_single_unknown_route_is_not_crawled():
    html = "<h4><a href='/vendor/first-123'>First Travel</a></h4>"
    calls = []

    def fetch(url):
        calls.append(url)
        return html

    assert discover_generic(BASE, fetch, 5) == []
    assert calls == [BASE]


def test_profile_does_not_collect_another_business_contact():
    pages = {
        BASE: LIST,
        FIRST: """<main><h1>First Travel</h1><h2>Other Travel</h2>
        <a href='mailto:other@example.net'>Email</a></main>""",
        SECOND: "<h1>Second Travel</h1>",
    }
    assert discover_generic(BASE, pages.__getitem__, 5) == []


def test_address_only_profile_is_preserved_without_inventing_contacts():
    pages = {
        BASE: LIST,
        FIRST: "<main><h1>First Travel</h1><address>12 Market Road</address></main>",
        SECOND: "<h1>Second Travel</h1>",
    }
    rows = discover_generic(BASE, pages.__getitem__, 5)
    assert len(rows) == 1
    assert rows[0].address == "12 Market Road"
    assert rows[0].website is None
    assert rows[0].emails == rows[0].phone_numbers == ()
    assert rows[0].evidence_url == FIRST
