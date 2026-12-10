# GEN-009: directory request reliability and truthful diagnostics

## Scope

Prepared against GEN-008. Generic static-directory discovery only, plus
aggregate diagnostics propagation through existing directory job metadata.
No database migration, frontend change, new dependency, Serper call, browser
execution, proxy, concurrency increase or security-policy bypass is introduced.
Only run jobs on directories whose owner permits the intended automated
commercial collection and use. Public HTML is not itself permission.

## Findings from the audit

* The previous optional-fetch callback returned `None` for every remaining URL
  after a terminal network stop. The parser counted those calls as attempted
  profiles and could report a false profile-limit warning.
* The previous adapter did not retry connect/read timeouts and used fixed per-I/O
  timeouts even when the cooperative job deadline was nearly exhausted.
* Optional failures were logged as class names, hiding safe HTTP status details.
* A name and internal profile link alone are not enough to admit a canonical
  lead. Retaining these as confirmed businesses would weaken evidence quality.
* Broad profile fallback scopes could include related businesses outside the
  matched record. The stricter fallback may return fewer rows on ambiguous pages.

## Request policy

* Existing bounds: 20 listing pages, 100 distinct profile fetch operations,
  100 admissible results, cooperative 120-second generic download budget,
  bounded wire/decoded sizes, at least 0.5 seconds between GET starts.
* Retry only a `ConnectTimeout` or `ReadTimeout`: at most one additional GET for
  that URL, at most three additional GETs across the job. Wait one second and
  recheck the shared budget. No retry of TLS errors, redirects, unsafe addresses,
  unsupported responses, access denial or verification challenges.
* Clamp connect/read/write/pool timeouts to remaining budget. HTTPX timeouts
  bound individual operations; this is not an absolute wall-clock guarantee.
  DNS resolution and parsing can exceed the cooperative deadline.
* Stop all directory requests on access-denied codes, HTTP 429, HTTP 503,
  5xx responses with Retry-After, explicit `cf-mitigated: challenge`, recognized
  HTML verification pages, unsafe destinations, or an exhausted deadline.
  Never retry or bypass such a response. Do not follow redirects.
* A nonterminal optional HTTP or network failure does not erase already admitted
  candidates. Name-only profile links remain diagnostic counts, not persisted
  canonical leads. Address/contact-bearing listing records retain their original
  evidence when optional profile enrichment fails.

## Diagnostics

Generic previews expose `diagnostics`:

* `listing_pages_fetched`: downloaded listing pages, not necessarily unique.
* `profile_links_queued`: distinct links queued by bounded discovery, not site total.
* `profiles_attempted`: distinct profile operations started (not HTTP retry count).
* `profiles_unavailable`: no usable response or a detected HTML challenge.
* `profiles_unmatched`: retrieved profile without sufficient matching evidence.
* `profiles_resolved`: profile returned a matching admissible candidate; may be
  deduplicated later or correspond to a previously admitted listing record.
* `profiles_not_attempted`: queued links not attempted, including intentional
  stopping once enough candidates were obtained or optional enrichment skipped.
* `http_requests_attempted`, `retry_requests`, `request_failures`: counts of
  HTTP attempts and classified failures, including recovered transient failures.

Counts do not imply site-wide coverage. Existing `total_count` / `parsed_count`
remain the admitted-result count for generic directories; CATO and reviewed
selector adapter output is unchanged. A failed optional operation generates a
warning, which existing persistence marks as partial. Only aggregate diagnostic
counts are stored under existing JSON job metrics `directory_diagnostics`; no raw
response, token, email, phone or URL is added to diagnostic logs. If no candidates
are returned, safe failure details are included in the CLI/worker error; the
existing database failure message remains generic.

## Verification gate

1. Run Ruff format/lint, compile, focused tests and the full test suite using the
   development database. Include `tests/test_generic_directory_reliability.py`,
   `tests/test_live_directory.py`, `tests/test_generic_directory_profiles.py`,
   `tests/test_generic_directory_profile_only.py`, `tests/test_generic_directory_enrichment.py`,
   `tests/test_generic_directory_pagination.py`, `tests/test_directory_pagination_policy.py`,
   `tests/test_directory_pipeline.py`, `tests/test_directory_persistence.py`, and
   `tests/test_secure_transport.py`.
2. Verify a small permitted live directory, then an explicitly permitted
   profile-only or multipage directory. Review diagnostics and evidence URLs.
3. Verify directory job warnings, partial status, export, and zero Serper credit
   usage through development API/worker/frontend. Re-run production smoke checks
   after successful CI and deployment. Never claim 100% extraction coverage.

## References

- HTTPX timeouts: https://www.python-httpx.org/advanced/timeouts/
- HTTPX transports: https://www.python-httpx.org/advanced/transports/
- RFC 9110 (HTTP semantics): https://www.rfc-editor.org/rfc/rfc9110.html
- Cloudflare challenge response detection:
  https://developers.cloudflare.com/cloudflare-challenges/challenge-types/challenge-pages/detect-response/
- OWASP SSRF prevention:
  https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html
