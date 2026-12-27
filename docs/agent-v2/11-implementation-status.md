# 11 — Implementation Status (v2)

Status date: 2026-12-27  
Scope: **v2 design baseline written; v2 runtime not implemented yet.**  
Current runtime: v1 MVP as documented in
[`../agent-v1/09-implementation-status.md`](../agent-v1/09-implementation-status.md).

## 1. What exists in the workspace

### v1 implemented MVP (current runtime)

The workspace currently implements v1:

- `backend/app/analytics_agent/` (flat module):
  - `contracts.py` — tool args + `ReportDocument` 1.0
  - `tools.py` — seven curated tools (semantics + six goals)
  - `sql_executor.py` — sqlglot SQL policy + read-only execution/caps
  - `validator.py` — schema/scope/evidence/grounding/caveats checks
  - `renderer.py` — deterministic rendered JSON + Markdown
  - `model_gateway.py` — direct `httpx` OpenCode Go client
  - `harness.py` — single loop, budgets, repair loop
  - `prompts.py`, `tool_schemas.py`, `errors.py`
- `backend/app/services/analytics_service.py` — run persistence, in-process
  worker, cancel, startup recovery.
- `backend/app/api/routes/analytics.py` — `/api/analytics/*` endpoints.
- Migration `0002_analytics_agent` — `analytics_runs`, `analytics_evidence`.
- Frontend `/analytics`, `/reports`, `/reports/:runId` live with polling,
  evidence drawer, report view, Markdown export.
- PostgreSQL prerequisites: `retail_agent_ro`, `dataset_metadata`,
  `basket_item_stats`, `basket_pair_stats`.

v1 status doc records: 73 backend tests, 37 frontend tests, lint/build clean;
live full-run 82 s / $0.0102; golden E2E suite still pending.

### v2 design docs (this directory)

All docs written:

- `README.md`
- `01-product-and-scope.md`
- `02-architecture.md`
- `03-model-gateway-and-multi-agent-harness.md`
- `04-analytics-methods.md` (carried forward unchanged semantics)
- `05-data-access-and-sql-policy.md` (carried forward policy + agent boundary)
- `06-guardrails.md`
- `07-observability-and-langfuse.md`
- `08-api-and-ui.md`
- `09-evaluation-harness.md`
- `10-delivery-plan.md`
- `11-implementation-status.md`

No v2 code, dependencies, migrations, or config changes have been applied.

## 2. Current gap: v1 vs v2 target

| Area | Current v1 workspace | v2 target | Code touched in v2 |
| --- | --- | --- | --- |
| Orchestration | `AnalyticsHarness` single loop | LangGraph `StateGraph` with four agents + deterministic guards/routes | New `analytics_agent/graph/`; service/worker integration |
| Agents | One model loop does analysis + report + repair | Data Analyst, Insight Generator, Report Generator, Quality Checker live | New agent contracts/prompts/nodes; remove model `finalize_report` |
| Model gateway | Custom `OpenCodeGoClient` with `httpx` | LiteLLM SDK behind `ModelGateway`; per-agent config, structured/tool calls, usage/cost, no fallback | New `analytics_agent/gateway/`; replace direct client use |
| Guardrails | Distributed in SQL executor, validator, contracts, harness budgets | Versioned `guardrails/` engine, typed decisions, boundary matrix, audit events | New `analytics_agent/guardrails/`; wrappers/events |
| Observability | DB usage fields + Python logs; no traces | Langfuse app-level traces/spans/generations/scores, redacted, fail-open | New `analytics_agent/observability/`; worker/gateway hooks |
| Persistence | `analytics_runs`, `analytics_evidence` | Add version/stage/quality/trace fields, evidence provenance, `analytics_run_events`; LangGraph Postgres checkpoints in `agent_runtime` | New migration `0003_agent_v2`, repository/checkpointer |
| API | v1 endpoints | Same + additive stage/quality/versions/events endpoint | `analytics_service.py`, routes, models |
| UI | v1 workspace/report/history | Add stage timeline, quality badge, evidence provenance; v1 compatibility | Frontend analytics/reports components/tests |
| Evaluation | v1 deterministic pytest; golden suite pending | v1 suite + graph/guardrail/LiteLLM/Langfuse tests + v2 golden/trace gates | `backend/tests/agent/*`, `evals/agent/*`, frontend tests |
| Config/env | v1 `LLM_*`/`AGENT_*` | Add orchestrator/graph/agents/guardrails versions, per-agent caps/overrides, checkpointer, Langfuse/trace content settings | `core/config.py`, `.env.example`, compose docs |

## 3. Runtime deltas to preserve from v1

These v1 runtime decisions remain valid and must be preserved in v2:

- Model variant default `low` (working default from live runs; `high`/`max`
  comparison still pending).
- Per-call model timeout 120 s; wall timeout was 240 s in v1 (v2 target 300 s
  with re-baselined p95 ≤240 s).
- Max output per call 32768 (v1 finalize JSON truncation issue); in v2 per-agent
  output caps apply while Report Generator keeps 32768.
- JSON-string report coercion in v1 finalize; v2 Report Generator structured
  output should validate strict schema (parse/coercion only where explicitly
  safe; reject extra fields).
- Evidence citation dedupe in UI (one chip per evidence ID per finding).
- Weekday reference: Thursday highest; Tet outside days 678; public holiday
  days 18 vs 690.
- Market basket uses precomputed stats; missing stats returns
  `MARKET_BASKET_STATS_MISSING`; no live pair join.
- Numeric grounding accepts absolute magnitude for negative evidence values.

## 4. Phase 0 items to confirm before coding

1. Pinned dependency versions and install footprint for `langgraph`,
   `langgraph-checkpoint-postgres`, `litellm`, `langfuse`.
2. LiteLLM provider mapping/model string/extra headers/`reasoning_effort`
   pass-through for `opencode-go/deepseek-v4.1-flash`.
3. LiteLLM tool call + structured output behavior for all agent contracts;
   normalize/validate response and strip reasoning.
4. LangGraph sync/async execution inside the existing worker and Postgres
   checkpointer schema/connection/retention setup.
5. Langfuse SDK/LangGraph callback behavior, manual generation spans,
   redaction/fail-open/flush.
6. Confirm guardrail rule set and error codes with product/security.

## 5. Suggested next steps

1. Review and accept `docs/agent-v2/` design.
2. Write the implementation plan (per superpowers writing-plans workflow) from
   docs 09/10.
3. Run Phase 0 spikes and record results here (versions, exact LiteLLM mapping,
   LangGraph/Langfuse findings).
4. Implement Phase 1 guardrail/contract foundation; keep v1 tests green.
5. Continue Phases 2–5; do not switch default orchestrator until v2 evaluation
   gates and rollback check pass.

## 6. Known open items

- Full v1 golden evaluation suite is still not implemented; v2 depends on
  completing it as part of Phase 5.
- `high`/`max` variant comparison and model cost/latency baseline for v2 are
  pending live runs.
- Self-hosted Langfuse deployment is documented as an option, not provisioned
  by the default compose; cloud/external endpoint is the baseline assumption.
- Automatic resume from LangGraph checkpoints after restart is reserved
  (`AGENT_RESUME_ON_RESTART=false`); v2 default retains v1
  `WORKER_RESTARTED` recovery behavior until idempotency tests exist.
