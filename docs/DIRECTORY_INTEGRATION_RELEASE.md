# DIR-005-FINAL — integration release candidate

Status: implementation drafted; not production approved. No new migration.
Requires existing migration c54e7b8f1d02 and the DIR-005D persistence baseline.

- The existing requested-location search/export contract remains available.
- Website Directory supports the built-in CATO and ECTAA adapters and
  operator-reviewed static HTML sources. The ECTAA adapter is restricted to
  `https://www.ectaa.org/en/full-members`; all directory job submission routes
  require the existing authenticated user and CSRF policy.
- Directory submissions default to disabled; the API process must explicitly
  receive `BLI_DIRECTORY_ENABLED=1` to enable them. The frontend checks that
  capability before enabling the form. Stop old workers before enabling.
- The guarded worker dispatches by discovery type, uses the existing singleton
  lock and owner eligibility check, and processes directory contacts sequentially.
  It rejects Serper requests in the directory execution context and rejects
  nonzero provider accounting at persistence. Existing search budget rules remain.
- Actual-location exports use canonical stored geography, not inferred directory
  nationality. Unknown country is the Others bucket. Known country with null city
  is Unknown city. City grouping uses the exact stored city value. Directory
  export selects distinct canonical IDs from completed/partial directory jobs.
- The directory-specific identity safeguard keeps different names on a shared
  domain separate when address evidence is missing. It does not resolve all
  ambiguous branch identities. Existing previously merged records are not split.

## Development release gates

Stop all workers. Use an isolated development database with no CATO history.
Do not run the database verification against production. Back up development
configuration and verify the database target before any migration.

```powershell
python -m pip check
python -m ruff check .
python -m ruff format --check .
python -m pytest --cov=src/lead_intelligence --cov-report=term-missing
python -m alembic upgrade head
python -m alembic check
python -m scripts.verify_database_pipeline --development
python -m scripts.verify_directory_repository --development
python -m scripts.verify_directory_integration --development --confirm-workers-stopped
```

The integration smoke uses synthetic records in an outer rollback transaction,
with real PostgreSQL locks and mocked discovery; no live directory or Serper request.
The script checks both dispatch modes, credit denial, directory CSV/XLSX, legacy
requested-location export, user eligibility and rollback cleanup. It is not a
replacement for real browser testing or network integration tests.

```powershell
cd frontend
npm ci
npm run lint
npm test
npm run build
cd ..
```

After all checks pass, on development only, set the environment variable in
 the API launch shell (`$env:BLI_DIRECTORY_ENABLED = "1"`), start the updated
API and updated guarded worker. Test duplicate confirmation, CATO and ECTAA with
a limit of 5, progress, results, Others, directory downloads, existing
requested-location exports and employee/admin authorization. Existing search
tests must not use paid Serper requests; any intentional live search needs
separate approval.
Keep production flag disabled until review, CI and deployment sign-off.

Sandbox evidence: the existing directory schema/repository tests passed (25).
Full Python test collection was blocked by missing dependencies. Ruff and the
frontend dependency tree were not available in the sandbox. PostgreSQL and live
browser checks have not been run. Do not treat this draft as a verified release.
