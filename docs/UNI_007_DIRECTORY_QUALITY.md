# UNI-007: conservative directory quality correction

Reject decorative generic labels, look past nested link wrappers for a member
heading, and deduplicate equal names on the same normalized host within a job.
Different names sharing a host remain separate to avoid collapsing branches or
brands. Domain-only names remain fallback observations, not verified identities.

Directory exports intentionally accumulate canonical results across completed and
partial jobs, so a five-result job does not imply a five-row directory export.
Existing records are not modified by this patch. Review them using the existing
read-only audit, now accepting a directory URL. Shared host groups and missing
addresses are review signals, not automatic merge or deletion instructions.

Run with restricted development credentials and confirm the database target:

    python -m scripts.review_directory_quality --development --directory-url https://natta.org.np/members/ --limit 1000

The audit is bounded and reports truncation. Off-host email domains are flagged
rather than deleted; missing addresses must not be fabricated. Historical repair
requires reviewed business identities and a separate transactional change.
