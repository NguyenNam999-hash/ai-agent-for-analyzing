# 02 — System Architecture

## 1. Design principles

1. **Evidence first.** Analytics correctness comes from SQL executed against
   `retail_vn`, not from model memory. The model chooses tools, compares
   results, and explains them.
2. **Curated core, flexible edges.** The six benchmark goals use deterministic
   parameterised tools with known SQL. `run_sql` covers follow-up questions.
3. **Two database roles.** The app writes run metadata with the existing app
   role. Analytical queries use a separate read-only role.
4. **Structured output.** The model calls a terminal `finalize_report` tool
   with a validated JSON report. A deterministic renderer turns evidence into
   tables/charts.
5. **Bounded execution.** Every run has caps on steps, tool calls, SQL time,
   result rows, wall time, tokens, and cost; partial output never masquerades
   as a complete analysis.
6. **Small blast radius.** No arbitrary code execution, no internet tools, no
   writes to analytics tables, no shell access from the agent.

## 2. Component overview

```text
┌──────────────────────────────────────────────────────────────────────┐
│ React frontend                                                        │
│  /analytics: run form, live status, report viewer, evidence drawer   │
│  /reports: run history, saved report view, Markdown export           │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ HTTPS + Bearer access token
┌───────────────────────────────▼──────────────────────────────────────┐
│ FastAPI backend                                                      │
│  analytics routes (auth + permission analytics:read/run)             │
│  analytics run service ──► run/evidence/report persistence            │
│  background run executor (asyncio + concurrency semaphore)            │
└───────────────┬───────────────────────────────────┬──────────────────┘
                │                                   │
                ▼                                   ▼
┌───────────────────────────────┐      ┌────────────────────────────────┐
│ Agent harness                 │      │ App PostgreSQL role (app_user) │
│  prompt builder               │      │  public auth tables            │
│  loop / budget controller     │      │  analytics_runs / evidence /   │
│  context manager              │      │  reports (new migrations)      │
│  tool registry                │      └────────────────────────────────┘
│  report validator + repair    │
└───────┬───────────────┬───────┘
        │               │
        ▼               ▼
┌───────────────┐  ┌─────────────────────────────────────────────────────┐
│ Model gateway │  │ Tool runtime                                        │
│ OpenCode Go   │  │  curated analytics tools (templates, bound params)  │
│ deepseek-v4.1 │  │  run_sql: sqlglot guard + wrapper + read-only pool   │
│ -flash        │  │  finalize_report: schema + grounding validation     │
└───────────────┘  └───────────────────────────┬─────────────────────────┘
                                               │ read-only
                                               ▼
                                   ┌──────────────────────────────┐
                                   │ PostgreSQL retail_agent_ro   │
                                   │  retail_vn schema only       │
                                   │  views, dims, fact           │
                                   └──────────────────────────────┘
```

### Component responsibilities

| Component | Responsibility | Must not |
| --- | --- | --- |
| Analytics routes | Validate request, authenticate, create/get/cancel runs, return status/report/export | Run the model synchronously in the HTTP request |
| Run service | Create run rows, enqueue in-process worker, enforce per-user/concurrency limits, persist evidence/report, recover stale runs | Execute SQL with app credentials |
| Harness orchestrator | Build prompt context, call model, dispatch tool calls, enforce budgets, run validator/repair loop | Trust model text as fact; expose raw chain-of-thought |
| Model gateway | Provider-specific chat + tool-call adapter; retries; token/cost accounting; pinned model/variant | Silently fall back to another model; log API keys |
| Curated tools | Compute six-goal baseline metrics via versioned SQL templates and bound parameters | Accept raw SQL fragments from the model |
| `run_sql` executor | Parse/validate single `SELECT`, enforce allowlist, run under time/row caps in read-only transaction | Allow writes, multiple statements, other schemas, or dangerous functions |
| Evidence store | Persist tool args, SQL/hash, compact result, metadata, status | Store raw model reasoning/chain-of-thought |
| Report validator | Schema, dataset version, six-goal coverage, evidence references, claim grounding | Let the renderer "fix" wrong numbers |
| Renderer | Format validated report, tables, charts, Markdown from evidence references | Run SQL or call the model |

## 3. Request lifecycle

```text
POST /api/analytics/runs
  │
  ├─ auth: Bearer access token → current user
  ├─ permission: analytics:run
  ├─ validate body: mode, question, language (+ limits)
  ├─ check dataset version marker in DB / config
  ├─ check active-run limits (user, global)
  └─ INSERT analytics_runs(status=queued) → 202 {run_id, status}
          │
          ▼ (in-process worker picks queued run)
  UPDATE run status=running, started_at
  Build initial messages:
    system prompt (static)
    tool schemas (static)
    compact semantic catalog (static)
    user request (dynamic)
          │
  ┌───────┴───────────────────────────────────────────────────────┐
  │ Agent loop (max 24 steps / 30 tool calls / 180 s / token cap)│
  │                                                               │
  │  model.complete(messages, tools)                              │
  │        │                                                      │
  │        ├─ tool calls → validate args → execute → store evidence
  │        │               → append compact tool message          │
  │        ├─ finalize_report → validate                          │
  │        │       ├─ valid → completed                           │
  │        │       └─ invalid → append error → repair (max 2)     │
  │        └─ no tool call → reminder once → then fail budget     │
  └───────┬───────────────────────────────────────────────────────┘
          │
  Save report JSON + rendered Markdown; status=completed
  Client polls GET /api/analytics/runs/{id} until terminal state
```

A run has one of these terminal states: `completed`, `failed`, `cancelled`.
Sub-status for validation failure is in `error_code`; the run never returns a
partial draft as `completed`.

## 4. Modes and orchestration

### `full`

- The run service creates the default request if `question` is omitted:
  "Analyze purchasing behavior for all six goals using the retail_vn
  benchmark. Follow the report contract and state data limitations."
- The system prompt requires the model to call each of the six curated tools
  at least once before finalizing (or mark a goal `insufficient_data` with a
  reason if the tool fails deterministically).
- Report validation requires all six goal keys with statuses other than
  `not_requested`.

### `question`

- The user question is passed as-is (trimmed, length checked).
- The model may call any curated tool or `run_sql`, then finalize.
- All six keys must exist in the report, but unrelated sections use
  `not_requested` with empty findings, or a short note when relevant.
- SQL guard and evidence rules are identical to `full`.

## 5. Persistence model

The app role writes run metadata in `public` (consistent with existing auth
tables). Proposed Alembic migration adds:

### `analytics_runs`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | `UUID` PK | Run identifier |
| `created_by` | `UUID` FK `users.id` | Owner; `ON DELETE RESTRICT` |
| `mode` | `VARCHAR(16)` | `full` or `question` |
| `question` | `TEXT` | Effective question (default expanded server-side) |
| `language` | `VARCHAR(8)` | `en`, `vi`, or `auto` resolved value |
| `status` | `VARCHAR(16)` | `queued`, `running`, `completed`, `failed`, `cancelled` |
| `dataset_version` | `VARCHAR(64)` | `retail_vn_online_retail_ii@1.0.0` |
| `model_provider` | `VARCHAR(32)` | `opencode-go` |
| `model_id` | `VARCHAR(64)` | `deepseek-v4.1-flash` |
| `model_variant` | `VARCHAR(16)` | `high` (etc.) |
| `prompt_version` | `VARCHAR(32)` | Prompt/template version |
| `tools_version` | `VARCHAR(32)` | Tool registry/template version |
| `report_schema_version` | `VARCHAR(16)` | `1.0` |
| `step_count` | `INTEGER` | Number of model turns |
| `tool_call_count` | `INTEGER` | All tool invocations |
| `input_tokens` | `INTEGER` | Sum input tokens |
| `cached_input_tokens` | `INTEGER` | Cache-read tokens if provider reports |
| `output_tokens` | `INTEGER` | Sum output tokens |
| `cost_usd` | `NUMERIC(10,6)` | Computed from versioned price table |
| `error_code` | `VARCHAR(48)` | Nullable stable code |
| `error_message` | `TEXT` | Nullable, sanitized |
| `report_json` | `JSONB` | Validated report only |
| `report_markdown` | `TEXT` | Deterministically rendered Markdown |
| `created_at`, `started_at`, `finished_at` | `TIMESTAMPTZ` | UTC metadata |

Indexes: `(created_by, created_at DESC)`, `(status, created_at)`,
`(created_at DESC)`.

### `analytics_evidence`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | `UUID` PK | Evidence id (`ev_...` in model context) |
| `run_id` | `UUID` FK analytics_runs `ON DELETE CASCADE` | |
| `seq` | `INTEGER` | Unique per run, display order |
| `tool_name` | `VARCHAR(64)` | |
| `arguments` | `JSONB` | Validated tool args (SQL included as `sql`) |
| `status` | `VARCHAR(16)` | `ok` or `error` |
| `error_code` | `VARCHAR(48)` | Nullable |
| `sql_hash` | `VARCHAR(64)` | Canonicalized SQL hash if SQL executed |
| `payload` | `JSONB` | Compact structured result (capped; no secrets) |
| `row_count` | `INTEGER` | |
| `truncated` | `BOOLEAN` | |
| `elapsed_ms` | `INTEGER` | |
| `created_at` | `TIMESTAMPTZ` | |

Unique `(run_id, seq)`. Evidence is immutable; repair attempts add new
evidence rows, they do not overwrite old ones.

No raw model reasoning/chain-of-thought is stored. Optionally store sanitized
assistant messages (tool call arguments only) in a `trace` table in a later
phase for debugging; not required for v1.

### Startup recovery

On backend startup, runs in `queued`/`running` with no live worker are marked
`failed` with `error_code = WORKER_RESTARTED`, so the UI never spins forever.
The worker holds an in-process set of active run ids; multi-process deployment
requires a real worker (documented limitation, not v1).

## 6. Tool execution and DB connections

Two SQLAlchemy/psycopg connections:

1. **App session** (`DATABASE_URL`): auth, run metadata, evidence/report writes.
2. **Analytics read-only engine** (`AGENT_DATABASE_URL`): dedicated role
   `retail_agent_ro`; used by curated tools and `run_sql`. It has no write
   privileges and session defaults are read-only.

No tool receives a connection string. SQL tools call an internal
`AnalyticsExecutor` that applies policy, timeout, row caps, and returns
compact JSON. See [05-data-access-and-sql-policy.md](05-data-access-and-sql-policy.md).

## 7. Model gateway and harness placement

The harness lives in the backend as a service module (suggested paths):

```text
backend/app/analytics_agent/
  __init__.py
  config.py            # feature-specific settings boundary
  contracts.py         # Pydantic schemas: report, tools, evidence envelope
  prompts.py           # versioned system/user prompt builders
  model_gateway.py     # provider adapter (OpenCode Go / DeepSeek)
  harness.py           # loop, budgets, context manager, repair loop
  validator.py         # report schema + grounding validation
  renderer.py          # Markdown/table/chart data rendering
  tools/
    registry.py
    curated.py         # six goal tools
    sql_tool.py        # guarded run_sql
    semantics.py       # get_dataset_semantics
  sql_policy.py
  repository.py        # persistence for runs/evidence/reports
  worker.py            # in-process async executor + semaphore
backend/app/api/routes/analytics.py
backend/app/services/analytics_service.py
```

This is a proposed layout, not an existing directory. Existing code conventions
(settings in `app/core/config.py`, errors in `app/core/errors.py`, permissions
in `app/core/permissions.py`, routers included from `app/main.py`) apply. If
the analytics settings block becomes large, a nested settings group is fine;
environment variable names stay flat as listed in section 8.

The model gateway isolates provider protocol details. The harness depends only
on:

```python
class ModelClient(Protocol):
    def complete(
        self,
        *,
        messages: list[Message],
        tools: list[ToolSchema],
        model: ModelConfig,
    ) -> ModelResponse: ...
```

`ModelResponse` includes assistant content (if any), tool calls, finish reason,
and usage (`input_tokens`, `output_tokens`, `cached_input_tokens`, optional
provider cost fields). Secrets and raw provider headers never reach logs or DB.

## 8. Configuration

Environment variables (names proposed; defaults are safe for development):

| Variable | Default | Purpose |
| --- | --- | --- |
| `AGENT_ENABLED` | `false` (local `.env` sets `true`) | Feature gate; analytics endpoints return 503 if disabled |
| `AGENT_MODEL_PROVIDER` | `opencode-go` | Provider id used by adapter |
| `AGENT_MODEL_ID` | `deepseek-v4.1-flash` | Pinned model id (full ref logged as `opencode-go/deepseek-v4.1-flash`) |
| `AGENT_MODEL_VARIANT` | `low` (benchmark pending for `high`/`max`) | Variant from catalog (`low`, `high`, `max`) |
| `AGENT_MODEL_API_KEY` | unset | Provider credential; never logged; separate from app secrets |
| `AGENT_MODEL_BASE_URL` | provider-specific | Gateway endpoint; required if no built-in default |
| `AGENT_MODEL_TIMEOUT_SECONDS` | `120` | Single model call timeout |
| `AGENT_MODEL_MAX_RETRIES` | `2` | Retries for 429/5xx/network, not validation |
| `AGENT_DATABASE_URL` | unset | SQLAlchemy/psycopg DSN for `retail_agent_ro` |
| `AGENT_DATASET_VERSION` | `retail_vn_online_retail_ii@1.0.0` | Expected dataset marker |
| `AGENT_PROMPT_VERSION` | `prompt-v1` | Prompt version label |
| `AGENT_TOOLS_VERSION` | `tools-v1` | Tool/template version label |
| `AGENT_MAX_STEPS` | `24` | Max model turns per run |
| `AGENT_MAX_TOOL_CALLS` | `30` | Max tool calls per run |
| `AGENT_MAX_REPAIRS` | `2` | Max report validation repair attempts |
| `AGENT_RUN_TIMEOUT_SECONDS` | `240` | Wall-clock cap per run |
| `AGENT_SQL_TIMEOUT_MS` | `5000` | Per-SQL statement timeout |
| `AGENT_SQL_MAX_ROWS` | `200` | Row cap returned to model |
| `AGENT_MAX_RESULT_BYTES` | `65536` | Per-tool serialized payload cap |
| `AGENT_MAX_CONCURRENT_RUNS` | `2` | Global in-process concurrency |
| `AGENT_MAX_ACTIVE_RUNS_PER_USER` | `1` | Limit queued/running runs per user |
| `AGENT_MAX_RUNS_PER_HOUR_PER_USER` | `10` | Simple rate limit baseline |
| `AGENT_MAX_OUTPUT_TOKENS_PER_CALL` | `32768` | Completion cap per model call (8192 truncated report JSON) |
| `AGENT_MAX_INPUT_TOKENS_PER_RUN` | `200000` | Hard input token budget per run |
| `AGENT_COST_TABLE_VERSION` | `prices-2026-12-25` | Versioned catalog prices used for cost estimates |
| `AGENT_RUN_COST_LIMIT_USD` | `0.05` | Budget per run (initial target) |

Dataset-version verification: `retail_vn.dataset_metadata` (doc 05 section 8)
is added in Phase 1 and stores `dataset_version`, source/schema hashes, loaded
row/invoice/revenue facts. The run service checks this table at run creation
and records the version on the run; tools include it in evidence scope. If the
table is missing or mismatched, create-run returns `503
DATASET_VERSION_MISMATCH` before any model call. The table is read through the
app/read-only connection as appropriate; no heavy table scans are done per run.

## 9. Deployment

Baseline remains `docker compose`:

- PostgreSQL 16 container with `app_db`, `retail_vn` loaded, and
  `retail_agent_ro` role.
- Backend container gets app DB env, read-only agent DSN, and model gateway
  credentials through environment/secret injection (never `.env` committed).
- Frontend container proxies `/api` to backend as today.
- No new infrastructure required for v1 (no Redis, no separate worker).
- Model calls go outbound from backend to provider over HTTPS; ensure egress
  allowlist/timeouts and do not expose the read-only DB port publicly beyond
  the existing local compose mapping.

Production notes:

- Move async runs to a dedicated worker + queue when multiple backend replicas
  or scheduled jobs are added.
- Set a strict gateway cost/budget alert for the provider key.
- Rotate `retail_agent_ro` password; store in secret manager.
- Pin image digests, tool/prompt/schema versions, and model id; do not
  auto-upgrade model variants without running the eval suite.

## 10. Architecture decisions

| ADR | Decision | Reason | Trade-off |
| --- | --- | --- | --- |
| ADR-01 | Curated deterministic tools for core six goals | Correctness and reproducible benchmark values | Less open-ended than pure text-to-SQL |
| ADR-02 | Keep `run_sql` for follow-up questions | Handles questions outside the six presets | Must build strong SQL guard and timeout |
| ADR-03 | Evidence-backed JSON report, deterministic renderer | Prevents fabricated numbers; enables grounding validation | Model must emit more structured calls; report prompt is stricter |
| ADR-04 | Pin one model/variant per run; record metadata | Reproducible evaluation | Model upgrades require eval and config change |
| ADR-05 | Separate read-only DB role + app role | Least privilege even if the agent is compromised | Two secrets/DSNs to configure |
| ADR-06 | In-process async worker for v1 | No new infrastructure; matches current template | Runs lost on restart; not multi-replica safe |
| ADR-07 | Persist runs/evidence in app PostgreSQL | History, audit, UI reload, eval replay | Adds migrations and storage (small) |
