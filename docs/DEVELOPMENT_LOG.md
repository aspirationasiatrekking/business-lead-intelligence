
# Business Lead Intelligence — Development Log

## Purpose

Maintain a chronological record of development progress,
significant changes, verification results, known issues,
and upcoming tasks.

Update this document after each development session.

---

## 24 November 2026

### Development

- Established the Python business discovery backend.
- Integrated Serper Places and Resolve APIs.
- Developed business mapping and normalization.
- Developed website scraping and contact extraction.
- Implemented business deduplication.
- Implemented lead scoring.
- Implemented Excel and CSV exports.
- Added automated tests for core components.

### Outcome

Functional local backend prototype established.

---

## 25 November 2026

### Development

- Improved Serper request handling.
- Improved retry and rate limiting behavior.
- Improved business search service testability.
- Improved mapping failure isolation.
- Introduced processing result models.
- Corrected mapper failure indexing.
- Improved spreadsheet formula injection protection.
- Added Serper Places response validation.
- Added Serper Resolve response validation.
- Added malformed JSON error handling.
- Configured GitHub Actions CI.
- Updated automated tests.
- Applied Ruff linting and formatting improvements.

### Verification

- Pytest: Passed
- Ruff linting: Passed
- Ruff formatting: Passed
- GitHub Actions: Passed

Results are based on the reported development checkpoint.

### Git Checkpoint

Commit: d167788

Description:
Add error handling for invalid JSON responses from Serper API.

### Remaining Work

- Establish permanent project documentation.
- Perform comprehensive backend audit.
- Expand business data model.
- Verify international compatibility.
- Resolve remaining security and reliability issues.

---

## 26 November 2026 — Day 4

Documentation foundation committed at 530ecd8. Backend stabilization implemented through 7bc9e25, with final website acquisition changes staged. Major work:

- Dependency cleanup and CI checks (379be8e, f2aadcf).
- Secure HTTP transport and DNS rebinding protection (2eea348).
- International search requests, pagination and credits (c458ddc, 8b6227e).
- CID-aware identity and deduplication (645d8ee).
- Contact extraction and provenance (3703b5e); offline geographic enrichment (83c1f5e).
- Scoring version/snapshot (4080adc); atomic export security (c40557f).
- Reusable pipeline (6d842c9); explicit configuration and credential security (7bc9e25).
- Staged acquisition batch: optional organic search, name/phone verification, provenance and diagnostics, HTTP 200 policy, contact-link filtering and quieter HTTP logs.

### Verification

Local verification on 26 November 2026 (Python 3.13.17, Windows):

- 1,173 tests passed in 19.79 seconds; 96% statement coverage (2,012 statements, 80 missed). Coverage excludes main.py and is not branch coverage.
- pip check and Ruff lint passed; 86 Python files formatted; staged and unstaged diff checks clean.
- Both declared-dependency and installed-environment pip-audit scans reported no known vulnerabilities earlier in the session; no dependencies changed in the final acquisition batch.
- Gitleaks: 38 commits / approximately 706,801 bytes of history and 14,197 bytes of staged changes scanned; no leaks, both exit codes 0. .env ignored, untracked and absent from available history.
- Latest acquisition changes: 11 staged files, 337 insertions, 2 deletions, based on 7bc9e25. Final commit and remote CI not yet verified.

### Live acceptance

Kathmandu, London and Denver searches completed; latest London run returned 10 direct websites, seven successful extractions, two no-contact outcomes and one failed fetch, all exported. No organic request needed in the last run. Earlier organic calls executed successfully but their recovery benefit was not established. See PROJECT_STATUS.md for run-level metrics.

### Remaining work

Final documentation and .env.example review, staged secret scan, commit/push and CI verification. Phase 4 database design follows. See BACKEND_AUDIT.md for deferred risks. No production readiness claim.

## 27 December 2026

### Objectives

- Add country-wide requested-location exports.
- Add shared custom lead-group persistence and management.
- Preserve city exports and existing CSV/XLSX behavior.

### Completed Work

- Added country-wide canonical-business SQL coverage and export API scope.
- Added the country-wide scope selector and count UI.
- Added lead-group and lead-group-membership SQLAlchemy models.
- Added Alembic revision `4a8c2d1e5f60_add_custom_lead_groups.py`.
- Added authenticated lead-group CRUD, membership and export endpoints.
- Added the Lead Groups React page and stored-business selection.
- Added focused backend and frontend regression tests.

### Verification

- Frontend export scope test: passed.
- Targeted backend feature tests: 25 passed.
- Frontend TypeScript/Vite production build: passed.
- Focused verification completed on feature branch; full suites and final CI remain pending.

### Git Checkpoint

- Branch: `feature/country-exports-lead-groups`
- Commit: not yet created

### Issues and Blockers

- The lead-group migration is not applied and must not be applied automatically.
- Full frontend suite showed two timeout failures under parallel test load in unrelated existing test files; targeted export test passed.
- Full backend suite requires development dependencies and a complete environment rerun.

### Next Tasks

- Complete full backend/frontend verification.
- Review the migration offline SQL and final diff.
- Commit on the feature branch.
- Request approval before migration or deployment.

## 28 December 2026

### Objectives

- Search the manager's supplied countries with one shared query.
- Queue each country as a country-wide job and show status in the frontend.
- Preserve existing city searches, exports, and duplicate protection.

### Completed Work

- Added country-only search normalization, signatures, and query generation.
- Added Alembic revision `e14f7b26c9a1` to permit an empty requested city, with
  a guarded downgrade that refuses to discard country-only history.
- Added authenticated batch submission for up to 50 unique countries, matching
  the single-search 100-result default/cap with per-country duplicate skipping.
- Added the 46 supplied countries to the Extractor, a paid-search confirmation,
  and a progress table that refreshes job statuses while they are active.
- Kept CLI city input and city-only exports strict about blank cities.

### Verification

- Backend: 2,500 tests passed; 90% statement coverage.
- Frontend: 39 tests passed; ESLint and TypeScript/Vite production build passed.
- Ruff lint/format, `pip check`, and `git diff --check` passed.
- Alembic head and migration upgrade/downgrade SQL checked offline. The
  configured database advanced from `4a8c2d1e5f60` through `b7e6a9140c32` to
  `e14f7b26c9a1`; `alembic current` confirmed the new head.
- No paid provider requests were made.
- One Starlette/httpx deprecation warning remains. `.env` was not opened or
  changed.

### Git Checkpoint

- Branch: `main`
- Commit: `d000e77` (pushed to `origin/main`)
- Both GitHub workflows passed for `d000e77`; deployment has not been verified.

## Development Entry Template

### Date

YYYY-MM-DD

### Objectives

- Task objectives

### Completed Work

- Verified completed tasks

### Files Changed

- Relevant files

### Verification

- Pytest results
- Ruff linting results
- Ruff formatting results
- CI results

### Git Checkpoint

- Commit hash
- Commit description

### Issues and Blockers

- Known issues
- Deferred work
- Unresolved blockers

### Next Tasks

- Next prioritized tasks

### DIR-005-FINAL — Integration release candidate

Drafted directory-aware guarded worker, API, progress and filtered exports, plus
frontend integration and verification cases. See `docs/DIRECTORY_INTEGRATION_RELEASE.md`
for rollout instructions, limitations and pending gates. Directory submissions
remain disabled by default. Production readiness has not been verified.

## 27 December 2026 — Worker Error Recovery

### Completed

- Confirmed website fetch errors are isolated to the affected business; unsafe destinations and oversized responses remain blocked.
- Updated the guarded worker to terminalize an interrupted active job without replaying it and continue polling after a job error only after that job reaches a terminal state.
- Kept shared request-budget exhaustion as a worker-wide stop so the remaining queue is not failed without requests.
- Recovered one legacy interrupted production job without replaying it, then executed one bounded queued job successfully. No job remained running; additional queued jobs were left untouched.

### Verification

- Full backend suite: 2,423 passed; 91% statement coverage.
- `pip check`, Ruff lint and Ruff format checks passed.
- One bounded production job completed with 27 results and 4 reported Serper credits; no unknown-credit responses.
- GitHub Actions for this worker change: pending.

## 27 December 2026 — Directory Worker Configuration

### Findings and Changes

- Read-only preflight confirmed the reported directory job is still queued and rejected by worker admission as unsupported. The worker `.env` and process environment had neither the generic-directory opt-in nor a reviewed HTML registry.
- Updated the CLI to load only `BLI_GENERIC_DIRECTORIES` and `BLI_HTML_DIRECTORIES` from the root `.env`; explicit process variables continue to take precedence. No database or provider secrets are loaded by this helper.
- Did not retry the production job because its API-approved directory configuration is not present in the worker environment. This avoids bypassing the directory approval policy.

### Verification

- Focused worker and directory admission tests: 23 passed.
- Full backend suite: 2,426 passed; 91% statement coverage.
- `pip check`, Ruff lint, and Ruff format checks passed.
- Pytest reported three existing environment/dependency warnings: an unrecognized `asyncio_default_fixture_loop_scope` option, an OpenTelemetry deprecation, and a Starlette/httpx deprecation. These are unrelated to the worker configuration change.

## 27 December 2026 — Combined Exports and Campaign Drafts

### Completed

- Added filtered Export All count/download APIs and CSV/XLSX generation, plus the frontend filter and download flow.
- Added authenticated, owner-scoped campaign drafts and templates, bounded CSV/XLSX and canonical-business recipient imports, plain-text personalization previews, and suppression handling.
- Kept outbound campaign launch fail-closed; no email provider was configured and no message was sent.
- Added migration `b7e6a9140c32_add_email_campaign_foundation.py`, dependent on `4a8c2d1e5f60`. Verified the migration graph and generated SQL offline only; it has not been applied to any database.
- Updated project documentation to reflect the verified implementation and draft-only campaign boundary.

### Verification

- Backend: 2,475 tests passed; 90% statement coverage (8,088 statements, 834 missed).
- Frontend: 37 tests passed; ESLint and TypeScript/Vite production build passed.
- `pip check`, Ruff lint, Ruff format check, Alembic single-head/offline SQL checks, and `git diff --check` passed.
- Three non-failing warnings remain: an unrecognized pytest asyncio configuration option, an OpenTelemetry deprecation, and a Starlette/httpx deprecation.
- No production database was contacted. No commit, push, deployment, or email sending was performed.

## 28 December 2026 — ECTAA Directory Parser

### Findings and Changes

- ECTAA was missing from the built-in adapter allowlist. `DirectoryRequest` rejects unsupported URLs before the worker claim transaction commits, matching the reported `ValueError` and queued status.
- Added ECTAA as a built-in exact-URL adapter, preserving the existing admission policy for arbitrary directories and avoiding a global generic-directory opt-in.
- Reworked parsing around named `<strong>` member markers and document order because malformed nested paragraph markup caused country headings and later contact text to be folded into names.
- Added malformed-markup regression coverage for split member names and separate emails, phones and websites.

### Verification

- Full backend suite: 2,484 passed; 90% statement coverage (8,245 statements, 855 missed).
- `pip check`, repository-wide Ruff lint, and Ruff format checks passed.
- One existing Starlette/httpx `TestClient` deprecation warning remains.
- Two bounded live GETs through the existing secure transport found 33 unique association names and 33 contact-bearing candidates, with no country/contact text in names.
- No production database was contacted and no queued worker job was retried.

### Git Checkpoint

- Commit: `101d7ba` (`Add ECTAA directory adapter`)
- Follow-up documentation commit: `2d88fbc`
- Both commits were pushed to `origin/main`; Business Lead Intelligence CI and Frontend/Container CI passed. Deployment was not independently confirmed.

## 28 December 2026 — Directory Admission Failure Recovery

### Findings and Changes

- An unapproved directory URL raised during claim construction; the claim transaction rolled back, leaving the job queued and causing the poller to stop when settlement found no terminal job.
- Added typed request-validation errors. Known invalid or unapproved directory jobs now receive a safe failure code and terminal `failed` status before any network request, and the guarded poller can continue to the next queued job.
- Unexpected errors and invalid worker configuration remain fail-closed rather than being misclassified as bad individual jobs.
- Did not add a dedicated Adventure Travel adapter: the public page returned a search interface and indicates some member filters require login. No access restriction was bypassed.
- Did not inspect `.env`, contact the application database, or retry the reported production job.

### Verification

- Backend: 2,487 passed; 90% statement coverage (8,277 statements, 858 missed).
- `pip check`, repository-wide Ruff lint and Ruff format checks passed.
- Focused worker/admission regression tests: 67 passed.
- One existing Starlette/httpx `TestClient` deprecation warning remains.

## 28 December 2026 — Email Campaign Enhancements and SMTP Delivery

### Completed Work

- Added Alembic revision `f3a1c8e2d904` (dependent on `e14f7b26c9a1`) adding nullable `sender_name`, `sender_email`, `reply_to_email` columns on `email_campaigns` and `address`, `category`, `phone` columns on `email_campaign_recipients`. Verified single-head graph, offline SQL, and applied to the configured database.
- Updated spreadsheet import (`imports.py`) to accept `Email`/`Emails` and common aliases, safely ignore extra columns (such as app export columns), fall back to email domain if business name is absent, and split multiple emails in the same cell (`;`, `,`, newlines, tabs, `|`) into separate recipient rows.
- Added stdlib TLS SMTP sender (`sender.py`) that sends one individual message per recipient (never exposing other businesses in CC/BCC), sanitizes headers against CRLF injection, supports `SMTP_ALLOWED_SENDERS`, isolates per-recipient failures, and keeps outbound delivery fail-closed (`503`) unless `BLI_EMAIL_SENDING_ENABLED=1` and `SMTP_HOST` are configured.
- Enhanced template placeholders with `{location}`, `{email}`, `{address}`, `{category}`, and `{phone}` alongside the original five fields, with strict allowlist validation.
- Added API endpoints for config (`GET /config`), sender details (`PATCH /{id}/sender`), manual recipient add (`POST /{id}/recipients` with multi-email splitting), recipient removal (`DELETE /{id}/recipients/{rid}`), draft deletion (`DELETE /{id}`), and test sending (`POST /{id}/test-send`). Updated `POST /{id}/launch` to send individually when SMTP is enabled and remain fail-closed when disabled.
- Redesigned `EmailCampaigns.tsx`: removed the stored-businesses selection table, added tabbed Excel/CSV import + manual email entry, sender fields, clickable placeholder chips with live preview, status counts, recipient removal, test email sending, and campaign deletion. Updated `.env.example` with commented SMTP variables (no credentials committed).

### Verification

- Alembic migrated the configured database from `e14f7b26c9a1` to `f3a1c8e2d904 (head)`.
- Full backend suite: 2,508 passed; 89% statement coverage (8,844 statements, 1,003 missed); 3 existing warnings (`asyncio_default_fixture_loop_scope`, OpenTelemetry deprecation, Starlette/httpx `TestClient` deprecation).
- Full frontend suite: 11 test files, 39 passed; `eslint .` and `tsc -b && vite build` passed.
- `pip check`, repository-wide Ruff lint (`All checks passed!`), and Ruff format check (`283 files already formatted`) passed.
- No real emails were sent and `.env` was not modified.
