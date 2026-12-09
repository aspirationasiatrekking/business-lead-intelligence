"""Exercise native Chromium against synthetic data without real web traffic."""

import httpx

from src.lead_intelligence.services.browser_render import render_html
from src.lead_intelligence.services.generic_directory import discover_generic

SOURCE = "https://directory.example.org/operators"
HTML = """<!doctype html><html><body><main id="records"></main><script>
fetch('/data.json').then(response => response.json()).then(record => {
    const link = document.createElement('a');
    link.href = record.website;
    link.textContent = record.name;
    document.getElementById('records').appendChild(link);
});
fetch('https://127.0.0.1/should-not-be-requested').catch(() => {});
</script></body></html>"""


class Data(httpx.SyncByteStream):
    def __iter__(self):
        yield b'{"name":"Synthetic Travel","website":"https://travel.example.org/"}'


def main():
    calls = []

    def handler(request):
        url = str(request.url)
        if url != "https://directory.example.org/data.json":
            raise AssertionError("Unexpected broker destination")
        calls.append(url)
        return httpx.Response(
            200, headers={"content-type": "application/json"}, stream=Data()
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        html = render_html(SOURCE, HTML, client)
    if '<a href="https://travel.example.org/">Synthetic Travel</a>' not in html:
        raise RuntimeError("Expected rendered business link missing")
    if len(calls) != 1:
        raise RuntimeError("Unexpected broker request count")
    rows = discover_generic(SOURCE, lambda _: html, 1)
    if len(rows) != 1 or rows[0].name != "Synthetic Travel":
        raise RuntimeError("Rendered business was not recognized by directory parser")
    if rows[0].website != "https://travel.example.org":
        raise RuntimeError("Rendered business website mismatch")
    print("PASS: Rendered HTML accepted by generic directory parser")
    print("PASS: JavaScript listing rendered via synthetic HTTP broker")
    print("PASS: no private or external request reached the broker transport")


if __name__ == "__main__":
    main()
