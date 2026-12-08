import json

import pytest

from src.lead_intelligence.services.wild_apricot_directory import (
    MAX_RESPONSE_BYTES,
    parse_wild_apricot_response,
)

SOURCE = "https://www.cato.travel/our-members"


def envelope(inner, total=180):
    return "while(1); " + json.dumps({"TotalCount": total, "JsonStructure": inner})


def member(name, website):
    return (
        "{c1:[{fft:12,v:'123'}],c2:[{fft:2,v:"
        + json.dumps(name)
        + "}],c4:[{fft:2,v:"
        + json.dumps(website)
        + "}],f1:[1,2]}"
    )


def listing(*rows):
    return envelope("{members:[[" + ",".join(rows) + "]]}")


def test_observed_cato_layout():
    raw = envelope(
        "{members:[[{c1:[{fft:12,v:'1265581456'}],"
        "c2:[{fft:2,v:'50 Degrees North'}],"
        "c3:[{fft:4,v:'ACCREDITED, Tour Operator and/or Wholesaler'}],"
        "c4:[{fft:2,v:'www.fiftydegreesnorth.com'}],f1:[21147517,11002873]}]]}"
    )
    result = parse_wild_apricot_response(raw, SOURCE)
    assert result.total_count == 180
    assert result.parsed_count == 1
    assert result.candidates[0].name == "50 Degrees North"
    assert result.candidates[0].website == "https://www.fiftydegreesnorth.com"
    assert result.candidates[0].source_url == SOURCE


def test_entities_escapes_and_duplicate_candidates():
    raw = listing(
        member("Abercrombie &amp; Kent", "www.abercrombiekent.com.au"),
        member("Abercrombie & Kent", "http://www.abercrombiekent.com.au/"),
        member("O'Brien Tours", "https://obrien.example.org"),
        member("Café 🚀", "https://cafe.example.org"),
    )
    result = parse_wild_apricot_response(raw, SOURCE)
    assert [item.name for item in result.candidates] == [
        "Abercrombie & Kent",
        "O'Brien Tours",
        "Café 🚀",
    ]


@pytest.mark.parametrize(
    "website",
    [
        "",
        "javascript:alert(1)",
        "http://127.0.0.1",
        "http://[::1]",
        "https://facebook.com/alpha",
        "https://cato.travel/about",
        "https://user:pass@example.org",
        "https://example.org:8080",
    ],
)
def test_reject_unsafe_or_unrelated_urls(website):
    assert not parse_wild_apricot_response(
        listing(member("Example", website)), SOURCE
    ).candidates


def test_limit_and_count():
    result = parse_wild_apricot_response(
        listing(
            member("A", "www.alpha.example.org"), member("B", "www.beta.example.org")
        ),
        SOURCE,
        limit=1,
    )
    assert result.parsed_count == 2
    assert len(result.candidates) == 1


@pytest.mark.parametrize("limit", [0, 101, True])
def test_invalid_limit(limit):
    with pytest.raises(ValueError):
        parse_wild_apricot_response(listing(), SOURCE, limit=limit)


@pytest.mark.parametrize(
    "raw",
    [
        "{}",
        "while(1); {",
        envelope("{members:alert(1)}"),
        envelope("{members:[]} ; alert(1)"),
        envelope("{members:[],members:[]}"),
        envelope("{members:[1]}"),
        envelope("{members:[[1]]}"),
        envelope("{members:[]", 0),
        envelope("[" * 30 + "]" * 30),
        envelope("{members:[[{}]]}", 0),
    ],
)
def test_malformed_or_executable_response_rejected(raw):
    with pytest.raises(ValueError):
        parse_wild_apricot_response(raw, SOURCE)


def test_size_bound():
    with pytest.raises(ValueError, match="size limit"):
        parse_wild_apricot_response(" " * (MAX_RESPONSE_BYTES + 1), SOURCE)


def test_empty_directory():
    result = parse_wild_apricot_response(envelope("{members:[]}", 0), SOURCE)
    assert result.total_count == result.parsed_count == 0
    assert not result.candidates


def test_parallel_profile_ids_and_layout():
    raw = envelope(
        "{members:[["
        + member("Bare domain", "hero.travel")
        + ","
        + member("Second", "www.second.example.org")
        + "],[45818292,45818325]],layout:{c1:{v:true,h:'Logo',w:25},"
        "c2:{v:true,h:'Member Name',w:25},c4:{v:true,h:' Website',w:25}}}",
        total=2,
    )
    result = parse_wild_apricot_response(raw, SOURCE)
    assert result.parsed_count == 2
    assert len(result.candidates) == 2
    assert result.candidates[0].website == "https://hero.travel"


@pytest.mark.parametrize("ids", ["[]", "[0]", "[1,2]", "[true]", "['1']"])
def test_invalid_parallel_profile_ids(ids):
    raw = envelope(
        "{members:[[" + member("A", "www.a.example.org") + "]," + ids + "]}",
        total=1,
    )
    with pytest.raises(ValueError, match="Invalid Wild Apricot response"):
        parse_wild_apricot_response(raw, SOURCE)
