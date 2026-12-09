import json

from src.lead_intelligence.services.generic_directory import discover_generic

BASE = "https://association.example.org/members"


def markup(data):
    return '<script type="application/ld+json">' + json.dumps(data) + "</script>"


def organization(name, url):
    return {"@type": "TravelAgency", "name": name, "url": url}


def test_structured_item_list_and_visible_links():
    data = {
        "@graph": [
            organization("Publisher", "https://publisher.example.org"),
            {
                "@type": "ItemList",
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "item": organization("First", "https://first.example.org"),
                    },
                    organization("Second", "https://second.example.org"),
                    organization("Private", "http://127.0.0.1"),
                    organization("Social", "https://facebook.com/example"),
                    organization("Internal", BASE + "/internal"),
                ],
            },
        ]
    }
    html = markup(data) + '<a href="https://third.example.org">Third</a>'
    result = discover_generic(BASE, lambda _: html, 10)
    assert [row.name for row in result] == ["Third", "First", "Second"]
    assert all(row.source_url == BASE for row in result)


def test_malformed_and_oversized_metadata_do_not_prevent_static_discovery():
    html = (
        '<script type="application/ld+json">{bad</script>'
        + markup({"large": "x" * (256 * 1024)})
        + '<a href="https://first.example.org">First</a>'
    )
    result = discover_generic(BASE, lambda _: html, 5)
    assert [row.name for row in result] == ["First"]


def test_structured_limit_and_duplicates():
    first = organization("First", "https://first.example.org")
    html = markup(
        {
            "@type": "ItemList",
            "itemListElement": [
                first,
                first,
                organization("Second", "https://second.example.org"),
            ],
        }
    )
    result = discover_generic(BASE, lambda _: html, 2)
    assert [row.name for row in result] == ["First", "Second"]
