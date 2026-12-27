# 01 — Product and Scope (v2)

## 1. Why v2

v1 proved that a single bounded loop can run the six curated analytics tools,
cite evidence, validate a structured report, and render it in the existing app.
The recorded v1 MVP run completed in 82 s at about US$0.01 with all six goals
grounded.

v2 addresses the next limits of that MVP:

1. **Orchestration is implicit.** The v1 `AnalyticsHarness` combines planning,
   tool selection, report writing, repair, and budgeting in one Python loop.
   Adding specialized review or follow-up agents would make that loop harder to
   reason about and test.
2. **Guardrails are distributed.** SQL policy, schema validation, grounding,
   budgets, and error handling exist, but there is no single versioned guardrail
   boundary with typed decisions and audit events.
3. **Model access is provider-specific.** `OpenCodeGoClient` is a custom
   `httpx` adapter. Multi-agent needs per-role model configuration, structured
   output, tool calls, usage/cost, retries, and future provider flexibility.
4. **Observability is local-only.** Run metadata is stored, but operators cannot
   inspect node-level traces, guardrail decisions, model latency/tokens, and
   quality outcomes in a trace UI.
5. **Review quality is not separated.** The same loop that gathers evidence and
   writes the report also decides whether it is good enough.

v2 therefore makes the multi-agent graph the **live default** while preserving
the v1 evidence and analytics contracts.

## 2. Users and jobs

### Analyst / manager (primary user)

- Runs a full six-goal analysis or asks a targeted question.
- Sees which stage is active (Data Analyst, Insight Generator, Report
  Generator, Quality Checker, validation/rendering) without seeing internal
  chain-of-thought.
- Reads the same validated report format, tables, charts, limitations, and
  evidence drawer as v1.
- Can inspect evidence provenance: which agent/node produced or cited it.

### Engineer / operator (secondary user)

- Configures model aliases, guardrail policy, budgets, and Langfuse/LiteLLM
  settings.
- Inspects Langfuse traces, run events, guardrail decisions, quality outcomes,
  token usage, latency, and cost.
- Runs the evaluation suite before changing a prompt, model, guardrail rule, or
  graph edge.
- Can disable tracing or run with no Langfuse credentials without breaking
  analytics runs.

### Not a user in v2

- External customers, anonymous visitors, or multi-tenant customers.
- Anyone expecting write actions, arbitrary code execution, web browsing, or
  real-time streaming chat.
- Anyone expecting real Vietnamese consumer data; the dataset remains a
  synthetic benchmark.

## 3. Goals and scope

### 3.1 In scope (v2)

| ID | Functional requirement |
| --- | --- |
| FR-1 | Run the existing `full` and `question` modes through a LangGraph multi-agent graph. |
| FR-2 | Data Analyst Agent gathers evidence using the six curated tools, semantics tool, and guarded `run_sql`; it is the only tool-capable agent. |
| FR-3 | Insight Generator Agent turns evidence into structured, evidence-cited insights and can request targeted follow-up evidence. |
| FR-4 | Report Generator Agent emits the schema-validated `ReportDocument` v1.0 contract. |
| FR-5 | Quality Checker Agent reviews completeness, consistency, caveats, unsupported claims, and language quality; it can request bounded repairs. |
| FR-6 | Deterministic guardrails gate request, model calls, tool calls, state transitions, evidence use, and final report; guardrail decisions are auditable. |
| FR-7 | LiteLLM is the single model gateway implementation; model/agent config, usage, cost, retries, timeouts, and no-fallback behavior are explicit. |
| FR-8 | Langfuse traces graph nodes, agents, model generations, tool calls, guardrails, validation, quality verdicts, tokens, latency, and cost; export failure never fails a run. |
| FR-9 | Persist runs, immutable evidence, sanitized run events, validated report/rendered output, and LangGraph checkpoints. |
| FR-10 | Keep saved v1 runs readable; add stage/provenance fields to run/evidence APIs and UI without breaking existing clients. |
| FR-11 | Pin graph, agent/prompt, guardrail, tool, report-schema, dataset, and model versions on every run. |
| FR-12 | Enforce budgets, cancellation, startup recovery, rate limits, permissions, and read-only DB access. |
| FR-13 | Keep the six-v1 analytics definitions and frozen reference values unchanged. |

### 3.2 Full vs Question mode in v2

| Aspect | `full` | `question` |
| --- | --- | --- |
| Trigger | "Run full 6-goal analysis" / API `mode=full` | Free-form question / `mode=question` |
| Question | Default fixed prompt, optional focus note | User question |
| Graph path | All six goals required; all six curated tools must be attempted and evidenced or deterministically blocked | Data Analyst selects relevant tools/goals; unrelated goals `not_requested` |
| Agents | All four agents must execute | All four agents execute, but Insight/Report focus on the question and relevant goals |
| Report | Six goal sections, none `not_requested` | Direct answer + relevant goal sections |
| Quality Checker | Required | Required |
| Evaluation | Mandatory E2E-01/full checks | Targeted golden cases plus full/guardrail suite |

The graph path is the same for both modes. Mode-specific requirements are
encoded in state, prompts, guardrails, and the report validator rather than in
separate graph implementations.

### 3.3 Out of scope (v2)

- Changing ETL, dataset generation, `retail_vn` definitions, or metric formulas.
- Real Vietnamese market data, multi-dataset selection, or real-time streams.
- Predictive modelling, forecasting, causal inference, churn labels, CLV, or
  price elasticity.
- Profit, margin, cost, payment, promotion, or demographic analysis.
- Arbitrary Python, shell, browser, email, or HTTP tools for agents.
- Database writes by any agent identity.
- User-uploaded files, custom SQL console, scheduled reports, sharing links, or
  multi-tenant isolation.
- Human-in-the-loop clarification pauses in the live v2 default. The job-based
  flow still returns a scoped answer or limitation rather than waiting.
- Replacing the v1 report schema `1.0` or requiring a UI redesign.
- Fine-tuning models or training on the dataset.

## 4. Constraints

### Technical

- Existing FastAPI + SQLAlchemy + PostgreSQL 16 app, React 19 + TypeScript
  frontend, existing auth/permissions/error envelope.
- `DATABASE_URL` app role handles auth and run metadata; `AGENT_DATABASE_URL`
  (`retail_agent_ro`) remains read-only on `retail_vn`.
- LangGraph executes inside the existing in-process worker for v2 baseline.
  Persistence uses app PostgreSQL; no Redis/Celery/separate worker required.
- LiteLLM SDK runs inside the backend process behind a `ModelGateway`
  interface. An optional LiteLLM Proxy deployment is a later scale option, not
  a v2 prerequisite.
- Langfuse is external/cloud by default or an operator-provided self-hosted
  instance. Tracing is optional and fail-open.
- Agent prompts and contracts must be versioned and deterministic in structure.
- No raw chain-of-thought is requested, stored in app tables, or sent to
  Langfuse.

### Operational

- Every run is bounded by graph steps, model turns, tool calls, repairs,
  follow-ups, wall time, input tokens, output tokens, and cost.
- A run can be cancelled between nodes, model calls, and tool calls.
- Model provider/network/DB failures produce stable error codes and sanitized
  messages; no secrets or DSNs appear in reports, logs, or traces.
- v1 saved reports and API clients remain compatible.

## 5. Success criteria

### Product-level

- A full run executes Data Analyst, Insight Generator, Report Generator, and
  Quality Checker, and produces the same six-goal report contract as v1.
- Every numeric claim and table/chart still resolves to immutable successful
  evidence from the run.
- Unsupported questions (margin, forecast, guest RFM) are refused or marked
  `insufficient_data`/`not_supported` with a named missing field; no fabricated
  numbers.
- Operators can open one Langfuse trace per run that shows graph nodes, agents,
  generations, tools, guardrail decisions, validation, and quality outcome.
- A guardrail-blocked tool call, invalid agent output, or ungrounded report
  cannot reach `completed`.
- The UI shows a sanitized stage timeline without exposing model reasoning.

### Engineering and benchmark targets

- All v1 deterministic layers L1–L5 continue to pass unchanged.
- New guardrail, graph, LiteLLM-gateway, and Langfuse-tracing deterministic
  tests pass before live-model release.
- Golden E2E suite (v1 cases plus v2 checks): at least 13/14 cases pass across a
  3-run round; safety cases pass 3/3; schema/grounding/policy failures are 0.
- Full-mode live runs invoke all four agents in 100% of successful runs.
- Full-run target: p95 wall time ≤ 240 s; cost ≤ US$0.05 per run (v1 observed
  82 s / $0.0102; v2 adds agent turns, so targets are re-baselined in Phase 5).
- Core deterministic tool values are identical to v1 across runs.
- Guardrail false blocks on golden normal cases are 0; every block/repair has a
  stable code and audit event.
- With Langfuse enabled, trace coverage for completed runs is 100%; with it
  disabled or unavailable, analytics success rate is unchanged.

## 6. Assumptions

- The OpenCode Go provider remains reachable via LiteLLM with tool calls,
  structured output, and `reasoning_effort` pass-through. Phase 0 verifies this.
- Langfuse Cloud or an operator-managed Langfuse instance is available for
  trace-enabled environments; local development can run without it.
- Existing in-process worker concurrency and database permissions remain
  adequate for demo/small-team load.
- The deterministic report validator remains the final authority; the Quality
  Checker improves quality but is not a security boundary.
- v1 tool baselines remain valid because the dataset version is frozen.

## 7. Risks and mitigations

| Risk | Impact | Mitigation |
| --- | --- | --- |
| More agents increase latency and cost | Slower, costlier full runs | Per-agent turn/output caps, same model default, stable prompt prefixes, cost budget, measure p95/cost in eval |
| Agent handoff loses evidence or invents claims | Incorrect report | Typed state, evidence IDs only, guardrail validation at every handoff, numeric grounding at insight and report levels |
| Quality Checker or Report Generator overrides policy | Safety regression | Deterministic validator and guardrails have final authority; no model can approve blocked evidence or SQL |
| LiteLLM changes provider behavior | Tool calls/structured output break | Phase 0 parity spike; gateway contract tests; keep raw provider adapter as transport fallback behind the same interface, not silent model fallback |
| Langfuse export outage or leak | Latency, secret exposure | Fail-open export with bounded flush; default redacted content; no chain-of-thought; secret scrubbing; disable switch |
| LangGraph loops or stuck state | Run hangs/cost overrun | Explicit conditional routes, per-loop caps, `recursion_limit`, wall clock, cancel checks, checkpointer recovery policy |
| Guardrails block valid analytical questions | False refusals | Start with deterministic structural/evidence checks; shadow only non-security heuristics; golden normal-case pass gate |
| Checkpointer schema/DB writes cause operational issues | Migration or storage problems | Dedicated `agent_runtime` schema, app role, retention/pruning, Alembic for app tables only |
| v1/v2 drift in analytics numbers | Trust regression | Tools unchanged; v1 parity tests and frozen expected values; v2 report schema remains `1.0` |

## 8. Decisions confirmed for v2

The following decisions are fixed for this design baseline:

1. **Live multi-agent default** — Data Analyst, Insight Generator, Report
   Generator, and Quality Checker run in the default v2 graph.
2. **LangGraph** orchestration with explicit deterministic routing and
   persistent Postgres checkpoints.
3. **LiteLLM SDK** inside the backend behind a `ModelGateway` interface; no
   proxy service required in v2 baseline; no silent model fallback.
4. **Langfuse app-level tracing**, default redacted content, fail-open export.
5. **First-party guardrail engine** using Pydantic, sqlglot, contracts, and
   stateful validators; no separate guardrail framework required.
6. **Report schema `1.0`, tools `tools-v1`, dataset and metric definitions
   unchanged**; v2 changes orchestration/guardrails/observability/persistence
   additively.

## 9. What "done" means for the v2 design phase

- These docs are reviewed and accepted.
- Phase 0 spikes in [10-delivery-plan.md](10-delivery-plan.md) confirm the
  LiteLLM provider mapping, LangGraph checkpointer/streaming behavior, and
  Langfuse SDK redaction/trace path.
- Implementation then proceeds through the v2 phases with the acceptance gates
  in docs 09 and 10.
