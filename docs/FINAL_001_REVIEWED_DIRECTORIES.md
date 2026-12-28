# FINAL-001: reviewed static directories (release candidate)

Baseline: e2e9be5902280035db8d3e7ef2bd0ae3f6a126e2.

## Behavior

The CATO adapter and its fixed POST endpoint are unchanged. ECTAA's exact
`https://www.ectaa.org/en/full-members` URL has a dedicated parser for its
named association and contact blocks. Other static HTML sources require
operator review and configuration through `BLI_HTML_DIRECTORIES` (JSON object,
at most 20 exact HTTPS URLs mapped to simple member-anchor CSS selectors). The
API reads its process environment; the worker reads the root `.env` unless
overridden by its process environment. Default `{}` disables custom HTML
sources; the built-in CATO and ECTAA adapters remain available. The existing
`BLI_DIRECTORY_ENABLED` admission flag remains.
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

The ECTAA parser and registry tests pass locally, including malformed paragraph
markup, split association names and contact separation. A bounded live GET
through the secure transport returned 33 unique named associations with
contact evidence. This verifies extraction against the current public listing;
it does not verify production worker configuration, database persistence or
deployment. The full backend suite, dependency check and Ruff checks pass
locally; repository CI and rollout coordination remain required before release.
Since pushing to main triggers Render redeployment, coordinate production
rollout before pushing.
