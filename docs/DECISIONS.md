
# Business Lead Intelligence — Architectural Decisions

Last updated: 26 November 2026

## Decision Status

- Accepted: Approved architectural direction.
- Proposed: Requires further review.
- Deferred: Intentionally postponed.
- Superseded: Replaced by a later decision.

---

## ADR-001: Backend-First Development

Status: Accepted

Decision:
Develop and stabilize the Python backend before building
the frontend and production infrastructure.

Reason:
The discovery pipeline is the core functionality of the
application. Building the frontend prematurely would
increase coupling and unnecessary rework.

Consequences:
- Backend correctness receives priority.
- Frontend development begins after stabilization.
- Core business logic remains independently testable.

## ADR-002: Python as the Core Backend Language

Status: Accepted

Decision:
Use Python for business discovery, scraping, extraction,
normalization, processing, and backend API development.

Reason:
Python provides suitable libraries for HTTP communication,
HTML processing, data validation, testing, and automation.

## ADR-003: Serper as the Initial Search Provider

Status: Accepted

Decision:
Use Serper Places and Resolve APIs for business discovery
and supported redirect resolution.

Reason:
A managed search provider reduces the complexity of
maintaining direct search engine scraping.

Consequences:
- External API costs must be monitored.
- Rate limits must be respected.
- Responses must be validated.
- Provider-specific logic must remain isolated.
- Additional providers may be introduced later.

## ADR-004: HTTP-Based Website Scraping

Status: Superseded by ADR-018

Decision:
Use Requests and BeautifulSoup for initial website
retrieval and HTML processing.

Reason:
HTTP-based scraping is simpler and generally requires
fewer resources than browser automation.

Consequences:
- JavaScript-dependent websites may have incomplete results.
- Browser automation remains an optional improvement.
- External requests require strict security controls.

## ADR-005: Modular Backend Architecture

Status: Accepted

Decision:
Separate search providers, models, mapping, extraction,
scraping, services, exporters, and utilities.

Reason:
Separation of concerns improves maintainability,
testability, and future integration with FastAPI.

## ADR-006: International Business Discovery

Status: Accepted

Decision:
Design the platform for international business discovery
rather than restricting it to Nepal.

Reason:
The company requires international business contacts
and potential partnerships.

Consequences:
- Country context must be configurable.
- Phone normalization must support international regions.
- Geographic information must not be fabricated.
- Hardcoded geographical assumptions must be reviewed.

## ADR-007: Rule-Based Lead Scoring

Status: Accepted

Decision:
Use deterministic rules for the initial lead scoring system.

Reason:
Rule-based scoring is transparent, inexpensive,
testable, and sufficient for the initial requirements.

Consequences:
- Scores represent information completeness.
- Scores do not independently verify business legitimacy.
- Machine learning is not required for initial deployment.

## ADR-008: Excel and CSV Export

Status: Accepted

Decision:
Support Excel and CSV as the initial export formats.

Reason:
Both formats are suitable for company workflows and
further business data processing.

Consequences:
- Export fields should remain consistent.
- International characters must be supported.
- Formula injection protection is mandatory.

## ADR-009: Automated Testing and Continuous Integration

Status: Accepted

Decision:
Use pytest, Ruff, and GitHub Actions for automated
development verification.

Reason:
Automated verification reduces regressions and improves
confidence in implementation changes.

Consequences:
- External services must be mocked in ordinary tests.
- Tests must not consume paid API credits.
- Code changes require appropriate verification.
- Failed CI checks must be investigated.

## ADR-010: FastAPI for the Application API

Status: Accepted — Implementation Pending

Decision:
Use FastAPI to expose application functionality through
a structured HTTP API.

Reason:
FastAPI supports Python type hints, request validation,
dependency injection, and automatic API documentation.

Consequences:
- Existing business logic must remain reusable.
- API handlers must not directly perform long-running
  scraping operations.

## ADR-011: React for the Frontend

Status: Accepted — Implementation Pending

Decision:
Use React for the employee-facing web application.

Reason:
React supports reusable interface components and
integration with a separate backend API.

Consequences:
- Core business logic remains in Python.
- Frontend implementation follows backend stabilization.
- The initial interface should remain simple.

## ADR-012: Persistent Relational Database

Status: Accepted — Technology Selection Pending

Decision:
Store businesses, contacts, search history, users,
and processing jobs in a relational database.

Reason:
The application requires persistent records,
relationships, filtering, and data consistency.

Consequences:
- Database migrations will be required.
- Uniqueness constraints must be designed carefully.
- Database transactions must preserve consistency.

The database engine and access strategy remain undecided.

## ADR-013: Background Job Processing

Status: Accepted — Technology Selection Pending

Decision:
Execute long-running business discovery operations
through background jobs.

Reason:
Search and website extraction operations may take longer
than an ordinary HTTP request should remain open.

Consequences:
- Jobs require persistent status and progress information.
- Worker failures must be handled.
- Shared API rate limits must be enforced.
- Queue technology remains undecided.

## ADR-014: Controlled Concurrency

Status: Deferred

Decision:
Postpone concurrent website extraction until the
sequential backend is sufficiently stable.

Reason:
Concurrency introduces additional resource management,
rate limiting, synchronization, and testing complexity.

Revisit when:
- Backend stabilization is complete.
- Performance bottlenecks have been measured.
- Appropriate concurrency limits have been designed.

## ADR-015: Playwright Browser Automation

Status: Deferred

Decision:
Do not introduce Playwright during initial backend
stabilization.

Reason:
Browser automation increases memory consumption,
execution complexity, deployment requirements,
and network security concerns.

Revisit when:
- HTTP-based extraction limitations have been measured.
- Browser automation provides a justified improvement.
- Appropriate security controls can be implemented.

## ADR-016: Duplicate Search Detection

Status: Accepted — Implementation Pending

Decision:
Store normalized search identities based on country,
city, and business query.

Reason:
Repeated searches may consume unnecessary API credits
and duplicate existing business data.

Consequences:
- Users must be informed about existing results.
- Explicit re-fetching must remain available.
- Requested result limits and previous job outcomes
  must be considered when reusing results.

## ADR-017: Repository as the Source of Truth

Status: Accepted

Decision:
Maintain project requirements, engineering instructions,
architecture, roadmap, status, and decisions in Git.

Reason:
Development must remain recoverable without relying
exclusively on AI conversation history.

Consequences:
- Documentation must reflect verified implementation.
- Significant decisions must be recorded.
- Outdated documentation must be corrected.

---

## ADR-018: Secure HTTPX Website Transport

Status: Implemented and locally verified

Requests remains the Serper client; HTTPX/httpcore with connection-time IP validation handles website retrieval. Reject unsafe destinations, HTTPS downgrades, unsupported content and oversized responses. Production network isolation remains required.

## ADR-019: Conservative Website Acquisition

Status: Implemented and locally verified; live recovery effectiveness unproven

Preserve accepted Places/Resolve URLs. Optional organic fallback is disabled by default, bounded by logical searches, and requires homepage name and matching phone evidence with one distinct matching website. Track acquisition outcomes and reported credits; do not interpret them as exact billing or ownership proof.

## ADR-020: Persistent Storage Direction

Status: Proposed for Phase 4 design review

Use PostgreSQL as the planned relational engine; evaluate SQLAlchemy and Alembic before implementation. Preserve provider identity, search associations, historical contacts, website evidence and freshness. Do not overwrite known values with missing observations. Keep search and actual geography separate.

## ADR-021: Country-wide Exports and Shared Lead Groups

Status: Implemented on feature branch; migration not applied

Country-wide requested-location exports join canonical business IDs through completed or partial business-search executions, filter by `SearchQueryRecord.country_code`, and do not include website-directory discoveries. Existing city exports remain unchanged.

Lead groups are normalized shared workspace resources. `lead_groups` stores name metadata and creator attribution; `lead_group_memberships` provides a unique foreign-key association to canonical businesses. Membership changes are bounded, transactional and constrained by PostgreSQL uniqueness and cascading foreign keys.

## ADR-022: Email Campaign Drafts Without Delivery

Status: Implemented locally; outbound delivery deferred

Decision:
Support authenticated user-owned campaign drafts, reusable plain-text
templates, bounded CSV/XLSX recipient imports, personalization previews,
and workspace-wide suppressions. Keep outbound delivery hard-disabled.

Reason:
Draft preparation is useful, but sending requires separate legal/privacy,
sender identity, provider, unsubscribe, operational, and security review.

Consequences:
- Imports are limited to 5 MiB and 1,000 data rows and never change canonical
  business records. Employees may separately snapshot existing canonical
  business email contacts into a campaign; business/contact records remain
  unchanged.
- Email syntax is checked offline; it does not establish ownership,
  deliverability, or lawful use.
- Suppressions are global to the workspace and applied during import.
- Launch API calls fail closed. No provider credentials or sending worker are
  configured.
- The campaign schema is a new local Alembic revision. It has not been applied
  to production and must not be presented as deployed.

## Pending Technical Decisions

The following require further evaluation:

- Database engine
- ORM and migration tooling
- Background job queue
- Authentication mechanism
- Session management
- Hosting provider
- Deployment infrastructure
- Containerization strategy
- International address normalization
- Business branch identity
- Concurrency limits
- Logging and monitoring infrastructure
- Data retention policy
- API consumption budgets

Do not treat pending decisions as approved technologies.

## Decision Maintenance

When introducing a significant architectural decision,
record:

- Decision identifier
- Title
- Status
- Context
- Decision
- Reason
- Consequences

Do not silently replace accepted decisions.
Record the replacement and mark the previous
decision as superseded where appropriate.
