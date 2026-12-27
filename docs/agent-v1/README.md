# AI Purchasing-Behavior Analyst — Design Docs

Status: **implemented MVP** (backend, DB prerequisites, frontend, tests) — see
[09-implementation-status.md](09-implementation-status.md) for runtime deltas
from this design baseline and what remains (notably the golden eval suite).  
Target dataset: `retail_vn_online_retail_ii@1.0.0` — loaded in PostgreSQL schema
`retail_vn`  
Target model: `opencode-go/deepseek-v4.1-flash` — display name **DeepSeek V4.1
Flash 1214**; working default variant `low`  
Last updated: 2026-12-25

This folder specifies the AI agent that answers purchasing-behavior questions
and produces a complete six-goal analysis for the Vietnam-localised Online
Retail II benchmark.

## The six goals

1. **Product preferences** — top products, categories, concentration.
2. **Seasonal behavior** — month, weekday, hour, Tet/holiday context.
3. **Customer segmentation** — high-value, regular, occasional, inactive.
4. **Purchase trends** — increasing/decreasing revenue patterns, YoY.
5. **Anomaly detection** — operational flags and statistical outlier candidates.
6. **Market basket analysis** — product associations with support, confidence, lift.

Dataset facts, schema, and caveats live in
[`../dataset.md`](../dataset.md). Read that first if you are new to the data.

## Architecture in one minute

```text
Browser (/analytics, /reports)
        │  REST + polling
        ▼
FastAPI routes  ──►  analytics run service  ──►  PostgreSQL (app_user)
        │                 │                         auth + run metadata
        │                 ▼
        │           Agent harness (orchestrator)
        │                 │
        │       ┌─────────┴──────────┐
        │       ▼                    ▼
        │  Model gateway       Tool registry
        │  DeepSeek V4.1       ├─ curated analytics tools (SQL templates)
        │  Flash 1214          ├─ guarded read-only run_sql
        │                      └─ finalize_report validator
        │                             │
        │                             ▼
        │                  PostgreSQL (retail_agent_ro)
        │                  retail_vn schema only, read-only
        ▼
Deterministic report renderer ──► report JSON / Markdown
```

Key rule: **the model proposes, tools compute, the validator checks, and the
renderer displays.** The model never receives database credentials and never
supplies unverified numbers as facts.

## Fixed decisions in this design

| Decision | Choice |
| --- | --- |
| Model | `opencode-go/deepseek-v4.1-flash`, working variant `low` (high/max benchmark pending), pinned per run |
| Fallback model | None silently; a failed run reports the error |
| Core analysis | Curated deterministic tools for each of the six goals |
| Flexible follow-up | `run_sql`, read-only, single `SELECT`, 5 s timeout, 200-row cap |
| Database access | Dedicated role `retail_agent_ro`; grants only on `retail_vn` |
| Report contract | Schema-validated JSON; every numeric claim cites an evidence id |
| Rendering | Backend/frontend renders tables/charts from evidence, not model arrays |
| Runtime | Async run + polling; single-container concurrency limit for v1 |
| Evaluation | Golden suite + deterministic graders; live-model eval before release |
| UI | Reuse `/analytics` and `/reports` placeholder routes in the existing app |

## What is already true in the workspace

- PostgreSQL `app_db`, schema `retail_vn`:
  - `fact_invoice_lines`: 1,044,848 rows
  - `v_sales_lines`: 1,015,072 clean sale lines, 39,517 invoices
  - `v_invoice_sales_summary`: 39,517 invoices
  - `dim_products`: 5,131; `dim_customers`: 5,942; `dim_calendar`: 739
- Clean sales baseline: 591,028,663,200 VND across 2020-12-01..2022-12-09;
  5,852 identified customers; 226,882 guest lines.
- Existing backend is FastAPI with SQLAlchemy sync sessions, auth routes,
  Bearer access tokens, and permission dependency helpers.
- Existing frontend is React 19 + React Router; `/analytics` and `/reports` are
  placeholders ready to be wired.
- Before agent tools run, Phase 1 must add: the `retail_agent_ro` read-only
  role; `retail_vn.dataset_metadata`; and precomputed
  `basket_pair_stats`/`basket_item_stats` tables. A live PostgreSQL pair join
  takes ~35 s, so `market_basket` must read the precomputed tables instead of
  running that join inside the agent.
- Implemented MVP includes DB role/stats metadata, analytics agent module,
  endpoints, `/analytics` and `/reports` UI, and automated tests. See
  [09-implementation-status.md](09-implementation-status.md). The full golden
  eval suite is still pending.

## Document map

| Doc | What it settles |
| --- | --- |
| [01-product-and-scope.md](01-product-and-scope.md) | Problem, users, requirements, non-goals, success criteria, open decisions |
| [02-architecture.md](02-architecture.md) | Components, request lifecycle, persistence, config, deployment |
| [03-model-and-harness.md](03-model-and-harness.md) | Model profile, loop, prompt, context, tool contracts, budgets, report validator |
| [04-analytics-methods.md](04-analytics-methods.md) | Exact definitions, filters, formulas, baseline outputs for all six goals |
| [05-data-access-and-sql-policy.md](05-data-access-and-sql-policy.md) | Read-only role, guarded SQL, tool execution, error taxonomy, tests |
| [06-api-and-ui.md](06-api-and-ui.md) | FastAPI endpoints, DB tables, SSE/polling, permissions, frontend screens |
| [07-evaluation-harness.md](07-evaluation-harness.md) | Golden questions, expected values, graders, metrics, CI gates, model comparison |
| [08-delivery-plan.md](08-delivery-plan.md) | Build phases, acceptance checklist, risks, first spike, decisions needed |
| [09-implementation-status.md](09-implementation-status.md) | What was built, verified metrics, runtime deltas from design, remaining work |

## Recommended reading order

- Product/design review: `01`, `02`, `03`, `04`.
- Implementation preparation: `05`, `06`, `07`, `08`.
- Security review: `05` plus the validation/guardrail sections of `03`.

## Confirmed decisions and remaining eval work

The five decisions originally listed here (provider access, modes, language,
in-process runtime, shared workspace roles) were confirmed by the user; the
MVP implements the recommended defaults. The full golden evaluation suite and
the `high`/`max` variant comparison remain next steps; see
[09-implementation-status.md](09-implementation-status.md).
