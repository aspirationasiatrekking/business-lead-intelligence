from src.lead_intelligence.services.generic_directory import discover_generic

BASE = "https://association.example.org/members"


def test_lists_cards_tables_profiles_and_pagination():
    pages = {
        BASE: """<nav><a href="https://other.org">Other</a></nav>
        <ul><li><a href="https://one.example.org">First Travel</a></li></ul>
        <table><tr><td>Second Travel</td><td><a href="https://two.example.org">Website</a></td></tr></table>
        <article><h2>Third Travel</h2>
<a href="https://three.example.org">Visit website</a></article>
        <a href="/members/four">Fourth Travel</a>
        <a rel="next" href="?page=2">Next</a>""",
        BASE + "?page=2": '<a href="https://five.example.org">Fifth Travel</a>',
        BASE
        + "/four": '<h1>Fourth Travel</h1><a href="https://four.example.org">Website</a>',
    }
    result = discover_generic(BASE, pages.__getitem__, 10)
    assert {row.name for row in result} == {
        "First Travel",
        "Second Travel",
        "Third Travel",
        "Fourth Travel",
        "Fifth Travel",
    }
    assert all(row.source_url == BASE for row in result)


def test_no_cross_origin_pagination_or_private_candidates():
    calls = []

    def fetch(url):
        calls.append(url)
        return """<a rel="next" href="https://other.org/members">Next</a>
        <a href="http://127.0.0.1/">Local</a>
        <a href="https://facebook.com/example">Social</a>
        <a href="https://one.example.org">First Travel</a>"""

    result = discover_generic(BASE, fetch, 10)
    assert calls == [BASE]
    assert [row.name for row in result] == ["First Travel"]


def test_limit_and_loop():
    calls = []

    def fetch(url):
        calls.append(url)
        return (
            '<a href="https://one.example.org">First Travel</a>'
            '<a rel="next" href="/members">Next</a>'
        )

    assert len(discover_generic(BASE, fetch, 1)) == 1
    assert calls == [BASE]


def test_decorative_website_label_is_not_a_business():
    html = '<a href="https://one.example.org">Website ↗</a>'
    assert discover_generic(BASE, lambda _: html, 5) == []


def test_nested_link_uses_member_heading():
    html = """<article><h2>First Travel</h2><div class="member-button">
    <a href="https://one.example.org">Website ↗</a></div></article>"""
    result = discover_generic(BASE, lambda _: html, 5)
    assert [row.name for row in result] == ["First Travel"]


def test_same_name_and_host_variants_but_preserve_distinct_names():
    html = """<a href="http://one.example.org">First Travel</a>
    <a href="https://www.one.example.org/contact">First Travel</a>
    <a href="https://one.example.org/other">Second Travel</a>"""
    result = discover_generic(BASE, lambda _: html, 5)
    assert [row.name for row in result] == ["First Travel", "Second Travel"]


def test_repeated_plain_div_cards_use_linked_business_heading():
    html = """<main><div class="grid">
    <div class="rounded"><div><h3><a href="/vendor/one">First Travel</a></h3></div>
    <div><a href="https://one.example.org">one.example.org</a></div></div>
    <div class="rounded"><div><h3><a href="/vendor/two">Second Travel</a></h3></div>
    <div><a href="https://two.example.org">two.example.org</a></div></div>
    </div></main>"""
    rows = discover_generic(BASE, lambda _: html, 2)
    assert [row.name for row in rows] == ["First Travel", "Second Travel"]


def test_unrelated_single_heading_does_not_replace_domain_label():
    html = """<main><div><h3><a href="/about">About Travel</a></h3>
    <a href="https://one.example.org">one.example.org</a></div></main>"""
    rows = discover_generic(BASE, lambda _: html, 1)
    assert [row.name for row in rows] == ["one.example.org"]
