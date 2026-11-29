# Backend handoff checkpoint — Day 6

Baseline: `fa514e0` (27 November 2026); GitHub CI reported 1,896 tests and
97% statement coverage. Live authenticated job: 3 businesses, 0 processing
failures, 1 reported Serper credit. These are previous results, not verification
of this patch. The 27 November geographic preview proposed two safe fills.

## Changes under verification

- Geographic backfill previews by job UUID; apply fills only missing fields,
  skips conflicts, uses the canonical business writer lock and refreshes scores.
- Guarded worker CLI reserves each attempted Serper request before sending,
  including retries. Reservations are committed in `search_jobs.search_metrics`
  under a PostgreSQL advisory transaction lock and preserved after completion.
- Defaults: 30 attempts/job, 100 attempts/UTC day. Override via
  `BLI_SERPER_ATTEMPTS_PER_JOB` and `BLI_SERPER_ATTEMPTS_PER_DAY` in `.env` or
  environment. Configure conservatively with the administrator's approval.
- Reservations count attempts, not billable credits. They are deliberately not
  refunded. Provider-reported credits remain a separate metric. Historical
  requests, standalone CLI `main.py`, and other API-key consumers are not counted.
  Use only `scripts.run_worker` for the managed application. Do not run older
  worker versions concurrently. All managed workers must use identical budgets.
- A running job blocks subsequent managed-worker execution. Stop all workers,
  inspect the job and provider usage, then explicitly recover it as failed.
  Recovery never replays paid work. A queued job can be cancelled by UUID.
- Worker connection checks are fail-closed before each provider attempt and
  before result saving. There is still a race between a successful connection
  check and network I/O; a single managed worker and operator-confirmed recovery
  are mandatory. This is not distributed exactly-once execution.
- Job credit fields are null for employees; admins retain the previous integers.

## Local verification gate before React

1. Apply patch and run Ruff, full pytest, pip check, Alembic check, pip-audit and
   Gitleaks. Existing schema remains unchanged.
2. Stop API and workers. Preview geographic backfill, apply after review, preview
   again; expect zero further proposals for the same data.
3. Cancel the old unattributed queued job if still queued. Do not automatically
   process it. For a running job, stop all workers before operator recovery.
4. Start local API with explicit loopback dev configuration. Run
   `python -m scripts.verify_live_exports --country NP --city Kathmandu`.
5. Review a real completed job, optionally submit one explicitly approved small
   refetch and verify canonical IDs and contact provenance before and after.
   Search provider results can change; new businesses need not be duplicates.
6. Verify credit reservation data for that job and confirm no automatic retry
   after interrupted-job recovery. Repeat authentication smoke checks if changed.
7. Commit reviewed changes and verify green CI. Synchronize permanent project
   documentation, including README, ROADMAP, ARCHITECTURE, PROJECT_STATUS,
   BACKEND_AUDIT, DECISIONS and DEVELOPMENT_LOG.

## Frontend contract (development only)

Same-origin API proxy, HTTP-only cookies, `X-BLI-CSRF: 1` for mutations, no
browser token storage, forced password-change flow, shared job history and
nullable credit fields. Poll job status with bounded intervals and stop at
terminal states. No percentage progress until backend exposes measured progress.
Use countries, locations, exports and existing admin routes. Never render
untrusted business values as HTML. Keep backend bound to loopback.

## Production release blockers retained

- Company approval of public repository visibility; restrict repository if needed.
- Shared/infrastructure login throttling, HTTPS and trusted proxy configuration,
  bounded request bodies and export concurrency, audit logging, secret rotation,
  backup/restore verification, network isolation and dependency update process.
- Reliable operational supervision, interrupted-job and concurrent transaction
  integration tests, hard provider-account quotas, monitoring and recovery runbook.
- Worker request reservation ledger is not a monetary cap or protection against
  external callers using the same key; use provider-side quotas where available.
- Live international extraction, employee acceptance, load tests and final
  security review. Do not expose development API or use production credentials.

This checkpoint does not certify production readiness. No live changes or paid
requests are performed by the patch itself.
