"""Preview candidates from locally saved directory HTML, without network access."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from src.lead_intelligence.services.directory_discovery import (
    MAX_HTML_BYTES,
    discover_candidates,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("html", type=Path)
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--selector", required=True)
    args = parser.parse_args()
    with args.html.open("rb") as handle:
        raw = handle.read(MAX_HTML_BYTES + 1)
    if len(raw) > MAX_HTML_BYTES:
        parser.error("HTML exceeds size limit")
    candidates = discover_candidates(
        raw.decode("utf-8", errors="replace"),
        args.source_url,
        selector=args.selector,
    )
    print(
        json.dumps([asdict(item) for item in candidates], ensure_ascii=True, indent=2)
    )


if __name__ == "__main__":
    main()
