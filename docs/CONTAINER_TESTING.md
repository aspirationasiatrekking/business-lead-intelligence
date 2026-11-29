# Container testing checkpoint

The Dockerfile uses Node 24 to compile the locked frontend dependencies,
then Python 3.13 for the runtime. The existing Python CI remains unchanged;
the additional workflow checks the frontend and builds and imports the image
without database credentials or network access at runtime. This is not an
end-to-end test and does not run the worker against real jobs.

Local no-credential checks (Docker-capable computer):

    docker build -t bli:local .
    docker run --rm --network none -e BLI_AUTH_ORIGIN=https://bli.example.invalid bli:local python -c "from src.lead_intelligence.api.app import app; print(app.title)"
    docker run --rm --network none bli:local python -m scripts.run_worker --help

Compose is optional. For local database-connected smoke checks, use separate
untracked runtime env files (.env.container-web and .env.container-worker),
a trusted CA file readable by UID 10001 and BLI_DB_CA_FILE pointing to it.
Use only restricted runtime database credentials; do not put migration
credentials or the Serper key in the web env file. Verify these files are
ignored by Git before creating them. Prefer a dedicated test database.
Set BLI_AUTH_ORIGIN to an explicit HTTPS origin in the web env file. Compose
publishes plain HTTP on loopback for health/readiness and static file checks;
secure-cookie login cannot be tested over this HTTP URL. Do not disable HTTPS
security to work around that restriction. Proxy trust and public TLS are
separate deployment tasks.

The worker profile is disabled by default. Enabling it with
`docker compose --profile worker up` executes eligible queued jobs and may
consume paid Serper credits. Do not use it until the queue and budgets are
reviewed. Never run it concurrently with the existing office worker.

Image base tags are version-family tags, not immutable digests. Transitive
Python dependency locking, image vulnerability scanning, graceful worker
shutdown, cloud proxy trust, backup/restore and production E2E checks remain
release gates. Do not deploy this image as a public authenticated service yet.
