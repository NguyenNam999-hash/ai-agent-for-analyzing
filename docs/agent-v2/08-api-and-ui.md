# 08 — API and UI Design (v2)

## 1. Compatibility position

v2 keeps the v1 API contract and UI routes:

- `/api/analytics/*` endpoints, error envelope, permissions
  (`analytics:read`, `analytics:run`), auth behavior, polling model.
- Existing `/analytics`, `/reports`, `/reports/:runId` screens.
- `ReportDocument` schema `1.0` and `rendered` report view model.
- Existing v1 rows remain readable; new fields are additive/nullable for v1
  runs.
- No frontend receives model credentials, SQL DSNs, prompts, or hidden
  reasoning.

Changes are additive: v2 version/provenance fields, stage/agent progress, run
events endpoint, evidence provenance, optional trace ID visibility for
operators, and UI stage timeline.

## 2. Permissions and visibility

Unchanged from v1:

- `analytics:read`: list runs, view reports/evidence/events, export Markdown,
  view dataset metadata.
- `analytics:run`: create runs, cancel own runs; admin can cancel any run.
- Runs visible to all users with `analytics:read` (shared workspace).
- `AGENT_ENABLED=false` returns `503 AGENT_DISABLED` for analytics endpoints.

v2 event API is covered by `analytics:read`. Event payloads are sanitized; no
internal reasoning/prompts are exposed. Langfuse trace URLs/IDs are operator
metadata, not required in user UI.

## 3. Persistence migration (`0003_agent_v2`)

Alembic migration adds to existing v1 tables and creates events table:

- `analytics_runs`: `graph_version`, `agents_version`, `guardrails_version`,
  `current_agent`, `model_call_count`, `repair_count`, `followup_count`,
  `quality_verdict`, `langfuse_trace_id`.
- `analytics_evidence`: `agent_name`, `node_name`.
- `analytics_run_events`: append-only sanitized event/guardrail/quality
  timeline (see doc 02 section 5.3).
- LangGraph checkpoint tables live separately in schema `agent_runtime`
  managed by the app/checkpointer setup, not in this Alembic migration.
- Indexes: run events `(run_id, seq)`, `(event_type, created_at)`; existing
  evidence/run indexes remain.

Backward compatibility: v1 API responses omit or return null new fields for
v1 rows; frontend treats missing stage as generic running/completed.

## 4. Endpoints (v2 additions/changes)

All existing v1 endpoints and status codes remain (see `docs/agent-v1/06-api-and-ui.md`
for the full v1 contract). v2 changes:

### 4.1 `GET /api/analytics/dataset`

Additive fields:

```json
{
  "dataset_version": "retail_vn_online_retail_ii@1.0.0",
  "schema_version": "1.0",
  "date_from": "2020-12-01",
  "date_to": "2022-12-09",
  "clean_sales_rows": 1015072,
  "clean_invoice_count": 39517,
  "clean_revenue_vnd": 591028663200,
  "model": {
    "provider": "opencode-go",
    "id": "deepseek-v4.1-flash",
    "display_name": "DeepSeek V4.1 Flash 1214",
    "variant": "low"
  },
  "architecture": {
    "orchestrator": "langgraph_multi_agent",
    "graph_version": "graph-v2",
    "agents": ["data_analyst", "insight_generator", "report_generator", "quality_checker"],
    "guardrails_version": "guardrails-v2",
    "agents_version": "agents-v2"
  },
  "six_goals": ["product_preferences", "seasonal_behavior", "customer_segmentation", "purchase_trends", "anomaly_detection", "market_basket"]
}
```

### 4.2 `POST /api/analytics/runs`

Request body unchanged: `{mode, question, language}`. Response unchanged:
`202 {run_id, status: "queued", created_at}` plus `graph_version` additive.
Validation/limits unchanged (`AGENT_ENABLED`, dataset mismatch, active/rate/
queue limits). Worker runs the v2 LangGraph orchestrator when
`AGENT_ORCHESTRATOR=langgraph_multi_agent` (default).

### 4.3 `GET /api/analytics/runs/{run_id}`

While queued/running, add:

```json
{
  "stage": "running",
  "current_agent": "insight_generator",
  "stage_label": "Generating insights",
  "versions": {
    "graph": "graph-v2",
    "agents": "agents-v2",
    "guardrails": "guardrails-v2",
    "prompt": "prompt-v2",
    "tools": "tools-v1"
  },
  "quality": null,
  "usage": {
    "steps": 5,
    "model_calls": 5,
    "tool_calls": 6,
    "repairs": 0,
    "followups": 0,
    "input_tokens": 24000,
    "cached_input_tokens": 14000,
    "output_tokens": 900,
    "cost_usd": 0.0042
  }
}
```

`current_agent` values (sanitized stage names): `input_guard`, `data_analyst`,
`evidence_gate`, `insight_generator`, `insight_guard`, `report_generator`,
`quality_checker`, `deterministic_validator`, `renderer`, `finalize`,
`policy_refusal`. `stage` remains one of the public run statuses plus an
internal stage hint if needed; UI maps stage names to human labels.

When completed, include existing `report` + `rendered` plus additive:

```json
{
  "quality": {
    "verdict": "pass",
    "score": 92,
    "issue_count": 0
  },
  "versions": {"graph": "graph-v2", "...": "..."},
  "evidence_count": 7
}
```

- `report` remains `ReportDocument` 1.0 unchanged.
- `quality` exposes only verdict/score/count, not raw LLM review text.
- `langfuse_trace_id` is stored in run metadata; expose only to operators via
  config/admin if needed, not part of public report UI.
- Failure/cancel shapes remain `status=failed|cancelled`, sanitized `error` only.

### 4.4 `GET /api/analytics/runs/{run_id}/events`

New, permission `analytics:read`. Returns sanitized run timeline for progress
and operator debugging:

```json
{
  "items": [
    {
      "seq": 1,
      "event_type": "node_started",
      "node_name": "data_analyst",
      "agent_name": "data_analyst",
      "code": null,
      "decision": null,
      "severity": null,
      "elapsed_ms": null,
      "created_at": "..."
    },
    {
      "seq": 2,
      "event_type": "guardrail_decision",
      "node_name": "data_analyst",
      "agent_name": "data_analyst",
      "code": "SQL_POLICY_VIOLATION",
      "decision": "repair",
      "severity": "error",
      "elapsed_ms": 1,
      "created_at": "..."
    }
  ],
  "total": 2
}
```

Payload details are bounded/sanitized summaries, not prompts/CoT/raw evidence.
Pagination (`limit`/`offset`) optional but recommended; default returns recent
100.

### 4.5 Existing evidence/report/export/cancel endpoints

- `GET /api/analytics/runs/{run_id}/evidence`: items add `agent_name`,
  `node_name`.
- `GET /api/analytics/runs/{run_id}/evidence/{evidence_id}`: adds provenance
  fields; payload/args unchanged; still owner/workspace access by permission.
- `GET /api/analytics/runs/{run_id}/export`: unchanged; Markdown remains
  deterministic from validated report/evidence and includes benchmark caveat.
- `POST /api/analytics/runs/{run_id}/cancel`: unchanged HTTP behavior; worker
  checks cancellation between graph nodes and before/after model/tool calls;
  terminal `status=cancelled`; checkpoints retained but no further events.

### 4.6 Error/status summary additions

HTTP codes stay v1. Run-internal failure codes may now include
`GRAPH_STEP_LIMIT`, `GUARDRAIL_BLOCKED`, `QUALITY_CHECK_FAILED`,
`INSIGHT_SCHEMA_INVALID`, `INSIGHT_EVIDENCE_INVALID`,
`INSIGHT_UNGROUNDED_NUMBER`, `MODEL_OUTPUT_SCHEMA_INVALID`,
`TOOL_NOT_ALLOWED_FOR_AGENT`, `GUARDRAIL_ERROR`, `CHECKPOINTER_ERROR`
(recorded as run `error.code`, returned with `200` on GET run per v1).
Request-level guards still return 4xx/503 via existing envelope.

## 5. Run stages and polling behavior

Public polling behavior remains: 1 s while active, backoff to 3 s after 30 s,
stop on terminal. UI now receives `current_agent` + optional events to show a
sanitized stage timeline:

```text
Queued → Data Analyst → Evidence gate → Insights → Report → Quality check → Validation → Rendering → Completed
```

- No chain-of-thought/progress narrative is streamed.
- Stage labels are static mappings in frontend; unknown/new stages fall back to
  generic "Running".
- Evidence/event counts update by polling; no fake percentage.
- Existing v1 runs (no `current_agent`) render as generic running/completed.

## 6. Backend service rules

- Routes stay thin: validation + auth dependencies; service owns transactions.
- Worker invokes LangGraph compiled graph with thread config/checkpointer;
  persists node/guardrail/quality events via service hooks; updates run
  status/stage; flush Langfuse bounded/fail-open.
- Never hold an app DB transaction open during model/SQL calls; use
  short-lived sessions or thread boundaries consistent with existing service.
- Startup recovery marks orphaned queued/running runs failed
  `WORKER_RESTARTED` (v2 default; checkpoints retained).
- Cancel marks run cancelled and worker stops at next node/model/tool boundary.
- `GET events` reads append-only `analytics_run_events` only.

## 7. Frontend design changes

### 7.1 `/analytics` workspace

Keep v1 layout/content; add:

- **Stage timeline/panel** in active run: static labels for the v2 nodes,
  current agent highlighted, elapsed, evidence/event counts; `aria-live=polite`
  for stage changes; no reasoning text.
- **Dataset/architecture banner** can show "Multi-agent analysis" and existing
  benchmark caveat; still show dataset version/date range.
- **Quality badge** on completed report: e.g. "Quality checked" +
  deterministic "Validated"; failure keeps sanitized error/retry.
- **Evidence drawer** shows `agent_name`/`node_name` provenance in metadata.

### 7.2 `/reports` and `/reports/:runId`

- History remains same columns/filters; optionally show current stage for
  active rows or model/architecture `v2` badge.
- Saved report view same reporting layout; evidence provenance added.

### 7.3 Optional operator timeline modal/drawer

- Can consume `/events` for a compact timeline (node/guardrail/quality codes);
  no raw prompt/reasoning. Not required for primary analyst flow; build after
  core stage panel.

### 7.4 Accessibility/states

Keep v1 accessibility requirements: keyboard operable controls, visible focus,
status not color-only, chart/table alternatives, reduced-motion respectful
spinner, mobile stacking/full-width evidence drawer. Add states for:
v2 stage active, guardrail/quality failure message, trace disabled (no user
impact), v1 run compatibility.

## 8. API client behavior

- Continue existing `apiRequest` + in-memory Bearer + refresh retry.
- Polling uses run detail + optional events endpoint (`GET .../events?limit=...`
  or event incremental query if added); abort controllers on navigation.
- No tokens/report payloads in localStorage; current run id may stay in URL.
- Error handling remains 401/403/404/422/429/503 mapping; new internal run
  error codes display sanitized error message on run detail.

## 9. Frontend/backend testing surface for v2

- API: unchanged v1 tests plus v2 fields, migration compatibility with v1
  rows, events endpoint permission/sanitization/pagination, stage updates,
  cancel during each stage, dataset architecture fields.
- Backend graph tests with fake gateway/checkpointer: stage transitions,
  events, guardrail blocks, quality/validator repairs, budgets.
- Frontend Vitest: stage timeline across all nodes, completed quality badge,
  failure states, v1-run fallback, evidence provenance, events drawer if built.
- E2E smoke: full run with fake gateway produces stage updates and report;
  live model suite verifies real multi-agent completion.
