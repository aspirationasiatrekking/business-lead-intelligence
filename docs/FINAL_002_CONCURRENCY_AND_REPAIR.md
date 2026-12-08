# FINAL-002: opt-in directory concurrency and controlled geography repair

Baseline: d191ca039a42b959d31a5f6a44000332547dd71d.

## Directory worker

The local worker now accepts `--directory-workers` (1–5, default 1).
`--contact-workers` still controls Business Search only. Each directory thread
has an independent Serper-denial guard, including scoring; directory listing
access is guarded too. Extraction still uses existing secure network transport.
The previous initial-host serialization remains (not a global domain request
rate limit). Completed results are reported on the worker thread and reordered
by original candidate index before persistence. A failed progress callback
stops submission of new candidates. Already running calls may finish and are
not forcibly interrupted; no result is returned or saved after that failure.
Only the existing guarded worker thread performs database progress writes.
Start with 2 directory workers in development and inspect the results before
raising the limit. No performance gain is claimed without a live benchmark.

```powershell
python -m scripts.run_worker --poll --contact-workers 5 --directory-workers 2
```

## Controlled repair (development only)

The repair command is dry-run by default and selects one eligible canonical
record by UUID and directory URL. It will not change country, address, contacts,
identity or job history. It refuses an unknown country, conflicting geography,
unsupported postal address and conflicting valid locality/subdivision. The
preview token includes the current record values, evidence and update time.
It is a stale-state check, not authentication or authorization. Applying takes
the worker lock and canonical transaction write lock, checks for running jobs,
locks the selected row, recomputes the preview and compares the token. It uses
restricted application credentials. The changed city/state source claims are
removed from the field map rather than falsely attributed to the corrected
values. Save the preview and result externally for an audit trail. Other source
records and contact evidence are retained. No migration is needed. Historical
job snapshots are not rewritten; canonical exports reflect the correction.

Only use an isolated development database. The --development flag is an
operator declaration; the script cannot prove that a connection is nonproduction.
Stop API and workers, confirm the target database, and back up before applying.
The command rejects BLI_ENV=production. Never set it to development just to
bypass this guard on a production database.

```powershell
python -m scripts.review_directory_quality --development
python -m scripts.repair_directory_geography --development --business-id <UUID>
```

Review and save the JSON preview first. If approved, use the matching token:

```powershell
python -m scripts.repair_directory_geography --development --business-id <UUID> --apply-token <TOKEN> --confirm-workers-stopped
```

The smoke verifier now checks an approved synthetic city/state repair and
rolls back the entire test transaction. It does not change a real existing
business. Run existing CATO and synthetic registered-directory checks before
using the CLI. A real second directory, production deployment, and live
concurrent extraction still require verification. The registry and CATO-only
default from FINAL-001 remain unchanged. Do not push until release gates pass.
