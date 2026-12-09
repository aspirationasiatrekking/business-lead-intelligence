"""Capture permitted public directory HTML as plain text for offline diagnosis."""

import argparse
import time
from pathlib import Path

from src.lead_intelligence.models.directory_request import validate_public_directory_url
from src.lead_intelligence.scrapers.website_scraper import create_secure_client
from src.lead_intelligence.services.live_directory import REQUEST_SECONDS, _read_listing


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--confirm-permitted", action="store_true")
    args = parser.parse_args()
    if not args.confirm_permitted or args.output.suffix.lower() != ".txt":
        parser.error("Confirm access permission and choose a .txt output file")
    url = validate_public_directory_url(args.url)
    deadline = time.monotonic() + REQUEST_SECONDS
    with create_secure_client() as client:
        with client.stream(
            "GET",
            url,
            headers={
                "Accept": "text/html, application/xhtml+xml",
                "Accept-Encoding": "gzip, identity",
            },
            follow_redirects=False,
        ) as response:
            print(f"HTTP status: {response.status_code}")
            print(f"Content type: {response.headers.get('content-type', '')}")
            print(f"Content encoding: {response.headers.get('content-encoding', '')}")
            if response.is_redirect:
                print("Redirect encountered; destination not followed.")
                return
            html = _read_listing(response, deadline, html=True)
    with args.output.open("x", encoding="utf-8") as output:
        output.write(html)
    print(f"Saved {len(html.encode('utf-8'))} bytes to {args.output}")


if __name__ == "__main__":
    main()
