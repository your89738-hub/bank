# RPA operations runbook

Phase 9 (D42). The RPA worker enters **approved customer records only** into the
banking portal through Playwright. Queueing, processing and retry are separate steps.

## Architecture recap

- **Queue sync** (`POST /api/rpa/sync`, admin-only, or worker `--sync-only`): scans
  live `approved` customers and queues those without an RPA log, plus failed attempts
  whose retry backoff is due. It never contacts the bank portal. Every sync is audited
  as an `rpa` action with counts only.
- **Worker** (`rpa/worker.py`): claims a queued attempt atomically, re-checks that the
  customer is still live and approved (`get_approved_for_rpa`), submits to the portal,
  records success/failure in `rpa_logs`, updates the customer's `rpa` processing stage
  and writes an `rpa` audit entry.
- **Retry policy**: `OPENFLOW_RPA_MAX_ATTEMPTS` (default 3) and
  `OPENFLOW_RPA_RETRY_BACKOFF_SECONDS` (default 300), doubled per attempt
  (`backoff * 2**(attempt-1)`). A retry appends a new `rpa_logs` row with the next
  `attempt` number; old rows are never edited.
- **Lease recovery**: attempts left in `running` past the lease (default 15 minutes) are
  failed by `recover_stale` and become eligible for retry.
- **No secret leakage**: failure messages in `rpa_logs`/`audit_logs` contain only the
  exception class name.

## Operator access

- **RPA activity** page (`/rpa`) is available to every signed-in user but scoped by the
  backend: a General User sees only their own approved records' attempts; an
  administrator sees all attempts, the summary, and the **Sync approved queue** button.
- Report: **Reports → RPA Success & Failure** (admin only), with Excel/PDF export.
- Monitoring API: `GET /api/rpa/logs`, `GET /api/rpa/summary`,
  `POST /api/rpa/sync` (admin).

## One-time setup

1. Create the selector profile on the worker host:
   `cp rpa/selectors.example.json rpa/selectors.json` (git-ignored) and fill in the real
   portal URLs, selectors and field actions from the banking software vendor/integration
   team. Never commit `selectors.json`. Both `login_url` and `submit_url` must use
   `https://` and must not embed credentials; plain HTTP is refused unless
   `OPENFLOW_RPA_ALLOW_HTTP=1` is set for an isolated test portal only.
2. Install the worker environment separately from the backend:
   `pip install -r rpa/requirements.txt` then `playwright install chromium` (use
   `playwright install --with-deps chromium` on a fresh Linux host).
3. Store portal credentials in the host secret store / service environment as
   `OPENFLOW_RPA_USERNAME` and `OPENFLOW_RPA_PASSWORD`. Do not put them in
   `backend/.env`, shell history or the repository.
4. Ensure the worker host can resolve and reach the banking portal and MongoDB Atlas.
   The backend's `backend/.env` supplies the database connection and retry settings; run
   the worker from `backend/` so that file is loaded.

## Scheduled operation (recommended)

Run queue sync frequently (for example every 5 minutes) with `--sync-only`, and run the
browser worker on a short timer or supervised loop:

```bash
cd /opt/openflow/backend
# Queue sync + stale recovery only; no browser:
../.venv/bin/python ../rpa/worker.py --sync-only --recover-stale
# Process up to 20 due attempts:
OPENFLOW_RPA_USERNAME="$(secret-tool lookup service bank-portal user rpa)" \
OPENFLOW_RPA_PASSWORD="$(secret-tool lookup service bank-portal user rpa)" \
../.venv/bin/python ../rpa/worker.py --recover-stale --limit 20 \
  --selectors ../rpa/selectors.json
```

(Use your organisation's secret injection mechanism — systemd `EnvironmentFile` with
mode 600, Docker/Kubernetes secrets, Vault, etc. — instead of literal commands if
preferred.)

Systemd timer example:

```ini
# /etc/systemd/system/openflow-rpa-sync.service
[Service]
Type=oneshot
WorkingDirectory=/opt/openflow/backend
ExecStart=/opt/openflow/.venv/bin/python ../rpa/worker.py --sync-only --recover-stale

# /etc/systemd/system/openflow-rpa-sync.timer
[Timer]
OnBootSec=2min
OnUnitActiveSec=5min
```

A browser worker service can use the same pattern with `--recover-stale --limit 20`,
`Restart=on-failure`, and credentials loaded from a root-only environment file.

## Normal operation

1. After approval, an administrator clicks **Sync approved queue** (or the timer runs).
   The queue result shows `scanned`, `queued`, `retries`, `skipped`.
2. The worker claims attempts; `/rpa` shows `queued → running → succeeded/failed` with
   attempt numbers, timestamps and the failure exception class.
3. Failed attempts retry after the backoff until `OPENFLOW_RPA_MAX_ATTEMPTS` is reached;
   after that the record stays failed until an administrator investigates (a later
   sync does not queue further attempts).
4. Check **Reports → RPA Success & Failure** for success rate, attempt breakdown and
   recent failures.

## Troubleshooting

| Symptom | Check |
|---------|-------|
| Queue sync queues nothing | Are customers live `approved`? Drafts/rejected/soft-deleted are never queued by design. Check `skipped` count and existing logs. |
| Worker exits non-zero with `rpa_worker_error=PortalConfigError` | `selectors.json` missing/incomplete, a URL is not HTTPS/contains embedded credentials, or credentials env vars are not set in the worker environment. |
| Worker fails with `PortalUnavailable` | Playwright/Chromium not installed for the worker user, or browser launch blocked. |
| Attempts fail with `PortalSubmissionError` | Portal URL/selectors changed, login failed, or portal rejected the form. Check the portal manually/sandbox; fix `selectors.json`; existing failed rows retry only if attempts remain. |
| Worker stopped mid-run; rows stuck `running` | Run `worker.py --sync-only --recover-stale` (or wait for the next sync with `--recover-stale`). Stale claims become `failed` and retry if attempts remain. |
| Login portal account locked | Credentials/portal lockout policy issue — rotate portal credentials via the secret store; never enable verbose logging that captures passwords or customer values. |
| Failure message unhelpful | By design only the exception class name is stored. Reproduce in the portal sandbox; enhance the adapter with sanitized error classes rather than logging PII. |

## Security rules

- No live run against production banking software until a sandbox test is signed off.
- Portal URLs must be HTTPS and must never contain embedded credentials;
  `OPENFLOW_RPA_ALLOW_HTTP` is only for an isolated test portal, never production.
- The real portal URL, selectors, workflow and sandbox credentials must be supplied by
  the bank/integration team; the repository only ships `selectors.example.json`.
- Do not add screenshots/traces containing customer PII to the repo; keep them on the
  worker host and delete after debugging.
- The worker never bypasses approval: `get_approved_for_rpa` is re-checked inside
  `RpaWorker` immediately before the portal call.
