# GEN-012: Directory stabilization and diagnostics

## Release scope

- Persist a closed, sanitized classification for new expected directory failures.
  Unknown exceptions retain generic messages. The existing failure transaction and
  job status are preserved. Historical failed jobs have no retroactive reason.
- Project safe, bounded directory counts to authenticated job responses. Never
  expose raw exception messages, warnings, request-failure keys, cookies or
  provider secrets. Existing job-level credit visibility is unchanged.
- Distinguish discovery, persistence, contact enrichment, warnings and ambiguous
  matches. A 100-result job can remain partial, and a 3-result job can complete;
  the requested limit is not a guarantee of directory coverage.
- Persist contact-field coverage for new jobs, counting processed observations
  before canonical deduplication. Legacy jobs omit unavailable coverage fields.
- Log directory job IDs and source hostnames (not paths, query strings or raw
  exceptions) for correlating worker output with job history.
- Improve history-table width, wrapping and mobile horizontal scrolling.
- Support repeated, explicitly marked sibling business cards with distinct name
  and address fields, even without website links or contact details. Require at
  least three distinct names and two distinct addresses within the same parent
  and record class. Preserve source evidence and existing profile-link checks.

## Security invariants

No changes to network transport, SSRF policy, redirect policy, access-denial
handling, request budgets, retries, browser isolation, authentication, database
roles or Serper use. Do not bypass CAPTCHA, restricted member directories or
HTTP denials. Do not infer contact details or business identity from a logo or
contact person's name. No new packages or schema migrations.

## Benchmark on December 11, 2026

12 submitted directory jobs, limit 100 each: 2 completed, 7 partial, 3 failed;
425 saved results; zero reported Serper credits. Counts are not audited recall or
precision. Worker-log-to-source mapping was inferred from chronological order.

The three failed sources need different handling:

- Kenya KCTA: public crawl shows a listing heading but no member rows; raw permitted
  response needed to distinguish empty and JavaScript-rendered content.
- Thailand ATTA: observed worker error says no admissible businesses and one
  unmatched profile; no weakening of profile identity checks.
- Australia ATEC: public page says full member contact directory requires sign-in.
  Do not automate member-only access without explicit authorization.

Sri Lanka TAASL and South Africa SATSA public crawls show more member content
than the saved counts. New Zealand TEC likewise advertises an inbound-member
listing. Exact current HTML and permission must be reviewed before site-specific
parser changes. The new generic card support is not a claim that these websites
are now supported. Public visibility does not establish permission to scrape.

## Verification

From a clean development branch, use `git apply --check` before applying. Clear
production feature flags; use development database credentials and `BLI_ENV` set
to `development`. Run Ruff format/check, the GEN-012 focused tests, full pytest,
Alembic check and database pipeline smoke verification. Run frontend lint, tests
and production build. Review `git diff` and do not commit raw captures.

For permitted sources, run the existing live preview CLI and compare results
against a manually sampled source listing. Record identities and contact coverage,
not only saved count. The three unsupported or low-coverage sources require actual
permitted HTML captures before a source-specific fix can be verified. Release only
via passing pull-request CI, Render deploy verification and updated worker.
