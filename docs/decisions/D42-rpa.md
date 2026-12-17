# D42 — RPA banking-software integration (Phase 9)

**Date:** 2026-12-17
**Status:** Accepted

## Decision

RPA is split into queueing and processing, and **only live `approved` customer records
are ever processed**. Phase 8 approval never triggers RPA (A5 step 10 is a separate
administrator-controlled step).

- **Queueing** — `POST /api/rpa/sync` (administrator only, audited as `rpa` with counts
  only) scans live approved customers and queues those without an `rpa_logs` row plus
  failed attempts whose retry backoff is due. It never contacts the banking portal.
- **Worker** — `rpa/worker.py` (run from `backend/` so `.env` is loaded) claims a queued
  attempt atomically, re-checks live approval through `get_approved_for_rpa` immediately
  before opening the portal, records success/failure on the attempt row, updates the
  customer's RPA stage in `processing_status` and writes an `rpa` audit entry. A record
  that is missing, soft-deleted or no longer approved fails without a portal call.
- **Retry policy** — `OPENFLOW_RPA_MAX_ATTEMPTS=3` and
  `OPENFLOW_RPA_RETRY_BACKOFF_SECONDS=300`; attempt `n` waits
  `backoff * 2**(n-1)`. Retries append a new attempt row (unique per
  `(customer_id, attempt)`), so history is never edited. Attempts stuck in `running`
  past the lease are failed by `recover_stale` and become retryable.
- **Portal adapter** — `rpa/bank_portal.py` uses Playwright (lazy import, not a backend
  dependency). Selectors/URLs come from a git-ignored JSON profile
  (`rpa/selectors.json`, example committed as `rpa/selectors.example.json`). Portal
  credentials come only from `OPENFLOW_RPA_USERNAME` / `OPENFLOW_RPA_PASSWORD` in the
  worker environment or deployment secret store. Each submit opens a fresh browser
  session because the worker calls the synchronous Playwright API from a thread pool.
- **Failure hygiene** — stored messages contain only the exception class name, never a
  credential, portal URL or customer value. Playwright is optional (`rpa/requirements.txt`)
  and the backend needs none of it.
- **API/UI** — `GET /api/rpa/logs`, `GET /api/rpa/summary` are scoped by owner for a
  General User and full for an administrator; `POST /api/rpa/sync` is admin-only. The
  `/rpa` page shows summaries and attempts; administrators get the sync button.

## Consequences

Live verification against the real banking software remains pending until the portal
URL, selectors, workflow and sandbox credentials are supplied. Until then the adapter
and worker are covered by fake-page and fake-portal tests (`rpa/tests`,
`backend/tests/test_rpa_*.py`).
