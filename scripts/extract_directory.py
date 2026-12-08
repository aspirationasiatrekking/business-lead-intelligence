"""Run a local directory contact extraction and export without database writes."""

import argparse
import json
from pathlib import Path

import httpx

from src.lead_intelligence.exporters.csv_exporter import export_businesses_to_csv
from src.lead_intelligence.exporters.excel_exporter import export_businesses_to_excel
from src.lead_intelligence.services.directory_pipeline import extract_directory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--contact-workers", type=int, default=1)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--confirm-permitted", action="store_true")
    args = parser.parse_args()
    if not args.confirm_permitted:
        parser.error("Confirm permission for directory and business website access")
    try:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        csv_path = args.output_dir / "directory-leads.csv"
        xlsx_path = args.output_dir / "directory-leads.xlsx"
        if csv_path.exists() or xlsx_path.exists():
            parser.error("Output files exist; choose a new output directory")
        result = extract_directory(
            args.url, limit=args.limit, contact_workers=args.contact_workers
        )
        export_businesses_to_csv(result.businesses, str(csv_path))
        export_businesses_to_excel(result.businesses, str(xlsx_path))
    except (httpx.HTTPError, OSError, ValueError) as exc:
        parser.error(f"Directory extraction failed ({type(exc).__name__})")
    print(json.dumps(result.summary(), indent=2))


if __name__ == "__main__":
    main()
