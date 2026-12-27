# 02 — System Architecture (v2)

## 1. Design principles

1. **Evidence first.** Analytics correctness comes from SQL executed against
   `retail_vn`. Agents interpret evidence; they do not create facts or numbers.
2. **One tool-capable agent.** Only the Data Analyst Agent can call curated
   tools or `run_sql`. Every other agent receives typed state and immutable
   evidence references.
3. **Explicit graph, deterministic routing.** LangGraph defines nodes, state,
   and conditional edges. Edge decisions are pure functions of typed state and
   budgets; models cannot choose arbitrary next nodes.
4. **Guardrails at every boundary.** Request, model, tool, evidence, state,
   output, and persistence boundaries pass through versioned guardrails with
   typed decisions and audit events.
5. **Model proposes; tools compute; guardrails gate; validator checks;
   renderer displays.** The Quality Checker Agent can request repair but cannot
   override deterministic validation or policy.
6. **Bounded execution.** Every run has caps on graph steps, model turns, tool
   calls, repairs, follow-ups, wall time, tokens, and cost. Partial output never
   becomes `completed`.
7. **Two database roles.** App metadata uses the existing app role; analytics
   queries use `retail_agent_ro` with SELECT-only access to `retail_vn`.
8. **Observability is fail-open; security is fail-closed.** Langfuse export
   failure never fails an analytical run. Guardrail/internal validation failure
   blocks completion.
9. **Compatibility over redesign.** v2 preserves `ReportDocument` 1.0, tools,
   dataset definitions, API permissions/error envelope, and existing UI routes.

## 2. Component overview

```text
┌───────────────────────────────────────────────────────────────────────────┐
│ React frontend                                                           │
│  /analytics: run controls, stage timeline, report, evidence drawer       │
│  /reports: history, saved report view, export                            │
└──────────────────────────────┬────────────────────────────────────────────┘
                               │ HTTPS + Bearer access token
┌──────────────────────────────▼────────────────────────────────────────────┐
│ FastAPI backend                                                           │
│  analytics routes (auth + analytics:read / analytics:run)                 │
│  analytics run service ──► runs / evidence / events persistence           │
│  background worker (asyncio/threads + concurrency semaphore)              │
└───────────────┬───────────────────────────────────┬───────────────────────┘
                │                                   │
                ▼                                   ▼
┌───────────────────────────────────┐   ┌──────────────────────────────────┐
│ LangGraph orchestrator            │   │ PostgreSQL app role               │
│  typed RunState + Postgres saver  │   │  public auth tables               │
│  input_guard                      │   │  analytics_runs                   │
│  data_analyst                     │   │  analytics_evidence               │
│  evidence_gate                    │   │  analytics_run_events             │
│  insight_generator                │   │  agent_runtime.* checkpoints      │
│  report_generator                 │   └──────────────────────────────────┘
│  quality_checker                  │
│  deterministic_validator          │   ┌──────────────────────────────────┐
│  renderer / finalize              │──►│ Langfuse (optional, fail-open)    │
└───────┬───────────────┬───────────┘   │  traces, spans, generations,      │
        │               │               │  scores, usage, cost              │
        ▼               ▼               └──────────────────────────────────┘
┌───────────────┐  ┌────────────────────────────────────────────────────────┐
│ LiteLLM gateway│ │ Tool runtime (only Data Analyst binding)              │
│ backend SDK    │ │  curated six-goal tools + semantics                   │
│ usage/cost,    │ │  run_sql: sqlglot guard + READ ONLY + caps             │
│ structured out,│ │  evidence store + dedupe cache                         │
│ tool calls     │ └──────────────────────────┬─────────────────────────────┘
└───────┬───────┘                            │ read-only
        ▼                                    ▼
┌───────────────┐               ┌───────────────────────────────────────────┐
│ OpenCode Go / │               │ PostgreSQL retail_agent_ro                 │
│ DeepSeek      │               │  retail_vn schema only, SELECT only        │
└───────────────┘               └───────────────────────────────────────────┘
```

### Component responsibilities

| Component | Responsibility | Must not |
| --- | --- | --- |
| Analytics routes | Validate requests, authenticate, create/get/cancel runs, return status/report/export | Call the model synchronously in the HTTP request |
| Run service | Own DB transactions, enqueue worker, enforce user/global limits, persist events/evidence/report, recover stale runs | Execute SQL with app credentials |
| LangGraph orchestrator | Execute nodes, hold typed state, route by deterministic rules, enforce graph limits, checkpoint state | Let a model select arbitrary nodes; store chain-of-thought |
| Data Analyst Agent | Plan analysis, call curated tools / `run_sql` / semantics, produce evidence-backed analysis summary | Write reports; cite non-existent evidence; bypass SQL policy |
| Insight Generator Agent | Convert evidence into structured, cited insights and limitations; request targeted evidence gaps | Query DB; compute new numbers; invent evidence IDs |
| Report Generator Agent | Assemble `ReportDocument` 1.0 from validated insights and evidence | Claim new facts; alter dataset scope; ignore violations |
| Quality Checker Agent | Semantically review completeness, consistency, caveats, and language; emit `QualityReview` and repair routes | Override deterministic validator; call tools; approve blocked SQL |
| Guardrail engine | Evaluate typed guardrails at boundaries and emit decisions/events | Be bypassed by agent output; silently drop errors |
| Model gateway | LiteLLM adapter: tool/structured calls, per-agent model config, usage/cost, retries, timeouts, secret handling | Silently fall back to another model; log API keys or reasoning content |
| Curated tools | Compute six-goal metrics via versioned, parameterised SQL | Accept raw model SQL fragments; use app session |
| `run_sql` executor | Parse/validate one SELECT, allowlist relations, run read-only with caps | Allow writes, multiple statements, other schemas, or dangerous functions |
| Evidence store | Persist tool args, SQL hash, capped result, status, agent provenance | Store raw reasoning or secrets; mutate previous evidence |
| Deterministic validator | Check report schema, scope, coverage, evidence, numeric grounding, caveats, render specs | Let renderer “fix” wrong numbers; be overridden by Quality Checker |
| Renderer | Build rendered UI view model and Markdown from validated report/evidence | Run SQL or call a model |
| Langfuse tracer | Emit trace/spans/generations/scores/usage with redaction | Fail a run on export error; capture chain-of-thought or secrets |
| Run events store | Keep sanitized node/guardrail/quality event timeline for operators/UI | Store hidden reasoning or raw result payloads |

## 3. Multi-agent topology

### 3.1 Graph nodes

```text
START
  └─► input_guard ──(blocked)──────────────► policy_refusal ──► renderer/finalize
        │
        └─(allow)─► data_analyst ◄───────────────────────────────┐
                        │                                         │
                        ▼                                         │
                  evidence_gate ──(needs data)───────────────────┤
                        │ (complete)                              │
                        ▼                                         │
                  insight_generator ──(needs evidence)────────────┤
                        │ (valid)                                 │
                        ▼                                         │
                  insight_guard ──(invalid, retry)──► insight_generator
                        │ (valid)                                 │
                        ▼                                         │
                  report_generator ◄──────────────┐               │
                        │                        │               │
                        ▼                        │ (revise)      │
                  quality_checker ───────────────┘               │
                        │ (pass)                                   │
                        ▼                                         │
                  deterministic_validator ──(violations, repair)──┤
                        │ (valid)                                  │
                        ▼                                         │
                      renderer ──► finalize ──► END               │
                                                                  │
  Any node: cancel/timeout/budget/guardrail block ──► fail/cancel ┘
```

`policy_refusal` handles explicit write/exfiltration intent safely without
calling tools; ordinary analytical questions continue through the graph.

### 3.2 Agent permission matrix

| Node / agent | Model call | Data tools | SQL/curated | Can read evidence | Can write evidence | Can emit report | Final authority |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `input_guard` | No | No | No | No | No | No | Structural request gate |
| Data Analyst | Yes | Yes | Yes (guarded) | Yes | Yes, via tool runtime | No | No |
| Insight Generator | Yes | No | No | Yes (read-only) | No | Internal `InsightSet` only | No |
| Report Generator | Yes | No | No | Yes (read-only) | No | `ReportDocument` draft | No |
| Quality Checker | Yes | No | No | Yes (read-only) | No | `QualityReview` only | Advisory/repair trigger, not override |
| `deterministic_validator` | No | No | No | Yes | No | No | Final report acceptance |
| `renderer` | No | No | No | Yes | No | Rendered output | Deterministic only |
| LiteLLM gateway | N/A | No | No | Prompt contents only | No | No | Transport/model policy |
| Guardrail engine | No | No | No | Guardrail input only | Events only | No | Security/structural gate |

Agent node names are stable identifiers recorded in events/evidence:

- `data_analyst`
- `insight_generator`
- `report_generator`
- `quality_checker`

### 3.3 Deterministic routing

Routing functions are pure Python functions over `RunState` and budget counters:

| Router | Allowed next nodes | Rule |
| --- | --- | --- |
| `route_after_input_guard` | `data_analyst`, `policy_refusal`, `fail` | Blocked structural/policy request goes to refusal or fail |
| `route_after_data_analyst` | `evidence_gate`, `data_analyst` | `AnalysisComplete` or budget-limited follow-up tool loop |
| `route_after_evidence_gate` | `insight_generator`, `data_analyst`, `fail` | Full mode needs each goal evidenced or deterministically unavailable; incomplete with budget routes back |
| `route_after_insight` | `report_generator`, `data_analyst`, `insight_generator`, `fail` | Valid insights → report; evidence gaps → follow-up; schema/grounding retry bounded |
| `route_after_report` | `quality_checker`, `report_generator`, `fail` | Draft schema/guardrail failure routes back within repair cap |
| `route_after_quality` | `deterministic_validator`, `report_generator`, `insight_generator`, `data_analyst`, `fail` | Pass → validator; revise → validated `suggested_route`; block/budget exhausted → fail |
| `route_after_validator` | `renderer`, `report_generator`, `insight_generator`, `data_analyst`, `fail` | Valid → render; violations map to repair route within cap |
| `route_after_renderer` | `finalize`, `fail` | Renderer failure is internal fail |

No model output can name an arbitrary next node. Model-proposed repairs are
validated against the route allowlist by the guardrail engine.

## 4. Request lifecycle

```text
POST /api/analytics/runs
  ├─ auth + permission analytics:run
  ├─ validate body, dataset readiness, user/global limits
  ├─ INSERT analytics_runs(status=queued, v2 version fields)
  └─ 202 {run_id, status}
          │
          ▼ worker thread picks queued run
  UPDATE run status=running, started_at, current_node=input_guard
  Create LangGraph thread config {thread_id: run_id}
  Build initial RunState from request + static dataset card
  Invoke compiled graph with:
    - callbacks: Langfuse CallbackHandler (if enabled)
    - configurable.thread_id=run_id
    - recursion_limit=AGENT_MAX_GRAPH_STEPS
  Each node:
    - check cancel / wall clock / budgets via graph wrapper
    - run node-specific guardrails
    - call LiteLLM gateway (agents) or deterministic functions
    - record analytics_run_events + Langfuse span
  On valid report:
    - deterministic validator passes
    - renderer builds rendered JSON + Markdown
    - persist report/rendered/markdown; status=completed
  On failure/cancel:
    - persist sanitized error code/message; status=failed/cancelled
    - checkpoint history retained for debugging
```

Public run states remain `queued`, `running`, `completed`, `failed`,
`cancelled`. Internal `current_node` / stage is exposed additively for UI
progress and events. `validating`/`rendering` are represented as internal
stages; API status stays `running` until terminal.

Only a saved, guardrail- and validator-approved report moves a run to
`completed`.

## 5. State and persistence

### 5.1 LangGraph state (`RunState`)

`RunState` is a typed, JSON/Pydantic-serializable object persisted by the
LangGraph checkpointer. Large evidence payloads stay in `analytics_evidence`;
state holds evidence IDs and compact summaries only.

| Field group | Contents |
| --- | --- |
| `request` | `run_id`, `user_id`, `mode`, `question`, `language`, `dataset_version`, `as_of_date` |
| `versions` | `graph_version`, `agents_version`, `guardrails_version`, `prompt_version`, `tools_version`, `report_schema_version`, per-agent model config |
| `budget` | model turns, tool calls, input/output tokens, cost, started_at, per-agent turn counts, repair/follow-up counts |
| `plan` | goals to analyze, focus constraints, policy flags from input guard |
| `evidence_refs` | ordered evidence IDs, compact metadata index, goal-to-evidence map |
| `analysis` | `AnalysisComplete` result from Data Analyst, including goal status/unavailable reasons |
| `insights` | validated `InsightSet` or `None` |
| `draft_report` | validated-shape `ReportDocument` draft or `None` |
| `quality_review` | `QualityReview` or `None` |
| `validation` | latest validator violations/summary |
| `guardrail_events` | bounded list of recent decisions (full audit in `analytics_run_events`) |
| `route_history` | bounded list of `(from_node, to_node, reason_code)` |
| `final` | terminal status, report/rendered ids, error code |

Reducers append bounded lists; large evidence never enters checkpointer state.
No hidden reasoning/chain-of-thought fields are allowed in state or
serialization.

### 5.2 Checkpointer and recovery

- Use LangGraph `PostgresSaver` / `AsyncPostgresSaver` (matching worker
  execution mode) with a dedicated schema `agent_runtime` in app PostgreSQL,
  created by the app role on startup or a migration-owned schema setup.
- `thread_id = run_id`; checkpoints are retained for audit/time-travel/debug.
- Add a retention/pruning job (configurable days/count) so checkpoints do not
  grow without bound.
- v2 default startup recovery follows v1: orphaned `queued`/`running` runs are
  marked `failed` with `WORKER_RESTARTED`; checkpoints remain inspectable.
  Automatic resume from latest checkpoint is a post-v2 option (`AGENT_RESUME_ON_RESTART`
  reserved, default false) and must add idempotency tests before enabling.
- Checkpoint tables are runtime state, not exposed through public APIs.

### 5.3 Application tables (migration `0003_agent_v2`)

#### `analytics_runs` (existing + additive columns)

| New column | Type | Notes |
| --- | --- | --- |
| `graph_version` | `VARCHAR(32)` | Nullable for v1 rows; e.g. `graph-v2` |
| `agents_version` | `VARCHAR(32)` | e.g. `agents-v2` |
| `guardrails_version` | `VARCHAR(32)` | e.g. `guardrails-v2` |
| `current_agent` | `VARCHAR(48)` | Nullable; latest agent/node stage |
| `model_call_count` | `INTEGER` | Default 0 |
| `repair_count` | `INTEGER` | Default 0; quality + validator repairs |
| `followup_count` | `INTEGER` | Default 0; evidence follow-ups |
| `quality_verdict` | `VARCHAR(16)` | `pass`, `revise`, `block`, or null |
| `langfuse_trace_id` | `VARCHAR(128)` | Nullable; set when Langfuse trace created |

Existing columns remain; v1 rows have null/default v2 fields. `model_provider`,
`model_id`, `model_variant` record the primary/default agent model; per-agent
model choices are recorded in events/trace metadata.

#### `analytics_evidence` (existing + additive columns)

| New column | Type | Notes |
| --- | --- | --- |
| `agent_name` | `VARCHAR(48)` | `data_analyst` for tool evidence |
| `node_name` | `VARCHAR(48)` | Node that produced evidence |

Existing immutability and `(run_id, seq)` uniqueness remain. Evidence is never
overwritten; retries add rows or reuse cached `evidence_id`.

#### `analytics_run_events` (new)

| Column | Type | Notes |
| --- | --- | --- |
| `id` | `UUID` PK | Event id |
| `run_id` | `UUID` FK `analytics_runs` `ON DELETE CASCADE` | |
| `seq` | `INTEGER` | Unique per run |
| `event_type` | `VARCHAR(32)` | `node_started`, `node_completed`, `guardrail_decision`, `quality_review`, `route`, `model_call`, `error` |
| `node_name` | `VARCHAR(48)` | Nullable |
| `agent_name` | `VARCHAR(48)` | Nullable |
| `code` | `VARCHAR(64)` | Nullable stable code |
| `decision` | `VARCHAR(24)` | Nullable: `allow`, `allow_with_flags`, `redact`, `repair`, `block` |
| `severity` | `VARCHAR(16)` | Nullable: `info`, `warning`, `error`, `critical` |
| `payload` | `JSONB` | Capped sanitized detail; no prompts/CoT/secrets by default |
| `elapsed_ms` | `INTEGER` | Nullable |
| `created_at` | `TIMESTAMPTZ` | |

Indexes: `(run_id, seq)`, `(event_type, created_at)`. Events are append-only and
capped/sanitized.

## 6. Model, tool, and DB connections

1. **App session** (`DATABASE_URL`): auth, run metadata, evidence, run events,
   LangGraph checkpoints (`agent_runtime` schema).
2. **Analytics read-only engine** (`AGENT_DATABASE_URL`): `retail_agent_ro`,
   SELECT only on `retail_vn`, session read-only, statement/lock timeouts.
3. **LiteLLM gateway**: outbound HTTPS to OpenCode Go provider with API key
   from backend environment; no DB access.
4. **Langfuse SDK**: outbound HTTPS to configured Langfuse host; receives
   redacted trace data only; no DB credentials.

No tool receives a connection string. Tool SQL uses the `AnalyticsExecutor`
guardrails from doc 05. LiteLLM credentials exist only in the gateway process
environment and never enter state, evidence, logs, or Langfuse.

## 7. Backend module layout

The v1 implementation is flat in `backend/app/analytics_agent/`; v2 keeps the
same package and adds cohesive subpackages:

```text
backend/app/analytics_agent/
  config.py                  # v2 settings boundary (new or moved from core config)
  contracts.py               # ReportDocument 1.0 + tool args + agent contracts
  prompts.py                 # versioned per-agent prompt builders (prompt-v2)
  errors.py                  # RunFailure / ToolError / guardrail errors
  tools.py                   # curated six-goal tools (unchanged behavior)
  tool_schemas.py            # OpenAI-compatible tools, allowlist per agent
  sql_executor.py            # guarded SQL; v1 policy preserved
  validator.py               # deterministic report validation (extended entry points)
  renderer.py                # rendered UI blocks + Markdown
  gateway/
    __init__.py
    base.py                  # ModelGateway protocol/dataclasses
    litellm_gateway.py       # LiteLLM SDK adapter, structured/tool calls
    pricing.py               # versioned price table + cost calculation
  graph/
    __init__.py
    state.py                 # RunState, reducers, stage enum
    builder.py               # StateGraph wiring + compile with checkpointer
    routing.py               # deterministic conditional edges
    checkpointer.py          # Postgres saver/schema setup (or adapter)
    nodes/
      input_guard.py
      data_analyst.py
      insight_generator.py
      report_generator.py
      quality_checker.py
      validate.py
      render.py
      refusal.py
      finalize.py
  guardrails/
    __init__.py
    engine.py                # GuardrailEngine + decision model + event emission
    request.py
    model.py
    tool.py
    evidence.py
    graph.py
    content.py
    report.py
  observability/
    __init__.py
    langfuse_tracer.py       # trace/span/score helpers + redaction hooks
    redaction.py
  repository.py              # persistence for runs/evidence/events/reports
  worker.py                  # in-process async/thread executor + semaphore
backend/app/api/routes/analytics.py
backend/app/services/analytics_service.py
backend/migrations/versions/0003_agent_v2.py
```

The v1 `harness.py` remains during phased migration/rollback only; after v2
cutover it is either removed or kept frozen as a legacy module that is not
routed by default.

## 8. Configuration

v1 variables remain unless noted. New/changed v2 settings:

| Variable | Default | Purpose |
| --- | --- | --- |
| `AGENT_ENABLED` | `false` (local `.env` sets `true`) | Feature gate |
| `AGENT_ORCHESTRATOR` | `langgraph_multi_agent` | `langgraph_multi_agent` live default; `legacy_loop` only during migration rollback |
| `AGENT_GRAPH_VERSION` | `graph-v2` | Graph topology/build version |
| `AGENT_AGENTS_VERSION` | `agents-v2` | Agent prompts/contracts version |
| `AGENT_GUARDRAILS_VERSION` | `guardrails-v2` | Guardrail rule set version |
| `AGENT_GUARDRAIL_MODE` | `enforce` | `enforce` or `shadow` for non-security rules only; security rules always enforce |
| `AGENT_PROMPT_VERSION` | `prompt-v2` | Per-agent prompt package version |
| `AGENT_TOOLS_VERSION` | `tools-v1` | Existing tool/template version |
| `AGENT_DATABASE_URL` | unset | `retail_agent_ro` DSN |
| `AGENT_DATASET_VERSION` | `retail_vn_online_retail_ii@1.0.0` | Dataset marker |
| `LLM_PROVIDER` | `opencode-go` | Recorded provider id |
| `LLM_MODEL` | `deepseek-v4.1-flash` | Primary model id |
| `LLM_BASE_URL` | `https://opencode.ai/inference/go/openai/v1` | Provider endpoint |
| `LLM_API_KEY` | unset | Provider key; never logged |
| `AGENT_MODEL_VARIANT` | `low` | Default reasoning effort variant |
| `AGENT_AGENT_MODEL_OVERRIDES` | unset/empty JSON | Optional per-agent model/variant overrides; validated against allowlist; recorded per run |
| `AGENT_MODEL_TIMEOUT_SECONDS` | `120` | Single model call timeout |
| `AGENT_MODEL_MAX_RETRIES` | `2` | Transport retries (429/5xx/timeout) |
| `AGENT_MAX_MODEL_TURNS` | `32` | Total model turns across graph |
| `AGENT_MAX_DATA_ANALYST_TURNS` | `16` | Data Analyst call cap |
| `AGENT_MAX_INSIGHT_TURNS` | `4` | Insight Generator call cap |
| `AGENT_MAX_REPORT_TURNS` | `4` | Report Generator call cap |
| `AGENT_MAX_QUALITY_TURNS` | `4` | Quality Checker call cap |
| `AGENT_MAX_GRAPH_STEPS` | `60` | LangGraph `recursion_limit` safety cap |
| `AGENT_MAX_TOOL_CALLS` | `30` | Total tool calls; Data Analyst only |
| `AGENT_MAX_REPAIRS` | `3` | Total quality/validator repair loops |
| `AGENT_MAX_EVIDENCE_FOLLOWUPS` | `2` | Insight→Data Analyst follow-up loops |
| `AGENT_RUN_TIMEOUT_SECONDS` | `300` | Wall-clock cap per run |
| `AGENT_MAX_INPUT_TOKENS_PER_RUN` | `300000` | Input token budget |
| `AGENT_MAX_OUTPUT_TOKENS_PER_CALL` | `32768` | Global per-call output cap |
| `AGENT_MAX_OUTPUT_TOKENS_DATA_ANALYST` | `16384` | Per-agent cap |
| `AGENT_MAX_OUTPUT_TOKENS_INSIGHT` | `8192` | Per-agent cap |
| `AGENT_MAX_OUTPUT_TOKENS_REPORT` | `32768` | Per-agent cap |
| `AGENT_MAX_OUTPUT_TOKENS_QUALITY` | `8192` | Per-agent cap |
| `AGENT_RUN_COST_LIMIT_USD` | `0.05` | Run cost cap |
| `AGENT_MAX_RESULT_BYTES` | `65536` | Tool payload cap |
| `AGENT_SQL_TIMEOUT_MS` | `5000` | SQL statement timeout |
| `AGENT_SQL_MAX_ROWS` | `200` | SQL row cap |
| `AGENT_MAX_CONCURRENT_RUNS` | `2` | Worker concurrency |
| `AGENT_MAX_ACTIVE_RUNS_PER_USER` | `1` | Per-user active run cap |
| `AGENT_MAX_RUNS_PER_HOUR_PER_USER` | `10` | Per-user hourly cap |
| `AGENT_CHECKPOINTER` | `postgres` | `postgres` runtime; `memory` only tests |
| `AGENT_RESUME_ON_RESTART` | `false` | Reserved; false keeps v1 recovery behavior |
| `LANGFUSE_ENABLED` | `false` | Enable trace export |
| `LANGFUSE_PUBLIC_KEY` | unset | Langfuse public key |
| `LANGFUSE_SECRET_KEY` | unset | Langfuse secret key; never logged |
| `LANGFUSE_HOST` / `LANGFUSE_BASE_URL` | provider default | Langfuse cloud or self-hosted URL; local `.env` uses quoted `LANGFUSE_BASE_URL`; normalize to SDK `host` |
| `LANGFUSE_ENVIRONMENT` | `development` | Trace environment tag |
| `LANGFUSE_SAMPLE_RATE` | `1.0` | Trace sampling; 0.0–1.0 |
| `AGENT_TRACE_CONTENT_MODE` | `redacted` | `metadata`, `redacted`, `full` |
| `LITELLM_TELEMETRY` | `false` | Disable external LiteLLM telemetry |
| `AGENT_CHECKPOINT_RETENTION_DAYS` | `30` | Checkpoint pruning policy |

Exact LiteLLM model-string mapping and variant pass-through are confirmed in
the Phase 0 spike and recorded in `docs/agent-v2/11-implementation-status.md`
when implemented.

## 9. Deployment

Baseline `docker compose` remains database + backend + frontend. v2 adds no
mandatory extra container:

- Backend image adds Python packages: pinned `langgraph`,
  `langgraph-checkpoint-postgres`, `litellm`, `langfuse` (and version-required
  LangChain core package). Pin exact versions during Phase 0 and record them in
  the run environment digest.
- Backend environment receives app DB, read-only agent DSN, provider key,
  and optional Langfuse credentials via env/secret injection.
- LangGraph checkpoint tables live in app PostgreSQL schema `agent_runtime`
  created with app-role permissions.
- Langfuse is external/cloud by default. An optional self-hosted Langfuse
  deployment (v4 requires web, worker, AI gateway, ClickHouse, MinIO, Redis,
  Postgres; roughly 4 cores / 16 GiB / 100 GiB minimum) is an operator profile
  outside the default demo compose and is documented only as an option.
- Optionally, an operator can later put a LiteLLM Proxy in front of providers
  for centralized keys/spend; the backend `ModelGateway` contract keeps this a
  transport change, not an agent change. It is not required for v2.

Production notes:

- Set provider and Langfuse keys via secrets; rotate independently.
- Keep Langfuse behind access control; default `redacted` content mode.
- Alert on guardrail blocks, SQL policy violations, model error rate, cost, and
  checkpoint table growth.
- Keep `AGENT_ENABLED` as a kill switch; `AGENT_GUARDRAIL_MODE` can shadow only
  non-security heuristics, never SQL/report/security guards.

## 10. Architecture decisions

| ADR | Decision | Reason | Trade-off |
| --- | --- | --- | --- |
| ADR-01 | LangGraph explicit multi-agent graph | Clear nodes, typed state, deterministic routing, checkpoint/replay, testability | New dependency and graph state management |
| ADR-02 | Four agents live; deterministic validator final | Separate analysis, interpretation, composition, and review; preserve safety | Extra model calls/latency; more contracts |
| ADR-03 | Only Data Analyst has tools | Least privilege; limits prompt injection/SQL blast radius | Follow-up requires graph routing back to Data Analyst |
| ADR-04 | LiteLLM SDK behind `ModelGateway` | Unified model API, structured/tool calls, usage/cost, provider portability | LiteLLM behavior/config must be pinned and spikes tested |
| ADR-05 | No silent model fallback | v1 reproducibility/safety invariant | Provider failure fails run rather than silently changing model |
| ADR-06 | Langfuse app-level tracing, fail-open | End-to-end graph/agent/tool visibility; export never breaks analysis | External dependency/credentials; redaction work |
| ADR-07 | First-party deterministic guardrails | Evidence-bound checks and security cannot be delegated to prompt-only guards | Engineering effort; must maintain rule/version/tests |
| ADR-08 | Report schema 1.0 and tools unchanged | Preserve product/API/UI/eval compatibility and frozen math | Internal agent contracts must map into existing report shape |
| ADR-09 | Postgres checkpointer + app events | Durable graph state and operator audit without Redis | More DB writes/storage; retention needed |
| ADR-10 | In-process worker stays v2 baseline | Matches v1 deployment; no new queue infrastructure | Restart loses in-flight work; multi-replica worker is later work |
| ADR-11 | Trace content redacted by default | Avoid secret/PII/reasoning leakage in external observability | Less debugging detail until explicitly enabled in dev |
