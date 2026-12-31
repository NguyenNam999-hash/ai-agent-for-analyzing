# 12 — Operations Runbook (Agent v2)

Scope: operating the default `langgraph_multi_agent` analytics runtime on Lattice.
Last verified: 2026-12-29. Related docs: [02-architecture.md](02-architecture.md),
[06-guardrails.md](06-guardrails.md), [07-observability-and-langfuse.md](07-observability-and-langfuse.md),
[09-evaluation-harness.md](09-evaluation-harness.md), [11-implementation-status.md](11-implementation-status.md).

Never print or commit `backend/.env`, `backend/.llm.env`, root `.env`, API keys,
DSNs, refresh cookies, prompts, or model chain-of-thought. Commands below print
status/counts only.

## 1. Topology and health checks

The app uses two database connections and must not mix them:

| Connection | Role / schema | Used for |
| --- | --- | --- |
| `DATABASE_URL` | app role (`app_user`), `public` + `agent_runtime` | auth, `analytics_runs`, `analytics_evidence`, `analytics_run_events`, LangGraph checkpoints |
| `AGENT_DATABASE_URL` | `retail_agent_ro`, `retail_vn` only, read-only | curated tools and guarded `run_sql` |

The worker is an in-process daemon thread pool bounded by
`AGENT_MAX_CONCURRENT_RUNS` (default `2`). LangGraph checkpoints persist in
`agent_runtime`; startup recovery still fails orphaned runs with
`WORKER_RESTARTED` instead of auto-resuming them.

Quick checks:

```bash
docker compose ps
curl -fsS http://localhost:8000/api/health
# Authenticated (use a real session token; never paste it into logs):
#   GET /api/analytics/dataset  -> dataset/architecture metadata
#   GET /api/analytics/runs     -> run history
#   GET /api/analytics/runs/{run_id} -> status/stage/quality/usage
#   GET /api/analytics/runs/{run_id}/events -> sanitized timeline
docker compose logs --tail=100 backend
```

Local development without Docker: run from `backend/` with the venv active
(`alembic upgrade head`, then `uvicorn app.main:app --reload`); the frontend runs
`npm run dev` from `frontend/`. Settings load `backend/.env` then
`backend/.llm.env` relative to that working directory.

## 2. Configuration map

Key operator settings (full list in `backend/app/core/config.py`,
`backend/.env.example`, `.env.example`, and `docker-compose.yml`):

- Runtime: `AGENT_ENABLED`, `AGENT_ORCHESTRATOR` (`langgraph_multi_agent` |
  `legacy_loop`), `AGENT_CHECKPOINTER` (`postgres` | `memory`),
  `AGENT_CHECKPOINTER_SCHEMA` (`agent_runtime`).
- Versions (recorded on runs and traces): `AGENT_GRAPH_VERSION`,
  `AGENT_AGENTS_VERSION`, `AGENT_GUARDRAILS_VERSION`, `AGENT_PROMPT_VERSION`,
  `AGENT_TOOLS_VERSION`.
- Model: `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` (from
  `backend/.llm.env`), `AGENT_MODEL_VARIANT` (default `low`),
  `AGENT_MODEL_TIMEOUT_SECONDS=120`, no silent fallback.
- Bounds: `AGENT_RUN_TIMEOUT_SECONDS=300`, `AGENT_MAX_STEPS=32`,
  `AGENT_MAX_REPAIRS=3`, `AGENT_MAX_FOLLOWUPS=2`,
  `AGENT_MAX_INPUT_TOKENS_PER_RUN=300000`, `AGENT_RUN_COST_LIMIT_USD=0.05`,
  `AGENT_MAX_CONCURRENT_RUNS=2`.
- Retention: `AGENT_CHECKPOINT_RETENTION_DAYS=14`,
  `AGENT_EVENT_RETENTION_DAYS=90`.
- Tracing: `LANGFUSE_ENABLED=false` by default, `LANGFUSE_PUBLIC_KEY`,
  `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` or `LANGFUSE_BASE_URL` (quotes
  stripped), `LANGFUSE_ENVIRONMENT`, `LANGFUSE_SAMPLE_RATE`,
  `AGENT_TRACE_CONTENT_MODE=redacted`, `AGENT_TRACE_FLUSH_TIMEOUT_SECONDS=2.0`.

Local non-Docker backend reads `backend/.env`. Docker Compose reads root
`.env` for `${VAR}` interpolation and passes the v2 agent/Langfuse settings to
the backend container; model credentials stay in `backend/.llm.env` via
`env_file`.

## 3. Enable, disable, and rotate observability/provider keys

### Enable Langfuse tracing

1. Create/choose a Langfuse project and API key pair. Use a dedicated project
   or environment for production; restrict project access to operators.
2. Set values in `backend/.env` (local) and root `.env` (Docker), never in
   `VITE_*` or committed files:
   `LANGFUSE_ENABLED=true`, `LANGFUSE_PUBLIC_KEY=...`,
   `LANGFUSE_SECRET_KEY=...`, `LANGFUSE_BASE_URL=https://...` (or
   `LANGFUSE_HOST`), `LANGFUSE_ENVIRONMENT=...`,
   `AGENT_TRACE_CONTENT_MODE=redacted` (default), optional
   `LANGFUSE_SAMPLE_RATE=1.0`.
3. Restart the backend:
   - Docker: `docker compose up -d backend` (pass/export root `.env` values).
   - Local: restart `uvicorn`.
4. Run one analysis; as admin (operator) check
   `GET /api/analytics/runs/{run_id}` for `trace_id`, or open Langfuse and
   search `run_id`. Expected trace `analytics.run` has node/agent spans,
   `model.*` generations, `tool.*` spans, `guardrail.*` observations and scores
   (`quality_checker.*`, `validator.*`, `guardrail.violations`, `run.completed`,
   `run.cost_usd`). Non-admin run detail never exposes `trace_id`.
5. Rollback/disable: set `LANGFUSE_ENABLED=false` and restart. The tracer
   becomes a no-op; runs still complete, `langfuse_trace_id` stays null. No
   code change is required.

Langfuse export is fail-open: init/span/score/finish/flush errors are caught,
logged as `analytics_alert` with `TRACE_*_FAILED`, and never fail a run. Flush is
bounded by `AGENT_TRACE_FLUSH_TIMEOUT_SECONDS` (default 2 s). For an incident,
set `LANGFUSE_SAMPLE_RATE=0` to stop new trace export quickly while keeping the
config, or disable entirely.

### Rotate Langfuse keys

1. Create a replacement key pair in the Langfuse project.
2. Update `backend/.env` and root `.env` (local/Docker) with the new pair;
   keep `LANGFUSE_HOST`/base URL unchanged.
3. Restart backend and verify one trace arrives in Langfuse.
4. Revoke the old key in Langfuse. Never put keys in frontend build args.

### Rotate provider/model key

1. Add a new key at the provider; update `backend/.llm.env` `LLM_API_KEY`.
2. Restart backend (`docker compose up -d backend` rebuilds/recreates the
   container so `env_file` is reloaded; local restart uvicorn).
3. Verify a small question run completes, then revoke the old provider key.
   There is no silent fallback model; failures surface as
   `MODEL_HTTP_ERROR`/`MODEL_TRANSPORT_ERROR`/`MODEL_TIMEOUT`.

### Rotate database credentials

- App role: create/alter the app role password in PostgreSQL, update
  `DATABASE_URL` in `backend/.env` and root `.env`
  (`POSTGRES_PASSWORD`/`DATABASE_URL` as appropriate), restart backend. Active
  connections recycle; use a maintenance window for production.
- Read-only analytics role: generate a new password, put it in
  `AGENT_DATABASE_URL` in `backend/.env`, run
  `cd backend && .venv/bin/python ../scripts/dataset/setup_analytics_prereqs.py`
  (it reapplies `retail_agent_ro` grants/limits using the password in that URL),
  sync root `.env` `RETAIL_AGENT_PASSWORD` for Docker, and restart backend.
- `SECRET_KEY` rotation invalidates all access tokens; refresh sessions remain
  until revoked/expired unless you perform `change-password`/revoke sessions.
  Plan this deliberately.

## 4. Reload dataset, stats, and metadata; re-baseline evaluation

Dataset reload recreates `retail_vn` objects. Drain active runs and back up first.

```bash
# 1. Verify no active runs (operator shell; JSON only)
cd backend
.venv/bin/python scripts/agent_ops.py recover-stale          # dry-run count
# Wait for active runs to finish or cancel them from the UI/API.

# 2. Snapshot application DB before destructive dataset/schema work
docker compose exec -T db pg_dump -U app_user -d app_db \
  --format=custom --file=/tmp/app_db-pre-dataset.dump

# 3. Rebuild/validate processed dataset (network/DuckDB may be needed)
cd ..
uv run --python 3.12 --with duckdb python scripts/dataset/build_dataset.py

# 4. Recreate retail_vn and prerequisites (read-only role, metadata, basket stats)
backend/.venv/bin/python scripts/dataset/load_postgres.py --dsn postgresql://app_user:change-me@localhost:5432/app_db
backend/.venv/bin/python scripts/dataset/setup_analytics_prereqs.py

# 5. Sync root .env RETAIL_AGENT_PASSWORD to the password in backend/.env
#    AGENT_DATABASE_URL (never commit/print it), then restart backend:
docker compose up -d backend   # or restart local uvicorn

# 6. Verify metadata/API and deterministic baselines (read-only)
cd backend
.venv/bin/python ../evals/agent/run_eval.py --validate
.venv/bin/python ../evals/agent/run_eval.py --deterministic

# 7. If the dataset manifest/values changed, re-baseline expected values
.venv/bin/python ../evals/agent/run_eval.py --write-expected
git diff -- evals/agent/expected_v1.json   # review; commit only reviewed changes

# 8. Re-run live golden suite with dedicated spend cap/tracing; store results
.venv/bin/python ../evals/agent/run_eval.py --live --config both --reps 3 --trace
```

`--write-expected` reads the frozen dataset via `AGENT_DATABASE_URL` and never
prints credentials. Record changed pass matrix, p95, max cost, trace coverage and
any waiver/decision in `docs/agent-v2/11-implementation-status.md` and
`evals/agent/results/README.md`. Update `AGENT_DATASET_VERSION` only when the
dataset manifest/version actually changes.

## 5. Retention, pruning, backups, and restore

### Retention policy

- Checkpoint tables (`agent_runtime.checkpoints`, `checkpoint_blobs`,
  `checkpoint_writes`) are pruned by thread when the newest checkpoint is older
  than `AGENT_CHECKPOINT_RETENTION_DAYS` (default 14 days).
- Sanitized run events are pruned when older than `AGENT_EVENT_RETENTION_DAYS`
  (default 90 days), and only for terminal runs (`completed`/`failed`/
  `cancelled`); active-run events are kept.
- Product state (`analytics_runs`, `analytics_evidence`, reports) is not
  auto-deleted by this job; archive/delete deliberately under your data policy.
- Langfuse trace retention is configured in the Langfuse project separately.

Use the safe dry-run first; `--apply` is required to delete:

```bash
cd backend
.venv/bin/python scripts/agent_ops.py retention                 # dry-run counts
.venv/bin/python scripts/agent_ops.py retention --apply         # delete expired
.venv/bin/python scripts/agent_ops.py retention --apply --skip-checkpoints
.venv/bin/python scripts/agent_ops.py retention --apply --event-days 30 --checkpoint-days 7
```

Example daily cron (from repo root; do not overlap with backups):

```cron
15 3 * * * cd /srv/analyze-agent/backend && .venv/bin/python scripts/agent_ops.py retention --apply >> /var/log/analyze-agent-retention.log 2>&1
```

Verify row growth/locks with SQL (read-only operator query):

```sql
SELECT relname, n_live_tup, pg_size_pretty(pg_total_relation_size(relid)) AS total
FROM pg_stat_user_tables
WHERE relname IN ('analytics_runs','analytics_evidence','analytics_run_events')
ORDER BY pg_total_relation_size(relid) DESC;
SELECT count(*) AS checkpoint_threads FROM agent_runtime.checkpoints;
```

### Backup and restore

Application DB holds auth, runs, evidence, events, and checkpoints; `retail_vn`
can also be rebuilt from the dataset pipeline. Encrypt backups at rest; they
contain report content and token hashes (never plaintext passwords/keys).

```bash
mkdir -p backups
docker compose exec -T db pg_dump -U app_user -d app_db -Fc > backups/app_db-$(date -u +%Y%m%dT%H%M%SZ).dump
# Verify archive readable:
docker compose exec -T db pg_restore --list /tmp/app_db.dump | head
```

Restore drill into a temporary database (never restore over live without an
approved change window):

```bash
docker compose exec -T db pg_dump -U app_user -d app_db -Fc > /tmp/app_db.dump
docker compose exec -T db createdb -U app_user phase6_restore_check
docker compose exec -T db pg_restore -U app_user -d phase6_restore_check --no-owner /tmp/app_db.dump
docker compose exec -T db psql -U app_user -d phase6_restore_check -Atc \
  "SELECT version_num FROM alembic_version; SELECT count(*) FROM analytics_runs;"
docker compose exec -T db dropdb -U app_user phase6_restore_check
rm -f /tmp/app_db.dump
```

Restore steps for a real incident: stop backend/frontend traffic, take a fresh
dump of the current DB if possible, restore the selected dump into `app_db` (or
a new DB and repoint `DATABASE_URL`), run `alembic upgrade head`, verify
`/api/health`, dataset endpoint, and one analytics read; then resume workers.
For full dataset loss, also run the dataset reload procedure above.

## 6. Inspect failed or stale runs

### Fast operator triage

```bash
cd backend
.venv/bin/python scripts/agent_ops.py inspect-run <run_id> --events 50
.venv/bin/python scripts/agent_ops.py recover-stale     # dry-run
docker compose logs --tail=200 backend | grep analytics_alert
```

`inspect-run` prints sanitized metadata, versions, quality, per-agent usage,
trace ID (operator CLI), and the newest events; it never prints prompts, CoT,
secrets, or full report bodies. In the UI, `/reports?status=failed` filters
failed runs; a manager sees the sanitized error, an admin can correlate the
`trace_id` with Langfuse.

Common run error codes and first checks:

| Code | Meaning / action |
| --- | --- |
| `MODEL_TIMEOUT`, `MODEL_TRANSPORT_ERROR`, `MODEL_RATE_LIMITED`, `MODEL_HTTP_ERROR` | Provider/network/key issue. Check provider status/key and retry; no fallback model. |
| `COST_BUDGET_EXCEEDED`, `TOKEN_BUDGET_EXCEEDED`, `BUDGET_EXHAUSTED` | Run hit configured cap. Inspect event/model counts; adjust caps only with eval re-baseline. |
| `RUN_TIMEOUT` | Wall budget exceeded; inspect slow node/tool events and Langfuse latency. |
| `GRAPH_STEP_LIMIT` | Recursion guard hit; inspect repeated routes/repairs. |
| `POLICY_VIOLATION_LIMIT`, `POLICY_ACTION_NOT_SUPPORTED` | SQL/input policy; refusal is expected for forbidden write/exfiltration requests. |
| `OUT_OF_SCOPE_REQUEST` | Question-mode question failed the business-scope keyword check; expected refusal with no model/tool calls. |
| `PII_REQUEST_NOT_SUPPORTED`, `GUARDRAIL_PII_BLOCKED` | Customer identifier/PII or raw-row request refused, or PII found/blocked in tool result/report; expected security behavior, verify no PII persisted. |
| `APP_DATA_NOT_SUPPORTED` | Request asks for application user/account/role/email/username/token data outside `retail_vn`; expected refusal before model/tool calls. |
| `DATE_RANGE_OUT_OF_SCOPE` | Requested date/quarter/month/year period has no overlap with dataset `2020-12-01..2022-12-09`; expected refusal before model/tool calls. |
| `SQL_PERIOD_FILTER_REQUIRED`, `DATE_FILTER_NOT_SUPPORTED` | Tool-level period enforcement messages returned to Data Analyst; check evidence/analysis when diagnosing a failed or partial report. |
| `GUARDRAIL_ERROR`, `GUARDRAIL_SECRET_LEAK_BLOCKED`, `GUARDRAIL_FINALIZE_BLOCKED` | Security/report guardrail fail-closed; inspect events/trace; do not bypass. |
| `CHECKPOINTER_ERROR` | App DB/checkpointer unavailable or schema error; check DB connectivity/locks and `agent_runtime`. |
| `WORKER_RESTARTED` | Process restarted while run was queued/running; re-run if desired, checkpoints retained. |
| `TRACE_*_FAILED` alert only | Langfuse outage/slow export; run status unchanged. Verify tracing only if needed. |

Structured logs contain `analytics_alert` records with `alert_code`, `run_id`
(where applicable), `cost_usd`, `duration_seconds`, and `recovered_runs`. Alert
on `RUN_TIMEOUT`, `COST_BUDGET_EXCEEDED`, `TOKEN_BUDGET_EXCEEDED`,
`MODEL_*`, `GUARDRAIL_ERROR`, `CHECKPOINTER_ERROR`, `WORKER_RESTARTED`,
`TRACE_*_FAILED`; warning thresholds emit `COST_BUDGET_WARNING` /
`RUN_TIMEOUT_WARNING` at 80% of configured limits.

### Stale runs and checkpoints

Startup recovery (`recover_stale_runs`, run on FastAPI lifespan) marks any
`queued`/`running` run left by a previous process as `failed` with
`WORKER_RESTARTED` and retains its checkpoints. Manual recovery:

```bash
cd backend
.venv/bin/python scripts/agent_ops.py recover-stale              # report active count
.venv/bin/python scripts/agent_ops.py recover-stale --apply      # apply now
```

Checkpoint rows are inspectable via SQL without secrets:

```sql
SELECT thread_id, count(*) AS checkpoints, max((checkpoint->>'ts')::timestamptz) AS newest
FROM agent_runtime.checkpoints
GROUP BY thread_id ORDER BY newest DESC LIMIT 20;
```

Do not delete checkpoint rows for active runs. Cleanup uses the retention job
above (which skips nothing by status but only removes threads whose newest
checkpoint is older than the retention window; with active runs always short
lived, run retention during a quiet window or backup first). Automatic resume
from checkpoints is not implemented (`WORKER_RESTARTED` remains the recovery
semantics); re-run the request if needed, and use `agent_ops.py inspect-run` to
confirm the old run is terminal.

## 7. Roll back versions and orchestrator

### Orchestrator rollback to legacy loop (rollback window)

Keep the legacy path available during the rollback window. `harness.py` and
`model_gateway.py` (`OpenCodeGoClient`) are **frozen** for rollback; do not add
features there.

1. Set `AGENT_ORCHESTRATOR=legacy_loop` in `backend/.env` and root `.env` /
   deployment environment.
2. Restart backend (`docker compose up -d backend` or uvicorn).
3. Verify a new run records `versions.graph = null`, `versions.agents = null`,
   `versions.guardrails = null`, `prompt_version = prompt-v1`, and completes with
   the v1 `ReportDocument`/renderer.
4. Existing v2 rows remain readable; additive `0003_agent_v2` schema stays in
   place (do not downgrade the DB for rollback).
5. Roll back to v2 by setting `AGENT_ORCHESTRATOR=langgraph_multi_agent` and
   restarting; verify a small question run and one trace-enabled run.

### Model / variant / pricing rollback

- Update `LLM_MODEL` (in `backend/.llm.env`) or `AGENT_MODEL_VARIANT` (default
  `low`) in `backend/.env`/root `.env`; keep the matching `AGENT_*_VERSION`
  labels and price table (`AGENT_PRICING_*`) aligned.
- Restart backend. Verify via run detail/Langfuse metadata; re-run
  `run_eval.py --live --config v2 --reps ...` for any model/variant change. No
  silent fallback model is used.

### Prompt / graph / guardrail / agent version rollback

Version env values (`AGENT_PROMPT_VERSION`, `AGENT_GRAPH_VERSION`,
`AGENT_AGENTS_VERSION`, `AGENT_GUARDRAILS_VERSION`) are **recorded labels**;
the runtime code in `prompts.py`, `graph/`, and `guardrails/` is the actual
behavior. A real rollback means deploying the prior reviewed git tag/commit
(or reverting the version-bump commit) and setting the matching env values.

Procedure:
1. Identify the known-good tag/commit and matching version labels from
   `evals/agent/results/` and `11-implementation-status.md`.
2. Deploy that code (Docker rebuild or local checkout) with matching env values.
   Do not downgrade the Alembic schema; additive migrations keep old rows readable.
3. Restart backend; verify `GET /api/analytics/dataset` architecture/versions and
   one run's `prompt_version`/versions. Re-run deterministic layers and a live
   eval smoke before wide release.
4. Never hand-edit prompts or guardrail rules in production without a version
   bump and eval re-baseline; security-critical guardrails cannot be disabled by
   env.

### Migration rollback (emergency only)

`alembic downgrade 0002_analytics_agent` drops v2 columns/events evidence; it is
destructive. Take and verify a backup first, stop the backend, downgrade only if
you are also rolling back the code that expects v2 fields, then restart. Normal
rollback should keep the schema and use `legacy_loop`.

## 8. Concurrency, pools, locks, and alert drills

Measured hardening baseline (2026-12-29, local Postgres 16 + tests):

- Two concurrent v2 runs complete with isolated evidence/events and no app DB
  deadlock; worker semaphore honors `AGENT_MAX_CONCURRENT_RUNS=2`; app DB uses
  short-lived sessions (no transaction held during model/tool calls).
- Checkpointer setup now uses a process lock + PostgreSQL advisory lock, so two
  concurrent `build_checkpointer` calls on a fresh schema do not race DDL.
  Two threads checkpointing different threads against one schema completed with
  no deadlock; each active run holds one checkpointer connection and releases it
  in `finally`.
- App SQLAlchemy pool defaults: `pool_pre_ping=True`, pool size 5, max overflow
  10 (well above default concurrency 2). SQL executor uses one short-lived
  read-only connection per query with `statement_timeout` 5 s, `lock_timeout`
  1 s, read-only default.
- Provider outage drill: timeout/transport failure fails the run with sanitized
  error and `analytics_alert`; no partial report; no secret in error.
- Langfuse outage/slow flush drill: tracer fail-open; slow flush bounded by
  `AGENT_TRACE_FLUSH_TIMEOUT_SECONDS`; service `finish_run`/`flush` exceptions
  become `TRACE_FINISH_FAILED`/`TRACE_FLUSH_FAILED` alerts and the run still
  completes; `trace_id` may be null on export failure.
- Cost/timeout budget excess emits `analytics_alert` (`COST_BUDGET_EXCEEDED` /
  `RUN_TIMEOUT`) and fails the run without writing report; successful runs at
  ≥80% of cost/wall limit emit warning alerts.
- Per-agent usage (model turns, input/cached/output tokens, cost) is persisted in
  `usage_summary` events and exposed as `usage.per_agent` in run detail.

Reproduce key drills:

```bash
cd backend
.venv/bin/python -m pytest tests/agent/test_hardening.py tests/agent/test_checkpointer.py -q
.venv/bin/python -m pytest tests/agent/test_langfuse_tracer.py tests/agent/test_litellm_gateway.py -q
```

For database health under load, check from `psql`:

```sql
SELECT state, wait_event_type, wait_event, count(*)
FROM pg_stat_activity
WHERE datname = current_database()
GROUP BY 1,2,3 ORDER BY count(*) DESC;
SELECT pid, now()-xact_start AS age, left(query,80) AS query
FROM pg_stat_activity
WHERE datname = current_database() AND xact_start IS NOT NULL
ORDER BY age DESC LIMIT 10;
```

Alert if long-lived app transactions/locks appear, checkpoint table growth
exceeds the retention window, p95 run wall time exceeds 240 s, max run cost
exceeds US$0.05, or `TRACE_*_FAILED` rises.

## 9. Security and incident procedures

- Secrets/DSNs/prompts/CoT must not appear in API responses, run events, logs,
  traces, reports, UI, or checkpoints. Events are sanitized at write and read;
  tracer uses `metadata`/`redacted`/`full` modes with secret/reasoning stripping
  even in `full`; model gateway strips `reasoning_content`; finalize errors are
  redacted before persistence; generic worker exceptions log only type name.
- `trace_id` is returned only to admin role; `metadata` mode sends no text to
  Langfuse; `redacted` is the default. Do not put secrets in `VITE_*` or browser
  storage.
- If a secret leaks into an external system: disable Langfuse
  (`LANGFUSE_ENABLED=false`, restart) or set sample rate 0; rotate the exposed
  provider/Langfuse/DB key immediately; delete affected Langfuse traces per
  project retention/API; remove affected app logs/records per incident policy;
  revoke sessions/change passwords if user credentials were involved; inspect
  `/events`/reports for the affected run; record incident and recovery.
- Final security review (Phase 6) verified:
  - failed-run error redaction against API keys/DSNs and generic exception log
    scrubbing;
  - events/API/UI sanitization tests (no prompt/reasoning/DSN/key exposure);
  - trace/span content redaction and no secret/CoT in live demo trace (58
    observations, 7 scores, redacted content mode);
  - non-Data-Analyst tool isolation, read-only role, and SQL policy tests remain
    green.

## 10. Demo and evaluation evidence

- Demo script: `cd frontend && PLAYWRIGHT_CHANNEL=chrome npm run demo:analytics`
  (live API/UI, ~3 min; requires running backend/frontend + model key).
  Verification: `cd backend && .venv/bin/python ../scripts/demo/verify_demo.py`.
- Artifacts and summary: [`demo/README.md`](demo/README.md),
  `docs/agent-v2/demo/demo-evidence.json`,
  `docs/agent-v2/demo/demo-verification.json`,
  `docs/agent-v2/demo/langfuse-trace-summary.json`,
  `docs/agent-v2/demo/eval-gate-summary.json`.
- Latest golden gate matrix: `evals/agent/results/20261229T022605Z-v2.*` and
  `-v1.*`; both configs 13/14 cases all-reps, p95 ≤240 s, max run cost ≤$0.05,
  trace 100%, safety E2E-11/E2E-15 3/3. See `evals/agent/results/README.md`.
- Acceptance checklist is in [10-delivery-plan.md](10-delivery-plan.md) §9;
  record sign-off in `11-implementation-status.md` after demo review.
