import pytest
from bs4 import BeautifulSoup

from src.lead_intelligence.services.directory_pagination import (
    next_listing_url,
    pagination_links,
)

BASE = "https://directory.example.org/country/uk/"


def next_url(html, current=BASE):
    soup = BeautifulSoup(html, "html.parser")
    return next_listing_url(current, pagination_links(soup))


def test_numbered_links_in_navigation_choose_only_next_page():
    html = """<nav aria-label="Pagination">
    <a href="/country/uk/page/18/">18</a>
    <a href="/country/uk/page/3/">3</a>
    <a href="/country/uk/page/2/">2</a></nav>"""
    assert next_url(html) == BASE + "page/2/"
    assert next_url(html, BASE + "page/2/") == BASE + "page/3/"
    assert next_url(html, BASE + "page/3/") is None


@pytest.mark.parametrize("key", ["page", "p", "paged", "pageno"])
def test_query_pagination_keeps_filters_and_limit(key):
    current = BASE + "?country=GB&limit=18"
    html = f'<a rel="next" href="?{key}=2&amp;limit=18&amp;country=GB">Next</a>'
    assert next_url(html, current) == BASE + f"?{key}=2&limit=18&country=GB"


@pytest.mark.parametrize(
    "href",
    [
        "https://other.example.org/country/uk/?page=2",
        "http://directory.example.org/country/uk/?page=2",
        "https://directory.example.org:8443/country/uk/?page=2",
        "https://user@directory.example.org/country/uk/?page=2",
        "https://127.0.0.1/country/uk/?page=2",
        "/country/france/page/2/",
        "/account/?page=2",
        "?page=3",
        "?page=1",
        "?page=2&country=FR",
        "?page=2&token=secret",
        "?page=2&page=3",
        "?page=2#fragment",
        "?page=2&offset=20",
        "/country/uk/page/2/?page=2",
        "/country/uk/page/2/extra",
        "/country/uk/%2e%2e/page/2/",
    ],
)
def test_reject_unsafe_or_out_of_scope_next_link(href):
    assert next_url(f'<a rel="next" href="{href}">Next</a>') is None


@pytest.mark.parametrize(
    "query", ["page=2", "page=2&country=FR", "page=2&country=GB&limit=5"]
)
def test_never_drop_or_change_filters(query):
    current = BASE + "?country=GB&limit=18"
    assert next_url(f'<a rel="next" href="?{query}">Next</a>', current) is None


def test_offset_requires_explicit_forward_control():
    current = BASE + "?offset=18&limit=18"
    html = '<div class="pagination"><a href="?offset=36&amp;limit=18">3</a></div>'
    assert next_url(html, current) is None
    html = '<a rel="next" href="?offset=36&amp;limit=18">Next</a>'
    assert next_url(html, current) == BASE + "?offset=36&limit=18"
    assert next_url(html, BASE + "?offset=54&limit=18") is None


def test_unrelated_numeric_links_and_disabled_controls_are_not_followed():
    html = """<a href="?page=2">2</a>
    <div class="pagination"><a aria-disabled="true" href="?page=2">Next</a>
    <a rel="prev" href="?page=2">Previous</a></div>"""
    assert next_url(html) is None


def test_ambiguous_next_targets_fail_closed():
    html = """<a rel="next" href="?page=2">Next</a>
    <a rel="next" href="/country/uk/page/2/">Next</a>"""
    assert next_url(html) is None


def test_different_pagination_parameter_cannot_change_existing_mode():
    assert next_url('<a rel="next" href="?p=3">Next</a>', BASE + "?page=2") is None


def test_wordpress_next_link_and_numeric_controls():
    html = """<a class="page-numbers" href="/country/uk/page/2/">2</a>
    <a class="next page-numbers" href="/country/uk/page/2/">Next &raquo;</a>"""
    assert next_url(html) == BASE + "page/2/"
