# GEN-007: bounded generic static directory pagination

The existing result limit remains 1–100 businesses. The generic static HTML
adapter follows actual forward pagination controls before stripping navigation
markup. It does not manufacture URLs, click JavaScript, or invoke Serper.

Supported: `rel=next`, labelled Next controls in recognized pagination regions,
numbered pagination controls, `?page=2`, `?p=2`, `?paged=2`, `?pageno=2`, and
`/page/2/` paths. Increasing `offset` and `start` require an explicit Next link.
Unknown URL patterns, ambiguous next links, arbitrary query parameters, changes
to directory filters (including page size), cross-origin links, and backward or
skipped numbered pages are not followed. Starting on a later page does not crawl
backward. Only explicit links on the same directory route are eligible.

Limits: 20 listing pages and 100 profile requests per generic job, a 120-second
cooperative directory download budget, existing bounded wire/decoded sizes,
existing secure transport, no redirects, and existing 0.5-second minimum spacing
between request starts. CATO and manually reviewed selector adapters are unchanged.
The existing application result cap of 100 is not a site-wide total. Some large or
slow directories will return fewer results. JavaScript-only pagination is not
supported. Use only directories where automated access is permitted.

Each listing's evidence URL is retained; the original submitted URL remains the
job source. Exact repeated listing content stops pagination. Candidate deduplication
retains distinct names sharing a domain, and also matches a normalized name and
address. Profile-only links are resolved before advancing, within the shared
profile budget. Direct evidence is never invented.

If a later page is rejected, unavailable, or returns a detected verification
challenge, already discovered candidates are retained. Fixed warnings propagate
through the preview, pipeline and persisted job status (partial). Access denials
and safety/deadline violations stop further directory requests. The first page
must still succeed. No live browser is enabled.

## Verification

Run `python -m pytest tests/test_directory_pagination_policy.py
 tests/test_generic_directory_pagination.py tests/test_live_directory.py
 tests/test_directory_pipeline.py tests/test_directory_persistence.py` on one line.
Run the full test suite with development configuration, plus Ruff lint and format
checks. Use permitted live directories with real numbered links, testing 10,
25, and 100 results. Check the evidence URL, duplicates, partial warnings, and
zero Serper usage. Do not treat synthetic fixture results as a live site test.
