"""Read-only authenticated download checks against the local development API."""

import argparse
import csv
import io
from getpass import getpass

import requests
from openpyxl import load_workbook

BASE = "http://127.0.0.1:8000"
HEADERS = {"X-BLI-CSRF": "1", "Origin": BASE}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--country", default="NP")
    parser.add_argument("--city", default="Kathmandu")
    args = parser.parse_args()
    params = {"country_code": args.country, "city": args.city}
    with requests.Session() as session:
        session.trust_env = False
        url = f"{BASE}/api/v1/exports"
        anonymous = session.get(url, params=params, timeout=30, allow_redirects=False)
        assert anonymous.status_code == 401
        print("PASS: anonymous download rejected")
        username = input("Administrator username: ")
        password = getpass("Password: ")
        response = session.post(
            f"{BASE}/api/v1/auth/login",
            headers=HEADERS,
            json={"username": username, "password": password},
            timeout=30,
            allow_redirects=False,
        )
        del password
        if response.status_code != 200:
            raise RuntimeError(f"Login failed: HTTP {response.status_code}")
        try:
            location = session.get(
                f"{BASE}/api/v1/locations",
                params={"country_code": args.country},
                timeout=30,
                allow_redirects=False,
            )
            location.raise_for_status()
            matches = [
                item
                for item in location.json()["items"]
                if item["city"].casefold() == args.city.casefold()
            ]
            assert len(matches) == 1, "Location missing from first page"
            count = matches[0]["business_count"]
            assert count > 0, "Expected existing leads"
            csv_response = session.get(
                url,
                params={**params, "format": "csv"},
                timeout=60,
                allow_redirects=False,
            )
            csv_response.raise_for_status()
            csv_rows = list(
                csv.reader(io.StringIO(csv_response.content.decode("utf-8-sig")))
            )
            excel_response = session.get(
                url,
                params={**params, "format": "xlsx"},
                timeout=60,
                allow_redirects=False,
            )
            excel_response.raise_for_status()
            workbook = load_workbook(io.BytesIO(excel_response.content), read_only=True)
            try:
                xlsx_rows = list(workbook.active.values)
            finally:
                workbook.close()
            assert len(csv_rows) == len(xlsx_rows) == count + 1
            assert tuple(csv_rows[0]) == tuple(xlsx_rows[0])
            # Compare exported business names in stable canonical order.
            # CSV sanitization and spreadsheet text types may differ, so do not
            # claim full contact-field parity from this smoke test.
            assert [r[0] for r in csv_rows[1:]] == [r[0] for r in xlsx_rows[1:]]
            for result in (csv_response, excel_response):
                assert result.headers.get("Cache-Control") == "no-store"
                assert "attachment" in result.headers.get("Content-Disposition", "")
            print(
                "PASS: location count and CSV/Excel names and headers "
                f"({count} businesses)"
            )
        finally:
            logout = session.post(
                f"{BASE}/api/v1/auth/logout",
                headers=HEADERS,
                timeout=30,
                allow_redirects=False,
            )
            logout.raise_for_status()
    print("ALL LIVE EXPORT SMOKE CHECKS PASSED")


if __name__ == "__main__":
    main()
