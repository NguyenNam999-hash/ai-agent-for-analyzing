# AI Purchasing-Behavior Analyst — v2 Design Docs

Status: **v2 implemented and default (`langgraph_multi_agent`); Phases 0–6
complete through hardening, runbook, live demo, and handoff.** See
[`11-implementation-status.md`](11-implementation-status.md) and the operator
runbook [`12-operations-runbook.md`](12-operations-runbook.md). The frozen v1
baseline remains documented in
[`../agent-v1/09-implementation-status.md`](../agent-v1/09-implementation-status.md).  
Dataset: `retail_vn_online_retail_ii@1.0.0` — loaded in PostgreSQL schema
`retail_vn`  
Primary model: `opencode-go/deepseek-v4.1-flash` — display name **DeepSeek V4.1
Flash 1214**; default variant `low`  
Last updated: 2026-12-29

v2 upgrades the implemented single-loop agent into a bounded multi-agent system.
It introduces:

- **LangGraph** as the explicit, checkpointed multi-agent orchestration runtime;
- **LiteLLM** as the single model-gateway SDK behind a backend-owned interface;
- **Langfuse** as the trace, cost, and quality observability layer;
- a first-party **guardrail engine** enforced at request, model, tool, evidence,
  graph, and report boundaries;
- four live agents: **Data Analyst**, **Insight Generator**, **Report
  Generator**, and **Quality Checker**.

The six purchasing-behavior goals and their exact metric definitions do not
change in v2:

1. **Product preferences** — top products, categories, concentration.
2. **Seasonal behavior** — month, weekday, hour, Tet/holiday context.
3. **Customer segmentation** — high-value, regular, occasional, inactive.
4. **Purchase trends** — increasing/decreasing revenue patterns, YoY.
5. **Anomaly detection** — operational flags and statistical outlier candidates.
6. **Market basket analysis** — product associations with support, confidence, lift.

Dataset facts, schema, and caveats live in [`../dataset.md`](../dataset.md).

## Architecture in one minute

```text
Browser (/analytics, /reports)
        │  REST + polling
        ▼
FastAPI analytics routes
        │
        ▼
Analytics run service ──► PostgreSQL app role
        │                 auth + runs + evidence + events
        ▼
Background worker (in-process, bounded)
        │
        ▼
LangGraph StateGraph (durable Postgres checkpoints)
        ├─ input guardrails
        ├─ Data Analyst Agent ──► curated tools / guarded run_sql
        ├─ Insight Generator Agent
        ├─ Report Generator Agent
        ├─ Quality Checker Agent
        ├─ deterministic guardrails + report validator
        └─ deterministic renderer ──► report JSON / Markdown
        │
        ├─► LiteLLM gateway ──► OpenCode Go / DeepSeek
        ├─► Langfuse tracer (fail-open; redacted by default)
        └─► PostgreSQL retail_agent_ro (retail_vn only, read-only)
```

Core rule, unchanged and strengthened:

> **Agents propose; tools compute; guardrails gate; the validator checks; the
> renderer displays.**

Agents never receive database credentials. Only the Data Analyst Agent may call
data tools. No model output reaches `completed` without passing deterministic
guardrails and the report validator.

## Fixed decisions in v2

| Decision | Choice |
| --- | --- |
| Orchestration | LangGraph `StateGraph` with explicit deterministic routing, persistent Postgres checkpointer, and bounded loops |
| Multi-agent runtime | Live default: Data Analyst → Insight Generator → Report Generator → Quality Checker, plus deterministic guard and validator nodes |
| Agent authority | Data Analyst is the only tool-capable agent; Quality Checker can request repair but cannot override deterministic policy or validation |
| Guardrails | First-party deterministic `guardrails/` engine with typed decisions (`allow`, `allow_with_flags`, `redact`, `repair`, `block`), fail-closed on security checks |
| Model gateway | LiteLLM Python SDK behind backend `ModelGateway`; per-agent pinned model config; no silent fallback |
| Default model | `opencode-go/deepseek-v4.1-flash`, variant `low`; same model for all agents initially, per-agent overrides only through evaluated config |
| Fallback model | None silently; failures surface with stable error codes |
| Observability | Langfuse SDK at app level; fail-open export; redacted content default; no chain-of-thought or secrets |
| Analytics methods | Unchanged from v1 (`tools-v1`); frozen baselines in `04` remain the contract |
| Database access | Unchanged: app role for metadata, `retail_agent_ro` read-only for `retail_vn` only |
| Report contract | `ReportDocument` schema `1.0` remains; internal agent contracts are new and versioned |
| Runtime | In-process daemon worker for v2 baseline; LangGraph checkpointer in app PostgreSQL; no Redis/Celery required |
| UI | Existing `/analytics`, `/reports`, `/reports/:runId`; additive stage/agent progress and evidence provenance |
| Evaluation | v1 golden suite carried forward plus guardrail, agent-boundary, graph, LiteLLM, and Langfuse trace checks |

## Current workspace state

- v2 is implemented in `backend/app/analytics_agent/` (`graph/`, `gateway/`,
  `guardrails/`, `observability/` plus contracts/validator/renderer) and wired
  through `analytics_service.py`, migration `0003_agent_v2`, additive API fields
  and `/events`, and the frontend stage/quality/provenance UI.
- PostgreSQL has read-only `retail_agent_ro`, dataset metadata/stats, public
  `analytics_runs`/`analytics_evidence`/`analytics_run_events`, and
  `agent_runtime` checkpoints.
- `/analytics`, `/reports`, and `/reports/:runId` are live; `/settings` remains
  the only placeholder.
- The frozen legacy `legacy_loop` path (`harness.py`/`model_gateway.py`) remains
  as a documented rollback window path.
- Evaluation harness `evals/agent/` has deterministic L1–L6, golden cases,
  stored trace-enabled 3-rep matrices, and a passing v2/v1 gate baseline.
- Phase 6 runbook, retention/ops CLI, hardening/alerts, live demo artifacts, and
  final test baseline are recorded in `11-implementation-status.md` §10 and
  `12-operations-runbook.md`.

## Document map

| Doc | What it settles |
| --- | --- |
| [01-product-and-scope.md](01-product-and-scope.md) | v2 goals, users, scope/non-goals, success criteria, risks |
| [02-architecture.md](02-architecture.md) | Components, LangGraph topology, persistence, configuration, deployment, ADRs |
| [03-model-gateway-and-multi-agent-harness.md](03-model-gateway-and-multi-agent-harness.md) | LiteLLM gateway, agent contracts, graph state, routing, prompts, budgets, report validation |
| [04-analytics-methods.md](04-analytics-methods.md) | Exact metric definitions, filters, formulas, baseline outputs for all six goals (unchanged from v1) |
| [05-data-access-and-sql-policy.md](05-data-access-and-sql-policy.md) | Read-only role, guarded SQL, tool execution, error taxonomy, policy tests (unchanged policy + v2 agent boundary) |
| [06-guardrails.md](06-guardrails.md) | Guardrail threat model, decision model, boundary matrix, modules, codes, tests |
| [07-observability-and-langfuse.md](07-observability-and-langfuse.md) | Langfuse tracing model, redaction, scores, fail-open behavior, deployment |
| [08-api-and-ui.md](08-api-and-ui.md) | API deltas, persistence migration, run stages/events, UI updates, permissions |
| [09-evaluation-harness.md](09-evaluation-harness.md) | v2 test layers, golden cases, graders, metrics, release gates, model comparison |
| [10-delivery-plan.md](10-delivery-plan.md) | Phased migration from v1, acceptance checklist, risks, rollback |
| [11-implementation-status.md](11-implementation-status.md) | v2 implementation status, phase evidence, final baseline, open items |
| [12-operations-runbook.md](12-operations-runbook.md) | Operator procedures: tracing/keys, dataset reload, retention/backup, rollback, incident response |
| [13-node-flow.md](13-node-flow.md) | Node flow diagram: graph nodes, routing conditions, budgets, hard constraints |

## Recommended reading order

- Product/design review: `01`, `02`, `03`, `06`.
- Security review: `05`, `06`, and the validation/budget sections of `03`.
- Implementation preparation: `03`, `06`, `07`, `08`, `10`.
- Evaluation and cutover: `09`, `10`, `11`.

## Relationship to v1

- `docs/agent-v1/` is frozen as the implemented MVP baseline and historical
  design record.
- `docs/agent-v2/` is the target design for the next implementation.
- v2 uses a new orchestration and model-gateway stack, but it keeps the v1 six
  goal tools, SQL policy, report schema `1.0`, API permissions/envelope, and
  existing UI routes.
- Implementation must not begin until this design is reviewed and accepted;
  the first implementation step is the Phase 0 spike plan in
  [10-delivery-plan.md](10-delivery-plan.md).
