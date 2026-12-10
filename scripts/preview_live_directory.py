"""Preview a supported live directory without crawling business websites."""

import argparse
import json
from dataclasses import asdict

import httpx

from src.lead_intelligence.services.live_directory import discover_live_directory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument(
        "--confirm-permitted",
        action="store_true",
        help="Confirm automated access is permitted",
    )
    args = parser.parse_args()
    if not args.confirm_permitted:
        parser.error("Confirm directory access permissions with --confirm-permitted")
    try:
        result = discover_live_directory(args.url, limit=args.limit)
    except (httpx.HTTPError, OSError, ValueError) as exc:
        if isinstance(exc, ValueError):
            parser.error(str(exc))
        parser.error(f"Directory discovery failed ({type(exc).__name__})")
    output = asdict(result)
    if output["diagnostics"] is None:
        del output["diagnostics"]
    output["candidate_count"] = len(result.candidates)
    print(json.dumps(output, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
