# AI Purchasing-Behavior Analyst — v2 Design Docs

Status: **v2 design baseline; not implemented yet**. The implemented MVP and its
runtime deltas are documented in
[`../agent-v1/09-implementation-status.md`](../agent-v1/09-implementation-status.md).  
Target dataset: `retail_vn_online_retail_ii@1.0.0` — loaded in PostgreSQL schema
`retail_vn`  
Primary model: `opencode-go/deepseek-v4.1-flash` — display name **DeepSeek V4.1
Flash 1214**; default variant `low`  
Last updated: 2026-12-27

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

## What is already true in the workspace

The v1 implementation documented in
[`../agent-v1/09-implementation-status.md`](../agent-v1/09-implementation-status.md)
remains the current runtime baseline:

- Backend has a flat `backend/app/analytics_agent/` module with a single
  `AnalyticsHarness` loop, `OpenCodeGoClient` (raw `httpx`), SQL executor,
  validator, renderer, curated tools, prompts, and contracts.
- PostgreSQL has the read-only `retail_agent_ro` role, dataset metadata, basket
  stats, and public `analytics_runs` / `analytics_evidence` tables.
- `/analytics`, `/reports`, and `/reports/:runId` are live.
- There is no LangGraph, LiteLLM, Langfuse, or dedicated guardrail engine yet.
- Guardrails exist as distributed checks in `sql_executor.py`, `validator.py`,
  Pydantic contracts, and harness budget checks.
- The full golden evaluation suite is still pending from v1.

v2 keeps the proven tool definitions, SQL policy, report contract, API routes,
and UI surfaces. It replaces the orchestration, model-gateway, guardrail, and
observability layers and extends persistence and evaluation.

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
| [11-implementation-status.md](11-implementation-status.md) | v2 status (design only), current-code gap analysis, next actions |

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
