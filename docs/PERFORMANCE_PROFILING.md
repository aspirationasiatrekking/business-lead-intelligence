# Job performance profiling

No schema migration or new paid request is needed for instrumentation. New jobs
store aggregate metrics in `search_metrics.performance`. Old jobs have no
profile. Run the following read-only query in Supabase SQL Editor:

```sql
SELECT id, status, duration_seconds, stop_reason, reported_credits,
       search_metrics->'performance' AS performance
FROM lead_intelligence.search_jobs
ORDER BY created_at DESC LIMIT 5;
```

The `seconds` map contains monotonic elapsed durations. `discovery_wall` includes
provider calls, resolution, mapping/geography, search deduplication and their
other overhead. `serper_*_logical` includes retry waits, rate limiting and request
reservation; it is not pure provider network latency. `mapping_and_geography`
combines those two operations. `contact_phase_wall_seconds` measures the concurrent
phase including progress callbacks. `contact_work`, `scoring_work` and
`website_fetch_logical` are summed elapsed durations across tasks, so they can
exceed wall time and overlap. `progress_callback` includes callback work even
when a write is skipped. `website_fetch_failures` counts final failed logical
page fetches, not unique businesses or intermediate retry attempts.

`save_before_finalization_seconds` includes persistence and flushes before final
job metadata and commit. SQL counts measure cursor executions (executemany is
one execution); SQL elapsed includes client-side wait and excludes ORM result
processing. Both exclude final job update and commit. The worker prints total
save wall time including commit separately. Do not add overlapping metrics.
No credentials, SQL text/parameters, URLs or raw response bodies are retained
by this profiler. The existing progress and credit accounting remain unchanged.

Stop the old worker when idle, run all tests and restart the new worker with
`python -m scripts.run_worker --poll --contact-workers 5`. Use an approved single
benchmark job after checking budget and record the terminal save wall time and
SQL query results. Compare quality as well as speed. Detailed per-attempt retry
and independent geography timing are deferred until the aggregate evidence
justifies more instrumentation.
