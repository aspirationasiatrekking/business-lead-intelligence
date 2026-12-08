# DIR-006A — Website geography (release candidate)

Directory contact discovery opts into extracting JSON-LD PostalAddress evidence
from the existing validated homepage. Exact organization names and one unique
address are required. Country and locality must be explicitly present; missing,
conflicting and ambiguous evidence is left unknown. No additional HTTP requests,
Serper calls, migrations or dependencies are introduced. Existing Business Search
behavior is unchanged. Street address is not synthesized because it participates
in canonical identity. Website evidence is self-reported, not independent proof.

This is deliberately not a global address parser, geocoder or database backfill.
Sites without usable structured data remain under Others. Re-fetch a small
CATO sample and review source evidence and canonical counts before rollout.

Pending release gates: full Python suite, Ruff, PostgreSQL integration, live
sample validation and CI. Broader directory adapters, generic discovery, contact
quality and concurrency remain separate subsequent tasks.
