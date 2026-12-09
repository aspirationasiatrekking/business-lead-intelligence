import json

from src.lead_intelligence.services.generic_directory import discover_generic

BASE = "https://association.example.org/members"


def markup(data):
    return '<script type="application/json">' + json.dumps(data) + "</script>"


def test_nested_business_collection():
    html = markup(
        {
            "props": {
                "pageProps": {
                    "tourOperators": [
                        {
                            "name": "First Travel",
                            "website": "https://first.example.org",
                        },
                        {
                            "companyName": "Second Travel",
                            "websiteUrl": "https://second.example.org",
                        },
                    ]
                }
            },
            "publisher": {
                "@type": "Organization",
                "name": "Publisher",
                "website": "https://publisher.example.org",
            },
        }
    )
    result = discover_generic(BASE, lambda _: html, 5)
    assert {item.name for item in result} == {"First Travel", "Second Travel"}
    assert all(item.source_url == BASE for item in result)


def test_reject_unsafe_generic_and_nonbusiness_links():
    html = markup(
        {
            "businesses": [
                {"name": "Private", "website": "http://127.0.0.1"},
                {"name": "Social", "website": "https://facebook.com/example"},
                {"name": "Internal", "website": BASE + "/internal"},
                {"name": "Website", "website": "https://first.example.org"},
                {"name": "Generic URL", "url": "https://second.example.org"},
            ]
        }
    )
    assert discover_generic(BASE, lambda _: html, 5) == []


def test_bad_json_does_not_break_static_parser():
    html = '<script type="application/json">{bad</script>'
    html += '<a href="https://first.example.org">First Travel</a>'
    assert [x.name for x in discover_generic(BASE, lambda _: html, 5)] == [
        "First Travel"
    ]


def test_deduplication_and_limit():
    record = {"name": "First Travel", "website": "https://first.example.org"}
    html = markup(
        {
            "operators": [
                record,
                record,
                {"name": "Second Travel", "website": "https://second.example.org"},
            ]
        }
    )
    assert [x.name for x in discover_generic(BASE, lambda _: html, 1)] == [
        "First Travel"
    ]
    assert len(discover_generic(BASE, lambda _: html, 5)) == 2


def test_large_payload_ignored():
    html = markup(
        {
            "padding": "x" * (512 * 1024),
            "businesses": [
                {"name": "First Travel", "website": "https://first.example.org"}
            ],
        }
    )
    assert discover_generic(BASE, lambda _: html, 5) == []
