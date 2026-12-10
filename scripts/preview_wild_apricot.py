"""Preview a saved Wild Apricot response without making network requests."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from src.lead_intelligence.services.wild_apricot_directory import (
    MAX_RESPONSE_BYTES,
    parse_wild_apricot_response,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("response", type=Path)
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    try:
        with args.response.open("rb") as handle:
            raw = handle.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError("Directory response exceeds size limit")
        result = parse_wild_apricot_response(
            raw.decode("utf-8-sig"), args.source_url, limit=args.limit
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    output = asdict(result)
    if output["diagnostics"] is None:
        del output["diagnostics"]
    print(json.dumps(output, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
