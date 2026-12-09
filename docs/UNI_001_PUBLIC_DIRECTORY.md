# UNI-001 public static directory preview

Opt in with `BLI_GENERIC_DIRECTORIES=1` in both the development API and worker
process environments. Keep this off in production until live and security tests
pass. The existing `BLI_DIRECTORY_ENABLED=1` API switch remains required.

Supports public HTTPS pages with ordinary paths and optional single numeric
pagination parameters (`page`, `p`, `offset`, `start`). CATO and registered
selectors still take precedence. Static named external links, table rows, card
headings, explicitly linked same-origin member profiles, and rel=next pagination
are heuristic candidate sources. A plain visible URL can use its hostname as a
provisional business name. Confirm all candidates against source evidence before
use; neither link text nor a website address proves business identity.

Limits: five listing pages, twenty profiles, 2,000 examined anchors per page,
100 businesses, existing bounded response reader and 30-second discovery budget
checked during reads and between requests; connection/read timeouts also apply.
Discovery uses sequential GETs spaced at least 0.5 seconds apart and the existing
public-address-pinned transport. No redirect following, JavaScript, credentials,
CAPTCHA bypass or paid lookups. Existing contact extraction is reused. Respect
site terms and permissions; do not use the preview for bulk unattended scraping.

The static parser does not guarantee coverage or classify every unrelated link.
Failure of a listing/profile fetch can fail the discovery job. Total count is the
number of candidates collected, not a complete directory membership count.
No automatic correction or schema migration is introduced. Historical syntactically
valid directory URLs remain exportable even if generic submissions are disabled.

Verify locally: Ruff, full Python suite, PostgreSQL smoke tests, frontend tests and
build, then several previously unseen public sites with known expected listings.
Verify both API and worker feature flags and reject private destinations. Browser
fallback and real-site validation are separate release gates.
