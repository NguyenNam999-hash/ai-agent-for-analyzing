# 06 — API and UI Design

## 1. Integration with the existing app

The workspace already has a FastAPI + SQLAlchemy backend and a React 19 /
TypeScript frontend. The analytics agent adds:

- backend router: `backend/app/api/routes/analytics.py`, mounted in
  `app/main.py` under `/api/analytics`;
- permission strings in `app/core/permissions.py`: `analytics:read`,
  `analytics:run` (both granted to `admin` and `manager` initially);
- settings/env for model gateway, `retail_agent_ro`, budgets (doc 02 section 8);
- Alembic migration for `analytics_runs` and `analytics_evidence` (doc 02
  section 5);
- background run executor in the backend process (v1) with concurrency caps
  and startup recovery;
- frontend routes/components wired into the existing authenticated shell.

Existing auth behavior stays unchanged: short-lived Bearer token in frontend
memory, HttpOnly refresh cookie, existing `apiRequest` refresh-and-retry
client, existing error envelope. No analytics token or model credential is
ever exposed to the browser.

## 2. Permission and visibility model

- `analytics:read`: list runs, view reports and evidence, export Markdown,
  view dataset metadata.
- `analytics:run`: create runs and cancel own runs.
- Both `admin` and `manager` get both permissions in v1. This is a deliberate
  workspace-simple choice; tighten later in `permissions.py` only.
- Runs are visible to all users with `analytics:read` (shared workspace, like
  a team analytics workspace). `created_by` is stored and returned.
- Cancel is allowed for the creator or an `admin` with `analytics:run`.
- `AGENT_ENABLED=false` returns `503 AGENT_DISABLED` for all analytics
  endpoints except health/dataset? Decide: all analytics routes return
  `503 AGENT_DISABLED`; health endpoint remains global.

## 3. Endpoints

All routes require `Authorization: Bearer <access_token>` and the listed
permission. Error responses use the existing envelope:

```json
{"detail": {"code": "ERROR_CODE", "message": "Human-safe message.", "fields": {"field": "reason"}}}
```

`fields` is included only for validation errors.

### 3.1 `GET /api/analytics/dataset`

Permission: `analytics:read`.

Lightweight metadata for the UI banner and run preconditions.

```json
{
  "dataset_version": "retail_vn_online_retail_ii@1.0.0",
  "schema_version": "1.0",
  "date_from": "2020-12-01",
  "date_to": "2022-12-09",
  "clean_sales_rows": 1015072,
  "clean_invoice_count": 39517,
  "clean_revenue_vnd": 591028663200,
  "model": {"provider": "opencode-go", "id": "deepseek-v4.1-flash", "display_name": "DeepSeek V4.1 Flash 1214", "variant": "high"},
  "six_goals": ["product_preferences", "seasonal_behavior", "customer_segmentation", "purchase_trends", "anomaly_detection", "market_basket"]
}
```

Values are read from `retail_vn.dataset_metadata` / config; no heavy scans.

### 3.2 `POST /api/analytics/runs`

Permission: `analytics:run`.

Request:

```json
{
  "mode": "full",
  "question": null,
  "language": "auto"
}
```

| Field | Rules |
| --- | --- |
| `mode` | Required: `"full"` or `"question"` |
| `question` | Optional for `full` (server uses default six-goal question; max 2,000 chars if provided as focus); required for `question`, 1–2,000 chars after trim |
| `language` | Optional: `"auto"`, `"en"`, `"vi"`; default `"auto"` (resolved from UI/request) |
| extra fields | Rejected (`extra="forbid"`) |

Validation/behavior:

- Unknown fields → `422 VALIDATION_ERROR` with fields.
- `question` mode with empty question → `422`.
- If `AGENT_ENABLED=false` → `503 AGENT_DISABLED`.
- If dataset metadata missing/mismatched → `503 DATASET_VERSION_MISMATCH`.
- Per-user active (`queued`/`running`) runs ≥1 → `409 ACTIVE_RUN_LIMIT`.
- Global queue length ≥20 or active concurrency at cap: still return `202`
  queued until queue cap; at queue cap → `429 RUN_QUEUE_FULL`.
- Per-user runs in last hour ≥10 → `429 RUN_RATE_LIMIT`.
- Insert run with status `queued`, enqueue in-process worker, return `202`:

```json
{
  "run_id": "0b8b7b6e-8d0e-4a9a-bc9d-0d3f6b8b4a11",
  "status": "queued",
  "created_at": "2026-12-25T09:00:00Z"
}
```

Response header: `Location: /api/analytics/runs/{run_id}`.

### 3.3 `GET /api/analytics/runs`

Permission: `analytics:read`.

Query parameters: `limit` 1–50 (default 20), `offset` ≥ 0 (default 0),
optional `status` filter (`queued|running|completed|failed|cancelled`).

Returns newest first:

```json
{
  "items": [
    {
      "run_id": "0b8b7b6e-...",
      "mode": "full",
      "question": "Analyze purchasing behavior across all six goals.",
      "language": "en",
      "status": "completed",
      "created_by": "user-uuid",
      "created_at": "2026-12-25T09:00:00Z",
      "started_at": "2026-12-25T09:00:01Z",
      "finished_at": "2026-12-25T09:00:42Z",
      "error_code": null
    }
  ],
  "total": 12,
  "limit": 20,
  "offset": 0
}
```

No report payload in list responses; use detail for one run.

### 3.4 `GET /api/analytics/runs/{run_id}`

Permission: `analytics:read`.

While queued/running:

```json
{
  "run_id": "...",
  "status": "running",
  "mode": "full",
  "question": "Analyze purchasing behavior across all six goals.",
  "language": "en",
  "dataset_version": "retail_vn_online_retail_ii@1.0.0",
  "model": {"provider": "opencode-go", "id": "deepseek-v4.1-flash", "variant": "high"},
  "prompt_version": "prompt-v1",
  "tools_version": "tools-v1",
  "created_at": "...",
  "started_at": "...",
  "finished_at": null,
  "error": null,
  "usage": {"steps": 4, "tool_calls": 4, "input_tokens": 18420, "cached_input_tokens": 12000, "output_tokens": 620, "cost_usd": 0.0039},
  "report": null,
  "rendered": null,
  "evidence_count": 4
}
```

When completed, include:

- `report`: validated `ReportDocument` (doc 03 section 9);
- `rendered`: deterministic view model built by the backend renderer:

```json
{
  "executive_summary": [
    {"text": "...", "citations": [{"evidence_id": "ev_001", "label": "clean sales summary"}]}
  ],
  "goals": {
    "product_preferences": {
      "status": "ok",
      "summary": "...",
      "findings": [{"text": "...", "citations": [{"evidence_id": "ev_002", "label": "product_preferences"}]}],
      "blocks": [
        {"kind": "table", "title": "Top products by revenue", "columns": ["stock_code", "revenue_vnd"], "rows": [["22423", 9932528100]], "evidence_id": "ev_002"},
        {"kind": "chart", "chart_type": "bar", "title": "Revenue by category", "labels": ["kitchen_dining"], "series": [{"name": "revenue_vnd", "values": [138113222400]}], "evidence_id": "ev_002"}
      ],
      "limitations": ["..."]
    }
  },
  "limitations": ["..."]
}
```

The renderer resolves report evidence paths against stored evidence and formats
tables/chart series. The frontend never computes values from model text or
arbitrary chart arrays.

When failed:

```json
{
  "status": "failed",
  "error": {"code": "REPORT_VALIDATION_FAILED", "message": "The report did not pass validation."},
  "report": null,
  "rendered": null
}
```

Safe error code/message only; no stack trace, DSN, or provider body.

When cancelled: `status: "cancelled"`, report null.

### 3.5 `GET /api/analytics/runs/{run_id}/evidence`

Permission: `analytics:read`.

Lists evidence metadata for the run without full payloads:

```json
{
  "items": [
    {
      "evidence_id": "ev_001",
      "seq": 1,
      "tool_name": "get_dataset_semantics",
      "arguments": {"section": "metrics"},
      "status": "ok",
      "error_code": null,
      "elapsed_ms": 2,
      "row_count": 1,
      "truncated": false,
      "created_at": "..."
    }
  ]
}
```

### 3.6 `GET /api/analytics/runs/{run_id}/evidence/{evidence_id}`

Permission: `analytics:read`.

Returns one evidence record including its capped result payload and SQL hash
(never the DB DSN):

```json
{
  "evidence_id": "ev_002",
  "seq": 2,
  "tool_name": "product_preferences",
  "arguments": {"limit": 10, "category": null},
  "status": "ok",
  "error_code": null,
  "sql_hash": "ab12...",
  "elapsed_ms": 140,
  "row_count": 10,
  "truncated": false,
  "payload": {"ok": true, "evidence_id": "ev_002", "tool": "product_preferences", "data": {}, "meta": {}}
}
```

If evidence belongs to another run or is missing → `404 EVIDENCE_NOT_FOUND`.

### 3.7 `GET /api/analytics/runs/{run_id}/export`

Permission: `analytics:read`.

Query: `format=markdown` (only supported value in v1; invalid → `422`).
Returns `200 text/markdown; charset=utf-8` with
`Content-Disposition: attachment; filename="retail-vn-analysis-{run_id}.md"`.
If run is not completed → `409 RUN_NOT_COMPLETED`.

Markdown is rendered deterministically from the validated report/evidence;
it must match the report shown in the UI and include the benchmark limitation
statement.

### 3.8 `POST /api/analytics/runs/{run_id}/cancel`

Permission: `analytics:run`, and caller is run creator or `admin`.

- If queued/running: set `cancel_requested`/`cancelled`, worker checks between
  steps/tool calls and stops; return `200` with current run status
  (`cancelled` or `cancelling`→`cancelled`). Simplest v1: mark `cancelled`
  immediately if not yet completed, worker aborts before next step and does not
  overwrite. Return `200 {"run_id": "...", "status": "cancelled"}`.
- If already terminal → `409 RUN_ALREADY_FINISHED`.
- Not found → `404 RUN_NOT_FOUND`.
- No permission/ownership → `403 FORBIDDEN`.

## 4. Status code and error summary

| HTTP | Code | When |
| ---: | --- | --- |
| 200 | — | GET success, cancel success |
| 202 | — | Run accepted |
| 401 | `UNAUTHORIZED` | Existing auth middleware/token failure |
| 403 | `FORBIDDEN` | Missing permission or not allowed to cancel |
| 404 | `RUN_NOT_FOUND`, `EVIDENCE_NOT_FOUND` | Unknown resource |
| 409 | `ACTIVE_RUN_LIMIT`, `RUN_ALREADY_FINISHED`, `RUN_NOT_COMPLETED` | Conflict with current run state |
| 422 | `VALIDATION_ERROR` | Invalid body/query fields |
| 429 | `RUN_QUEUE_FULL`, `RUN_RATE_LIMIT` | Backpressure/rate limit |
| 503 | `AGENT_DISABLED`, `DATASET_VERSION_MISMATCH` | Feature/data not ready |
| 500 | `INTERNAL_ERROR` | Unexpected server error (existing handler) |

Run-internal failures (model timeout, validation failure, DB unavailable) are
recorded on the run (`status=failed`, `error.code`) and returned with `200` on
GET run; they do not turn polling into repeated 5xx responses.

## 5. Run states and polling behavior

API-visible states: `queued`, `running`, `completed`, `failed`, `cancelled`.

- Creation returns `queued`; worker moves to `running`; validation happens
  inside `running`; only valid reports become `completed`.
- Frontend polls `GET /api/analytics/runs/{id}` at 1 s while queued/running,
  backoff to 3 s after 30 s, stop on terminal state.
- No chain-of-thought/progress narrative is streamed. UI shows status, elapsed
  time, and evidence count/tool activity count (from run fields) to keep the
  user informed without exposing reasoning.
- SSE (`GET .../events`) is explicitly out of v1; add later if latency UX
  requires it. A polling endpoint is enough for an analyst waiting on a
  completed report.

## 6. Backend file layout (proposed)

```text
backend/app/api/routes/analytics.py          # thin routes, depends on service
backend/app/services/analytics_service.py    # authz checks, run creation/cancel, queries
backend/app/analytics_agent/
  config.py, contracts.py, prompts.py, model_gateway.py, harness.py,
  validator.py, renderer.py, repository.py, worker.py, sql_policy.py,
  tools/{registry,curated,sql_tool,semantics}.py
backend/migrations/versions/0002_analytics_agent.py
backend/tests/test_analytics_api.py
backend/tests/agent/ ...                     # tool/policy/harness tests (doc 07)
```

Suggested service rules:

- Routes stay thin: request validation and `Depends(require_permission(...))`.
- Run service owns transaction boundaries; worker updates run/evidence via
  short sessions; never hold a DB transaction open during model or SQL calls.
- Use an `asyncio.Queue`/task set with a semaphore (`AGENT_MAX_CONCURRENT_RUNS`)
  in a process-local worker; run model gateway calls with async HTTP client
  (or sync client in threadpool if provider SDK requires). DB calls use the
  existing sync SQLAlchemy pattern in short-lived sessions or `asyncio.to_thread`
  boundaries; keep this consistent in implementation.
- Worker startup reconciles stale runs (`queued`/`running` with no live task →
  `failed`, `WORKER_RESTARTED`).
- On shutdown, stop accepting new runs; in-flight runs are marked failed by
  recovery on next startup (or best-effort cancelled).

## 7. Frontend design

### 7.1 Routes and navigation

Use existing protected shell and theme. Replace placeholders:

| Route | Screen |
| --- | --- |
| `/analytics` | Analysis workspace: dataset banner, run controls, active run, report view |
| `/reports` | Report history list, filters (status), refresh, open report |
| `/reports/:runId` | Read-only saved report view with evidence drawer and export (optional query `?goal=`) |

Update `NAV_ITEMS`: `Analytics` and `Reports` are no longer `placeholder:true`.
Everything remains behind existing auth protection; `/account` unchanged.

### 7.2 `/analytics` workspace

**Header / dataset banner**

- Title "Purchasing Behavior Analyst"; subtitle with dataset id, date range,
  clean line/invoice counts, VND scope.
- Visible benchmark caveat: "Synthetic benchmark derived from Online Retail
  II; not real Vietnamese consumer data." (short info callout).

**Run controls**

- Primary button: **Run full 6-goal analysis** (`POST mode=full`).
- Optional free-form input: textarea placeholder examples
  ("Which categories lead revenue?", "Compare Jan–Nov 2022 with 2021",
  "Which products are bought together?"), submit `mode=question`.
- Language selector or default auto; disabled while current user's active run
  exists.
- Helper text: full analysis takes up to ~3 minutes; one active run per user.

**Active run panel**

- Status pill (`Queued`, `Running`, `Validating`, `Completed`, `Failed`,
  `Cancelled`), elapsed timer, evidence count; spinner/progress without fake
  percentage.
- Cancel button while active (owner/admin).
- On failure: error code/message; "Try again" creates a new run; evidence
  still inspectable.
- On success: render report view inline (or navigate to `/reports/:runId` and
  keep same component).

**Report view**

- Executive summary with citations (evidence chips open evidence drawer).
- Six goal sections in fixed order (Product Preferences, Seasonal Behavior,
  Customer Segmentation, Purchase Trends, Anomaly Detection, Market Basket),
  each with:
  - status badge (`OK`, `Insufficient data`, `Not supported`,
    `Partial`, `Not requested`);
  - summary paragraph;
  - findings list with evidence chips;
  - chart/table blocks from `rendered` (always include table fallback under
    charts);
  - limitations callout.
- Methodology/limitations footer with benchmark notice.
- Export Markdown button.
- Evidence drawer: clicking an evidence chip opens a side panel/modal showing
  tool, arguments, SQL hash (not raw DSN), status, elapsed, row count, JSON
  result preview; `run_sql` SQL text is shown read-only for audit (stored in
  arguments).
- Empty states for `not_requested` goals.

**Charts without a heavy dependency (v1)**

Implement small accessible SVG/CSS chart components (`BarChart`, `LineChart`)
aligned with the existing hand-built design system; no chart library is
required. Chart types:

| Evidence block | Chart |
| --- | --- |
| product category revenue | horizontal bar or bar |
| top products | table + bar (revenue/units toggle optional) |
| monthly/weekday/hour profile | line or bar |
| segment customer/revenue share | stacked/grouped bar or donut-free bar |
| anomalies | table + histogram/bar of top candidates (optional) |
| basket pairs/rules | table + horizontal bar for top rules by lift |

Optional chart types beyond `bar`/`line`/`pie` are deferred; tables always
render.

### 7.3 `/reports` history

- Table/list columns: created, question/truncated, mode, status, model variant
  (or hidden advanced), duration, error code; row click → `/reports/:runId`.
- Filters: status; pagination with "Load more" using limit/offset.
- Empty state with link to `/analytics`.
- `/reports/:runId`: same report view component, export, evidence drawer;
  polling while run is active.

### 7.4 UI states and accessibility

- States: initial, creating, queued, running, completed, failed, cancelled,
  forbidden/missing permission, feature disabled, network error.
- Use `aria-live="polite"` for status changes; keyboard-operable controls;
  visible focus; do not rely on color alone for status badges.
- Charts have accessible text/table fallback; render tables for screen
  readers; respect reduced motion for loading animation.
- Mobile: report sections collapse/stack; evidence drawer full-width.
- Keep theme tokens and existing components; do not introduce inline raw
  colors or new design patterns.

## 8. API client behavior

- Use existing `apiRequest`/http client with in-memory Bearer and refresh
  retry. Polling calls also go through it; an expired access token refreshes
  transparently.
- Do not store report data or tokens in `localStorage`; run history lives on
  the server, current run id may be kept in URL/state.
- Cancel AbortController for polling when navigating away; server run
  continues and can be reopened from `/reports`.
- Handle 401 → existing auth flow; 403 → permission message; 404 → report not
  found; 422 → inline field errors; 429 → rate/queue message; 503 → feature
  unavailable banner.

## 9. Backend testing surface (preview)

- API auth/permission tests: 401, 403, disabled feature, validation, limits.
- Run lifecycle with a scripted/fake `ModelClient`: queued → running →
  completed; failed validation repair; budget failure; cancel; recovery.
- Evidence/report don't leak DSN/API key; error shape matches existing app.
- Polling/export behave for non-completed run.
- Frontend Vitest with fake API for all UI states; Playwright smoke for
  full-run stub (when a real model test is not available in CI).
- Full details and golden cases are in
  [07-evaluation-harness.md](07-evaluation-harness.md).

## 10. Open UI/API notes

- `/reports/:runId` adds a nested protected route; if route refactoring is
  undesirable, `/reports?run=<id>` is a fallback.
- Shared workspace visibility of runs is intentional for v1; add per-user
  scoping if this becomes multi-tenant.
- Streaming/SSE is not required for v1; revisit if p95 run time or UX demands
  progress detail.
- Export only Markdown in v1; PDF/HTML wrapping can reuse the same rendered
  model later.
