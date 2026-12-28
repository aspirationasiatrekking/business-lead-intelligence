from unittest.mock import patch

import httpx
import pytest

from src.lead_intelligence.models.directory_request import ECTAA_DIRECTORY
from src.lead_intelligence.services import live_directory as live
from src.lead_intelligence.services.ectaa_directory import parse_ectaa_members

HTML = b"""
<nav><a href="https://unrelated.example">Unrelated</a></nav>
<div class="row blok">
  <div class="moduleTextContent">
    <span style="font-size:22px"><strong>Austria</strong></span>
    <table><tbody>
      <tr><td>
        <p><strong>1. OERV (Association of Austrian Travel Agents)</strong></p>
        <p>Tel: +43 1 587 36 66</p>
        <p>E-mail: <a href="mailto:office@oerv.at">office@oerv.at</a></p>
        <p>Web: <a href="http://www.oerv.at">www.oerv.at</a></p>
      </td></tr>
      <tr><td>
        <p><strong>WKO (Travel Agents Association)</strong></p>
        <p>Web: <a href="https://www.wko.at">www.wko.at</a></p>
      </td></tr>
    </tbody></table>
  </div>
</div>
<div class="row blok">
  <div class="moduleTextContent">
    <span style="font-size:22px"><strong>Belgium</strong></span>
    <p><strong>BTC (Belgian Travel Confederation)</strong></p>
    <p>E-mail: info@btc-travel.be</p>
    <p>Web: <a href="https://btc-travel.be">www.btc-travel.be</a></p>
  </div>
</div>
"""


class Body(httpx.SyncByteStream):
    def __init__(self, data: bytes):
        self.data = data

    def __iter__(self):
        yield self.data


def test_parser_extracts_named_associations_and_contacts():
    candidates = parse_ectaa_members(HTML.decode(), ECTAA_DIRECTORY)

    assert [candidate.name for candidate in candidates] == [
        "OERV (Association of Austrian Travel Agents)",
        "WKO (Travel Agents Association)",
        "BTC (Belgian Travel Confederation)",
    ]
    assert [candidate.website for candidate in candidates] == [
        "http://www.oerv.at",
        "https://www.wko.at",
        "https://btc-travel.be",
    ]
    assert candidates[0].emails == ("office@oerv.at",)
    assert candidates[0].phone_numbers
    assert candidates[2].emails == ("info@btc-travel.be",)
    assert all(candidate.source_url == ECTAA_DIRECTORY for candidate in candidates)


def test_parser_limit_and_unsupported_layout():
    assert len(parse_ectaa_members(HTML.decode(), ECTAA_DIRECTORY, limit=1)) == 1
    assert (
        parse_ectaa_members(
            '<div class="row blok"><p>No member record</p></div>', ECTAA_DIRECTORY
        )
        == []
    )


def test_parser_separates_multiple_members_from_one_content_block():
    html = """
    <div class="row blok"><div class="moduleTextContent">
      <p><span style="font-size:22px"><strong>Italy</strong></span>
      <p><strong>1. Confturismo</strong><strong>(Italian Travel Association)</strong>
      <p>Tel: +39 02 1234 5678
      <p>E-mail: first@example.it
      <p>Web: <a href="https://first.example.it">www.first.example.it</a>
      <p><strong>2. FTO</strong><strong>(Federazione Turismo Organizzato)</strong>
      <p>Tel: +39 06 9876 5432
      <p>E-mail: second@example.it
      <p>Web: <a href="https://second.example.it">www.second.example.it</a>
    </div></div>
    """

    candidates = parse_ectaa_members(html, ECTAA_DIRECTORY)

    assert [candidate.name for candidate in candidates] == [
        "Confturismo (Italian Travel Association)",
        "FTO (Federazione Turismo Organizzato)",
    ]
    assert [candidate.emails for candidate in candidates] == [
        ("first@example.it",),
        ("second@example.it",),
    ]
    assert candidates[0].phone_numbers
    assert candidates[1].phone_numbers
    assert set(candidates[0].phone_numbers).isdisjoint(candidates[1].phone_numbers)
    assert [candidate.website for candidate in candidates] == [
        "https://first.example.it",
        "https://second.example.it",
    ]


@pytest.mark.parametrize(
    "html,error",
    [
        (HTML.decode() + '<a rel="next" href="?page=2">Next</a>', "Paginated"),
        ("x" * (5 * 1024 * 1024 + 1), "size limit"),
    ],
)
def test_parser_rejects_unsupported_or_oversized_content(html, error):
    with pytest.raises(ValueError, match=error):
        parse_ectaa_members(html, ECTAA_DIRECTORY)


def test_live_adapter_uses_one_bounded_get():
    calls = []

    def handler(request):
        calls.append((request.method, str(request.url)))
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            stream=Body(HTML),
        )

    with patch.object(live, "create_secure_client") as factory:
        factory.return_value = httpx.Client(transport=httpx.MockTransport(handler))
        result = live.discover_live_directory(ECTAA_DIRECTORY, limit=2)

    assert calls == [("GET", ECTAA_DIRECTORY)]
    assert result.total_count == result.parsed_count == 3
    assert [candidate.name for candidate in result.candidates] == [
        "OERV (Association of Austrian Travel Agents)",
        "WKO (Travel Agents Association)",
    ]


def test_live_adapter_does_not_follow_redirects():
    with patch.object(live, "create_secure_client") as factory:
        factory.return_value = httpx.Client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    302,
                    headers={
                        "content-type": "text/html",
                        "location": "https://other.example/",
                    },
                    stream=Body(HTML),
                )
            )
        )
        with pytest.raises(live.DirectoryResponseError, match="HTTP 302"):
            live.discover_live_directory(ECTAA_DIRECTORY)
