# Business Lead Intelligence — Project Status

Last updated: 28 December 2026

## 1. Current position

Internal company project for Aspiration Asia Trekking; approximately 3–4 employees initially. Repository: https://github.com/aspirationasiatrekking/business-lead-intelligence. The country-batch implementation is pushed to `main` in commit `d000e77`, and both GitHub workflows passed for that commit. Prior phase checkpoints and open production-readiness gaps remain as recorded below. Not production-ready.

The current tree includes country-wide requested-location exports, shared lead
groups, combined-filter exports, and draft-only email campaign preparation.
The configured database is now at Alembic revision `f3a1c8e2d904`, which adds
optional campaign sender fields (`sender_name`, `sender_email`, `reply_to_email`)
and extra recipient personalization fields (`address`, `category`, `phone`).
Outbound email remains disabled by default unless `BLI_EMAIL_SENDING_ENABLED=1`
and SMTP environment variables are configured; other environments were not checked.

Commit `101d7ba` adds a built-in adapter for the exact public ECTAA full-members
URL. A bounded live fetch parsed 33 unique associations with contact evidence,
and the full backend suite passes with repository-wide Ruff checks. Commits
`101d7ba` and `2d88fbc` are pushed to `origin/main`, and both GitHub workflows
passed. Deployment is not independently confirmed; do not retry queued
production jobs until the updated API and worker are available.

Commit `c0dfa39` adds terminal handling for known invalid or unapproved
directory requests, allowing guarded polling to continue. It is pushed to
`origin/main`; deployment is not independently confirmed. The Adventure Travel
URL is not registered because some member filters require login. No login or
access restriction is bypassed.

Commit `d000e77` adds country-only business searches, a bounded batch
submission API, a migration, and a frontend progress view for the 46-country
list supplied by the manager. The migration was applied to the configured
database after verifying it was at `4a8c2d1e5f60`; the two pending revisions
added campaign schema and country-only search support. No provider searches or
paid requests have been run.

Local verification on 28 December 2026:

- Backend: 2,500 passed; 90% statement coverage (8,325 statements, 859 missed).
- Frontend: 39 tests passed; ESLint and TypeScript/Vite production build passed.
- Ruff lint/format, `pip check`, and `git diff --check` passed.
- Alembic reports one head (`e14f7b26c9a1`); upgrade/downgrade SQL is covered
  offline. `upgrade head` completed on the configured database.
- One existing Starlette/httpx deprecation warning remains. No provider
  searches were run and `.env` was not opened or changed.

## 2. Verified checkpoint

Local verification on 26 November 2026 (Python 3.13.17, Windows):

- 1,173 tests passed in 19.79 seconds; 96% statement coverage (2,012 statements, 80 missed). Coverage excludes main.py and is not branch coverage.
- pip check and Ruff lint passed; 86 Python files formatted; staged and unstaged diff checks clean.
- Both declared-dependency and installed-environment pip-audit scans reported no known vulnerabilities earlier in the session; no dependencies changed in the final acquisition batch.
- Gitleaks: 38 commits / approximately 706,801 bytes of history and 14,197 bytes of staged changes scanned; no leaks, both exit codes 0. .env ignored, untracked and absent from available history.
- Latest acquisition changes: 11 staged files, 337 insertions, 2 deletions, based on 7bc9e25. Final commit and remote CI not yet verified.

## 3. Implemented core

Structured country/city/query/limit input; paginated Serper Places/Resolve with bounded retry and credit tracking; CID and coordinate mapping, conservative geographic enrichment and identity deduplication; secure HTTP website retrieval; contact discovery and provenance; opt-in organic acquisition and diagnostics; scoring policy v2; shared 16-column Excel/CSV schema and per-file atomic exports; reusable pipeline with progress/failure reports; explicit settings and CI configuration.

Country-wide requested-location exports can select an entire requested country or retain city-specific behavior. Shared lead groups use canonical `BusinessRecord` identities with normalized names and unique memberships. The lead-group API and frontend management interface are implemented pending migration verification.

## 4. Live evidence

Initial Kathmandu/London/Denver runs returned and exported 10 businesses each (30 total). Initial website counts 10/3/3, successful extraction 8/1/3. Updated London/Denver runs returned 10 each; website counts 7/5, success 5/5; reported credits 4/6, durations 86.35/74.03 s. Latest London run: 10 direct websites, zero Resolve/organic calls, one reported credit, 50.58 s, success 7, failed 1, no contacts 2; all 10 scored and exported. Repeated logs with identical run ID count as one run. These are changing provider samples, not proof of fallback effectiveness. No further paid testing required for this checkpoint.

## 5. Known limitations

- Provider results vary between repeated searches. Direct/Resolve URLs are candidates, not independent ownership proof. Organic fallback is opt-in and requires homepage name and matching phone; live recovery effectiveness remains unproven. Candidate ranking and contact-page verification need improvement.
- Structured business geography remains incomplete. Search geography is not verified business geography; preserve unknown fields. Persistent reverse geocoding/cache is planned.
- Email syntax and phone validity do not establish ownership, freshness, deliverability or commercial relevance. Scores measure completeness.
- HTTP-only extraction can fail on blocked, compressed, JavaScript-dependent or non-200 responses; no bypass. Contact-page ranking and redundant redirected downloads can be improved.
- SSRF controls are locally tested, not a substitute for production network isolation. DNS/time budgets are cooperative; per-session rate limits are not shared worker limits. Review private httpcore transport integration on upgrades.
- Direct dependencies are pinned, transitive locking and automated recurring security scanning remain pending. Secret scans are not guarantees.
- Atomic export protects individual files, not the Excel/CSV pair as a transaction. Live CSV parity was not independently inspected.
- Persistent identity, historical data merging, bounded job retries, structured operational logging, deployment and backups remain incomplete. The worker now terminalizes interrupted active jobs without replaying them.

## 6. Next tasks

1. Deploy the updated API/frontend and run the worker before use; other
   environments must be migrated to `e14f7b26c9a1`.
2. After deployment and once the worker is running,
   verify a small, low-cap batch before submitting the full country list.
4. Continue remaining tasks in ROADMAP.md. Do not introduce concurrent workers
   or browser automation prematurely.

## 7. Continuation

Read AGENTS.md, this status, ROADMAP.md, BACKEND_AUDIT.md and DEVELOPMENT_LOG.md; inspect Git state and relevant source before starting the next task. Repository evidence overrides conversation memory.
