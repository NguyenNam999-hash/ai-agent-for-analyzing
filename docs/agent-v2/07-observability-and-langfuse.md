# 07 — Observability and Langfuse (v2)

## 1. Purpose

v2 adds Langfuse as the trace, cost, latency, and quality observability layer
for the multi-agent graph. Observability answers:

- Which nodes/agents ran for a run, in what order, with what latency?
- Which model calls (agent, model, variant, tokens, cached tokens, cost,
  finish reason) happened?
- Which tools/evidence were produced and how long did SQL take?
- Which guardrails triggered, with what decision/code (allow/repair/block)?
- What was the Quality Checker verdict/score and deterministic validator
  result?
- Which traces correspond to evaluation cases and release comparisons?

Langfuse does **not** replace app persistence. `analytics_runs`,
`analytics_evidence`, and `analytics_run_events` remain the source of truth for
the product; Langfuse is a trace/analytics layer whose export is fail-open.

## 2. Instrumentation ownership

Use **app-level Langfuse SDK instrumentation** as the primary and only trace
source for v2:

- `langfuse.get_client()` initialized lazily from env when
  `LANGFUSE_ENABLED=true`.
- LangGraph invocation receives the Langfuse LangChain `CallbackHandler` in
  `config["callbacks"]` so graph/node execution produces trace/span structure.
- The LiteLLM gateway creates explicit Langfuse generation observations
  (`generation` spans) for model calls with redacted inputs/outputs, token
  usage, cost, latency, model/variant metadata. This avoids relying on
  LiteLLM's own Langfuse callback (which could duplicate traces and bypass app
  redaction).
- Tool runtime, guardrail engine, deterministic validator, and Quality Checker
  emit explicit spans/events/scores under the active trace.
- Disable LiteLLM external telemetry (`LITELLM_TELEMETRY=false`) and do not
  enable LiteLLM `langfuse`/`langfuse_otel` callbacks simultaneously. If an
  operator later uses LiteLLM Proxy tracing, they must enable exactly one
  tracing owner and verify no duplicate generations; default remains app-level.
- Do not use Langfuse prompt management as the source of truth for v2 prompts
  unless a future version explicitly adopts it; prompts remain code-versioned
  (`AGENT_PROMPT_VERSION`) and eval-gated.

## 3. Trace model

One trace per analytics run:

```text
analytics.run  [trace: run_id, user_id, session_id=run_id]
  metadata: mode, language, dataset_version, graph_version, agents_version,
            guardrails_version, prompt_version, tools_version,
            report_schema_version, primary_model, primary_variant
  tags: ["agent-v2", mode, language, env]

  span: node.input_guard
    event/observation: guardrail.request
  span: node.data_analyst
    generation: model.data_analyst (turn n, model, variant, tokens, cost, latency)
    tool: tool.product_preferences / tool.seasonal_profile / ...
    tool: tool.run_sql (args sanitized, status, sql_hash, row_count, elapsed)
  span: node.evidence_gate
  span: node.insight_generator
    generation: model.insight_generator
    observation: guardrail.insight_guard
  span: node.insight_guard
  span: node.report_generator
    generation: model.report_generator
    observation: guardrail.report_guard
  span: node.quality_checker
    generation: model.quality_checker
    score: quality_checker.verdict / quality_checker.score
  span: node.deterministic_validator
    score: validator.pass / validator.grounding_violations
  span: node.renderer
  span: node.finalize
    score: run.completed (1/0)
```

### 3.1 Required trace fields

- Trace name `analytics.run` (or `eval.analytics.run` for evaluation runs).
- `session_id = run_id`.
- `user_id` = internal user UUID (not email); optional HMAC alias if privacy
  policy requires.
- Metadata: run_id, mode, language, dataset_version, graph/agents/guardrails/
  prompt/tools/report-schema versions, environment, primary model/variant, and
  per-agent model overrides if any.
- Tags: `agent-v2`, mode (`full`/`question`), language, environment, eval
  suite/config tag when applicable.

### 3.2 Generation spans

Each LiteLLM call creates a generation observation with:

- agent name/node, model alias, provider, model id, variant, attempt number
- latency, finish reason, tool-call names (not full arbitrary payload unless
  content mode allows)
- input/output tokens, cached input tokens, output tokens
- cost from app price table (and LiteLLM/provider cost as metadata if present)
- redacted input/output summary per content mode; reasoning content never
  included even in `full` mode
- error code/status for failed/retried attempts (no provider headers/DSN)

### 3.3 Tool spans

Tool observations include tool name, validated args (SQL may be included as
read-only audit text per content mode, or only SQL hash in redacted/metadata
modes), status, error code, evidence ID, row count, truncated flag, elapsed ms,
SQL hash. Full result payloads stay in app evidence storage, not Langfuse by
default; optional `full` dev mode may include a bounded preview only.

### 3.4 Guardrail/validator/quality observations and scores

- Guardrail spans/events: name, boundary, decision, code, severity, elapsed;
  violation details sanitized/capped.
- Scores (Langfuse score API/helper) attached to the run trace:
  - `quality_checker.verdict` (numeric mapping `pass=1, revise=0.5, block=0`
    plus metadata/comment)
  - `quality_checker.score` (0–100)
  - `validator.pass` (1/0)
  - `validator.grounding_violations` (count)
  - `guardrail.violations` (count by severity/code)
  - `run.completed` (1/0)
  - `run.cost_usd`, `run.wall_time_ms` optionally as trace metadata/metrics
- Evaluation runs may attach dataset item/run IDs and grader scores in
  Langfuse; result JSON files remain the release evidence source of truth.

## 4. Content modes and redaction

`AGENT_TRACE_CONTENT_MODE` controls data sent to Langfuse:

| Mode | Behavior | Use |
| --- | --- | --- |
| `metadata` | No prompt/response/evidence text; only IDs, versions, counts, timings, model usage/cost, score values, sanitized codes | Highest privacy; default fallback if policy requires |
| `redacted` (default) | Sanitized/truncated prompt/response summaries and system/schema metadata; secrets, DSNs, API keys, credentials, provider headers, reasoning fields removed; SQL results not included; user question sanitized/truncated | Default for v2 |
| `full` | Development/debug content including prompt/response/evidence excerpts bounded; still strips secrets/credentials/reasoning content and never sends full raw result payloads | Local/staging synthetic-benchmark debugging only |

Always enforced in every mode:

- Never send API keys, DB DSNs/passwords, refresh/access tokens, provider
  headers, environment secrets.
- Never send chain-of-thought/reasoning fields (`reasoning_content` is stripped
  at gateway; persisted/traced assistant output excludes hidden reasoning).
- Redact credential-like patterns and known configured secret values from
  strings before export.
- No raw SQL result payloads or full evidence tables in trace by default.
- No raw trace of arbitrary PII/user secrets; dataset is synthetic but user
  questions can be arbitrary text—sanitize/truncate.
- Sampling (`LANGFUSE_SAMPLE_RATE`) applied consistently per run (sample whole
  trace, not individual spans).

Redaction implementation (`observability/redaction.py`) is unit tested with
sample keys/DSNs/tokens/reasoning fields; fail-safe behavior is to drop content
fields and keep metadata.

## 5. Error handling and fail-open behavior

- If `LANGFUSE_ENABLED=false` or keys missing: tracing is a no-op; analytics
  runs normally. Startup logs one info/warn line without secrets.
- If Langfuse host is unreachable/errors/timeouts:
  - tracer catches exceptions; logs sanitized local warning/metric; never
    raises into node/guardrail/tool.
  - export flush has a bounded timeout (e.g. 2 s) after run completion; worker
    does not hang waiting for Langfuse.
  - trace id may be null; run completes/fails based solely on analytics logic.
- Trace span creation must not change ordering/state of graph logic; use
  context managers best-effort.
- `langfuse.flush()` at run end (bounded; in worker finally block) so traces
  are not lost on thread exit, without failing the run if flush times out.
- If redaction itself raises unexpectedly, drop content (metadata mode) rather
  than sending unredacted text; never block analytics.

## 6. Storage, access, retention, and deployment

- **Default**: external Langfuse (cloud or operator-hosted) configured via
  `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`,
  `LANGFUSE_ENVIRONMENT`.
- **Local dev**: Langfuse can be disabled (`LANGFUSE_ENABLED=false`) for tests;
  optional local self-hosted instance is allowed via operator instructions.
- **Self-hosted option**: current Langfuse v4 Compose deployment requires
  multiple services (web, worker, AI gateway, ClickHouse, MinIO, Redis,
  Postgres) and typically 4 cores / 16 GiB RAM / 100 GiB disk. Treat it as a
  separate observability deployment, not part of the default app compose. Use
  managed/cloud or supported production deployment for shared environments.
- Langfuse project access is restricted to operators; traces can still contain
  user questions even after redaction, so apply access control and retention.
- Retention policy: configure Langfuse project retention plus app checkpoint/
  event retention; delete traces containing accidental sensitive data promptly.
- Trace ID correlation: `analytics_runs.langfuse_trace_id` stores trace ID when
  available; sanitized events remain in `analytics_run_events` as app-side
  fallback when Langfuse is disabled.
- No Langfuse credentials in frontend, reports, logs, or database.

## 7. Local structured logs and metrics

Langfuse complements existing structured logs/metrics; it does not replace
them.

Log fields (JSON, no secrets/CoT): `run_id`, `user_id` (internal id), `node`,
`agent`, `model`, `variant`, `tool`, `status`, `decision`, `code`,
`duration_ms`, `input_tokens`, `output_tokens`, `cached_input_tokens`,
`cost_usd`, `trace_id` (nullable), `graph_step`.

Metrics to export/alert on:

- run counts by status, stage, mode
- run latency p50/p95, per-agent/model/tool latency
- token/cost sums per run/agent/model and cost budget breaches
- model errors/retries/timeouts by provider/model
- tool error counts, SQL policy violations, guardrail block/repair counts by
  code, quality verdict distribution, validator failure/repair counts
- trace export failures (should not affect run status), checkpoint table growth

## 8. Langfuse and evaluation

- Evaluation runner creates traces tagged with suite/config/case ID and attaches
  grader scores/metrics where practical; result JSON remains authoritative.
- Compare v1 vs v2 and model variants using Langfuse dashboards plus stored
  eval JSON: pass rate, expected-fact match, grounding/validator failures,
  guardrail blocks, per-agent tokens/cost/latency, repair counts, quality score.
- Trace-based tests (deterministic with fake client/transport):
  - enabled → trace spans for all nodes/agents/tools/generations exist and
    trace ID stored;
  - disabled → no network calls, run unchanged;
  - export failure → run unchanged, warning logged, trace id null;
  - `metadata` mode → no text content sent;
  - `redacted` mode → secrets/DSNs/reasoning stripped, content bounded;
  - `full` mode → still no secrets/reasoning;
  - sampling 0 → no traces; 1 → all traceable runs traced.
- Live eval gate (trace-enabled environment): full-mode completed runs have a
  trace containing the four agent spans, tool spans for six curated goals,
  guardrail/validator/quality scores, and no forbidden fields.

## 9. Configuration summary

See doc 02 section 8 for the full env table. Langfuse-specific variables:
`LANGFUSE_ENABLED`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`,
`LANGFUSE_HOST` (alias accepted: `LANGFUSE_BASE_URL`), `LANGFUSE_ENVIRONMENT`,
`LANGFUSE_SAMPLE_RATE`, `AGENT_TRACE_CONTENT_MODE`. LiteLLM telemetry is
disabled with `LITELLM_TELEMETRY=false`; app-level tracing is the single owner.

Phase 0 spike note: Langfuse Python SDK 5.3.0 expects `LANGFUSE_HOST` (or an
explicit `host=` argument). The local `.env` provides quoted
`LANGFUSE_BASE_URL=https://jp.cloud.langfuse.com`, so config must strip quotes
and pass it as `host`. `auth_check()` succeeded, LangGraph `CallbackHandler`
produced node spans plus the manual generation span, and an unreachable host
flush returned in about 1 s without raising (fail-open).
