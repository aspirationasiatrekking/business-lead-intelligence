# FINAL-001: reviewed static directories (release candidate)

Baseline: e2e9be5902280035db8d3e7ef2bd0ae3f6a126e2.

## Behavior

The CATO adapter and its fixed POST endpoint are unchanged. The API and worker
can also use an operator-reviewed static HTML page. Configuration is shared
through `BLI_HTML_DIRECTORIES` (JSON object, at most 20 exact HTTPS URLs mapped
to simple member-anchor CSS selectors). The API reads its process environment;
the worker reads the root `.env` unless overridden by its process environment.
Default `{}` means CATO only. The existing `BLI_DIRECTORY_ENABLED` admission
flag remains.
No new database migrations or dependencies are needed.

Example for automated verification only (reserved example domain, not live):

```powershell
$env:BLI_HTML_DIRECTORIES = '{"https://association.example.org/members":"div.members a.member"}'
python -m scripts.verify_directory_integration --development --confirm-workers-stopped --directory-url https://association.example.org/members
Remove-Item Env:BLI_HTML_DIRECTORIES
```

The smoke script simulates extraction; it does not fetch the example URL or
consume Serper credits. It rolls back changes and compares existing exports.
Run CATO's original smoke check as well. Never run development checks on the
production database.

## Operational policy

Before adding an actual URL, check the site's permissions and terms, confirm
that its static HTML contains named business links pointing directly to
business websites, and review the selector against the actual markup. Do not
register arbitrary sites, profile links, sponsor lists, or private endpoints.

Configure the identical registry on Render and the office worker before
accepting new directory jobs. Keep the worker stopped while changing the
registry and keep admission disabled until the new configuration and worker
are verified. Do not remove registered URLs with existing history: export and
identity validation currently depend on the registry. Retiring a source while
retaining historical export access is a future improvement. A configuration
mismatch can block a queued job before network access; operator review is
required. Do not configure the reserved example URL in production.

The HTML adapter performs one bounded GET through existing DNS/IP-pinned
transport, rejects redirects, unexpected content, oversized bodies, explicit
`rel=next` pagination, and empty extracted listings. It accepts UTF-8 HTML
only, with identity or gzip encoding, at most 2 MiB wire and decoded content.
It does not execute JavaScript or fetch profiles or additional listing pages.
Counts describe at most 100 selected candidate links, not the full site census.
The selected anchor text and target are candidate identity evidence, not proof
of business ownership. No new real-world directory has been validated yet.

Directory exports group registered URLs and order same-host/subdomain emails
first, retaining other emails and all original contact evidence. Ranking is a
heuristic, not a verified ownership classification; no stored data or scoring
policy is changed. This does not repair incorrect historical geography.

## Verification status

The pure registry and contact ranking tests passed locally in the authoring
environment. Mocked HTML and existing CATO tests could not collect because
required dependencies were absent. Full Ruff, regression, frontend, database
and live second-source tests are required before deployment. Test configuration
must be removed after the synthetic checks. Since pushing to main triggers
Render redeployment, do not push until all local checks pass and production
rollout is coordinated. Keep CATO as the only live source until a second real
source has been reviewed and tested in development.
