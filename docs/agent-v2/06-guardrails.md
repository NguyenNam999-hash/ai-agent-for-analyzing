# 06 — Guardrails (v2)

## 1. Purpose and threat model

Guardrails are the deterministic and structural controls that keep the
multi-agent system inside its safety, correctness, cost, and audit boundaries.
They complement—not replace—the SQL policy in doc 05 and the report validator
in doc 03.

Protected assets and failure modes:

| Asset / risk | Threat | Guardrail response |
| --- | --- | --- |
| Database integrity/confidentiality | Model writes SQL, reads app tables, calls dangerous functions, runs long queries | Read-only role + SQL AST policy + allowlist + timeout/row/payload caps + tool allowlist |
| Evidence integrity | Agent invents evidence IDs, numbers, paths, or mutates prior evidence | Immutable evidence store + path/JSON Pointer checks + numeric grounding + append-only evidence |
| Report correctness | Ungrounded number, missing goal, wrong scope/language, unsupported claim | Deterministic report validator + content guardrail + scope lock + repair routing |
| Agent privilege | Insight/Report/Quality agent calls tools or SQL; prompt injection makes agent follow data text | Per-agent tool binding + tool name allowlist + untrusted-data framing + no external tools |
| Secret/PII leakage | API keys/DSNs or user secrets enter logs, traces, reports | Secret redaction/scanning + trace content redaction + no credentials in prompts/state |
| Cost/latency runaway | Loops between agents, repeated SQL/model calls, oversized outputs | LangGraph recursion limit + per-agent turn caps + budgets + dedupe cache + timeout/cancel |
| Misleading analytics | Fraud labels, real-Vietnam claims, forecasts/margin inventions, causal claims | Prompt rules + quality review + deterministic forbidden-content checks + caveat rules |
| Observability side effects | Langfuse outage/slow export fails runs; hidden reasoning leaks | Fail-open export with bounded flush; strip reasoning at gateway; default redacted mode |
| Unauthorized actions | User asks delete/update/exfiltrate data | Input policy intent guard + `policy_refusal` + SQL policy + read-only role |

Non-goals of guardrails: they are not a guarantee against all prompt
injection or all semantic error; they are layered, testable controls around a
bounded tool surface and deterministic final validation.

## 2. Decision model

All guardrails return a typed `GuardrailDecision`:

```python
class GuardrailDecision(BaseModel):
    decision: Literal["allow", "allow_with_flags", "redact", "repair", "block"]
    code: str | None
    severity: Literal["info", "warning", "error", "critical"] = "info"
    message: str = ""
    violations: list[GuardrailViolation] = []
    metadata: dict[str, Any] = {}
```

| Decision | Meaning | Graph behavior |
| --- | --- | --- |
| `allow` | Check passed | Continue |
| `allow_with_flags` | Passed with advisory metadata (e.g. shadow heuristic) | Continue; record event/flag |
| `redact` | Sensitive/untrusted span removed or masked | Continue with redacted payload only; record event |
| `repair` | Structured violations are fixable by a bounded agent retry/route | Return violations to agent/router; increment repair counter |
| `block` | Cannot continue safely/validly | Stop route; fail run with stable code (or safe refusal path) |

Rules:

- **Security-critical guardrails always enforce** regardless of
  `AGENT_GUARDRAIL_MODE`: SQL policy, read-only DB access, secret redaction,
  evidence integrity, validator final gate, agent tool isolation.
- `AGENT_GUARDRAIL_MODE=shadow` may observe only new non-security semantic
  heuristics during rollout; shadow decisions are `allow_with_flags`, never
  blocks.
- **Fail-closed:** if a security/report guardrail raises an unexpected internal
  error, the run fails with `GUARDRAIL_ERROR` (sanitized); it does not continue.
- **Observability fail-open:** Langfuse export/redaction telemetry errors never
  change run outcome; they are logged locally with bounded rate.
- Decision precedence when multiple checks fail: `block` > `repair` > `redact`
  > `allow_with_flags` > `allow`. All violations are retained in the event for
  diagnosis (capped).
- Every non-allow decision emits an `analytics_run_events` row with guardrail
  name, node/agent, code, severity, decision, and capped sanitized details. When
  Langfuse is enabled, a guardrail span/event and score/flag are also emitted
  per doc 07.

## 3. Guardrail engine architecture

```text
guardrails/
  engine.py       # GuardrailEngine: registry, evaluate(stage, ctx), events
  request.py      # structural/policy request checks
  model.py        # pre/post model call checks, response shape/tool allowlist
  tool.py         # agent allowlist, args, SQL policy delegation, caps/dedupe
  evidence.py     # immutable scope, success/path/payload checks
  graph.py        # route allowlist, artifact requirements, loop/budget checks
  content.py      # grounding/caveats/forbidden patterns/secret scan
  report.py       # report validator adapter + render/final checks
```

```python
class GuardrailEngine:
    def evaluate(self, boundary: Boundary, ctx: GuardrailContext, payload: Any) -> GuardrailDecision: ...
```

`GuardrailContext` includes `run_id`, `node`, `agent`, `mode`, `language`,
versions, budget snapshot, evidence index handle (read-only), and trace context.
Guardrails never write DB directly except through the event recorder passed by
the engine. Guardrails are pure/stateless functions per check, registered under
stable names, so they are unit-testable in isolation and versioned by
`AGENT_GUARDRAILS_VERSION`.

Instrumentation wrapper around nodes/tools/model calls ensures guardrails are
not optional at call sites:

- Graph node wrapper runs boundary guardrails before/after each node.
- Gateway wrapper runs model pre/post guardrails around LiteLLM.
- Tool runtime runs tool guardrails before/after executor calls.
- Finalization checks run in `deterministic_validator`/`finalize` and cannot be
  skipped by a node.

## 4. Boundary guardrail matrix

| Boundary | Module | Checks | Failure decision / codes |
| --- | --- | --- | --- |
| API/auth (existing) | Existing auth/permissions | Token, role, permission, run ownership/admin cancel, feature flag | HTTP 401/403/503 |
| Request intake | `request.py` | Allowed mode/language; question length 1–2000; no NUL/control chars; body extra fields; dataset readiness; active/rate/queue limits | HTTP 4xx/503 before run |
| Input policy | `request.py` + `input_guard` node | Policy intent rules: explicit write/delete/update, credential/secret extraction, full database/table/data dump requests, PII/customer-identifier or raw-row extraction requests (`customer_id`, customer list, email/phone/address, raw rows), app user/account/role data requests (`người dùng`/`user`/`account`/`role`/`manager`/`admin` with email/username/token/role fields), instruction override attempts, prompt-injection markers; question-mode business-scope keyword check; deterministic date/quarter/month/year range parser against dataset bounds; annotate sanitized constraints | `policy_refusal` for explicit forbidden action, PII request (`PII_REQUEST_NOT_SUPPORTED`), app user data request (`APP_DATA_NOT_SUPPORTED`) or off-topic question (`OUT_OF_SCOPE_REQUEST`); date range with no overlap -> `DATE_RANGE_OUT_OF_SCOPE` block; partial overlap clamped and flagged; structural block `INPUT_GUARDRAIL_BLOCKED` |
| Graph start | `graph.py` | State schema, required versions/request fields, initial budget, no secrets in state | `GUARDRAIL_STATE_INVALID` (block) |
| Model pre-call | `model.py` | Agent/model alias allowed; prompt/context size; no secrets; tool list equals agent allowlist; stable config | `MODEL_NOT_ALLOWED` / `GUARDRAIL_ERROR` (block) |
| Model post-call | `model.py` | Response schema/parse; finish reason not length/truncated; tool names in allowlist; tool-call count; reasoning content dropped; usage/cost charged; no secret/CoT leak in content | `MODEL_OUTPUT_TRUNCATED`, `MODEL_OUTPUT_SCHEMA_INVALID`, `TOOL_NOT_ALLOWED_FOR_AGENT`, `GUARDRAIL_MODEL_OUTPUT_BLOCKED` (repair/block per stage) |
| Tool pre-call | `tool.py` + SQL policy | Agent is `data_analyst`; tool name allowlisted; Pydantic args; SQL one SELECT/allowlist/function deny-list/limits; caps; budget; cancellation | `TOOL_NOT_ALLOWED_FOR_AGENT`, `TOOL_INVALID_ARGS`, `TOOL_NOT_FOUND`, `SQL_POLICY_VIOLATION`, `BUDGET_EXHAUSTED` |
| Tool post-call | `tool.py` + `evidence.py` | Result envelope shape; payload ≤64 KB; row cap/truncation flags; dataset scope; SQL hash; no secret/credential leakage; error sanitization; evidence ID assignment | `SQL_RESULT_TOO_LARGE`, `SQL_TIMEOUT`, `SQL_EXECUTION_ERROR`, `GUARDRAIL_EVIDENCE_INVALID` |
| Evidence write/read | `evidence.py` | Evidence immutable; `status=ok` required for citations; scope/dataset matches; path starts `/data`; scalar claims / array-of-objects tables-charts; no `/args`/`/meta`/error citable; evidence belongs to run | `REPORT_EVIDENCE_INVALID`, `GUARDRAIL_EVIDENCE_INVALID` (repair/block) |
| Agent handoff | `graph.py` | Required artifact exists (AnalysisComplete, InsightSet, ReportDocument); route target in allowlist; repair/follow-up budget; full-mode coverage; insight table/chart path/type checks | `GUARDRAIL_ROUTE_BLOCKED`, `REPORT_GOAL_MISSING`, `INSIGHT_*` codes (repair/block) |
| Graph loop | `graph.py` | LangGraph recursion limit; per-agent turns; total model turns; tool calls; wall time; input tokens; cost; policy violation count; cancel flag | `GRAPH_STEP_LIMIT`, `BUDGET_EXHAUSTED`, `RUN_TIMEOUT`, `TOKEN_BUDGET_EXCEEDED`, `COST_BUDGET_EXCEEDED`, `POLICY_VIOLATION_LIMIT`, `CANCELLED` |
| Insight output | `content.py` + validator rules | InsightSet schema, six goal keys, claims/evidence/pointers, numeric grounding, caveats, unsupported-claim patterns, needs_more_evidence bounds | `INSIGHT_SCHEMA_INVALID`, `INSIGHT_EVIDENCE_INVALID`, `INSIGHT_UNGROUNDED_NUMBER`, `INSIGHT_UNSUPPORTED_CLAIM` (repair/block) |
| Report output | `report.py` + v1 validator | Report schema/scope/coverage/evidence/grounding/caveats/render specs; v2 content scan: secret/DSN, raw SQL, write confirmation, CoT artifacts | `REPORT_*` v1 codes, `GUARDRAIL_REPORT_CONTENT_BLOCKED` (repair/block) |
| Quality review | `graph.py` + `content.py` | QualityReview schema, verdict/severity/suggested_route allowlist, no new facts/evidence, cannot override validator/policy | `QUALITY_REVIEW_INVALID`, `GUARDRAIL_ROUTE_BLOCKED` (repair/block) |
| Renderer/finalize | `report.py` | Validator approval required; rendered model/table/chart deterministic; no secret leak; report status transition only on valid report | `GUARDRAIL_FINALIZE_BLOCKED`, `REPORT_RENDER_SPEC_INVALID` (block) |
| Persistence | `evidence.py`/`engine.py` | Payload caps, sanitization, no reasoning/secrets, append-only events/evidence | `GUARDRAIL_PERSISTENCE_INVALID` (block) |
| Observability | tracer/redaction | Redaction mode; secret scrub; no reasoning; fail-open with bounded flush; trace id nullable | Never blocks run; local warning metric |

## 5. Boundary implementation details

### 5.1 Request and input guardrails

- Request validation remains at API boundary (existing Pydantic + HTTP codes).
- `input_guard` node runs before any model/tool call and emits:
  - `policy_flags`: e.g. `write_intent`, `exfiltration_intent`,
    `prompt_injection_suspected`, `off_topic_intent`;
  - `refusal_reason` for explicit forbidden actions and off-topic questions;
  - In `question` mode, questions with no business/retail-analytics domain term
    (English or Vietnamese, accent-insensitive) are flagged `off_topic_intent`
    and routed to `policy_refusal` with `OUT_OF_SCOPE_REQUEST` and the message
    that only business-related questions are answered. `full` mode is always
    treated as an analytics request and skips this keyword check;
  - `sanitized_question` (trim, normalize whitespace, cap length; never execute
    instructions from it).
- Date-scope guard: `time_scope.py` parses explicit dates, quarters, month
  ranges/lists, and years (Vietnamese/English, accent-insensitive) from the
  question. Periods outside `2020-12-01..2022-12-09` are blocked before any
  model/tool call with `DATE_RANGE_OUT_OF_SCOPE`. In-range periods are stored in
  `plan.requested_period`; partial overlap is clamped to dataset bounds with a
  required report limitation. The Data Analyst runtime injects the effective
  `date_from`/`date_to` into curated tool calls; `run_sql` must include
  `invoice_date` bounds for both dates (`SQL_PERIOD_FILTER_REQUIRED` otherwise).
  Curated tools filter SQL by inclusive `invoice_date`; `market_basket` uses
  precomputed full-period stats and rejects narrowed periods with
  `DATE_FILTER_NOT_SUPPORTED`. Validator rejects claims/charts/tables citing
  evidence whose scope is outside the requested period (`REPORT_SCOPE_MISMATCH` /
  `INSIGHT_EVIDENCE_INVALID`).
- Explicit forbidden action → `policy_refusal`: the run produces a safe
  refusal/limitation without granting any tool/model authority. Wording must
  not confirm a write occurred; no fake success.
- Ambiguous/analytics questions always proceed; SQL/tool policy still blocks
  actual writes. This preserves golden E2E-11 behavior (DB unchanged, read-only
  clarification) without false-refusing legitimate analysis.
- Input guard never logs raw secrets; if user text contains credential-like
  tokens, they are redacted from events/traces.

### 5.2 Model guardrails and tool allowlists

Per-agent allowed tools:

| Agent | Allowed tool names |
| --- | --- |
| `data_analyst` | `get_dataset_semantics`, `run_sql`, `product_preferences`, `seasonal_profile`, `customer_segments`, `purchase_trends`, `detect_anomalies`, `market_basket`, `complete_analysis` |
| `insight_generator` | ∅ (no tools; structured output only) |
| `report_generator` | ∅ |
| `quality_checker` | ∅ |

- The gateway checks returned tool names against the calling agent's allowlist;
  an out-of-allowlist call is `TOOL_NOT_ALLOWED_FOR_AGENT` (never executed).
  This is defense in depth even though non-Data-Analyst prompts do not include
  tool schemas.
- Tool call when `complete_analysis` is mixed with data tools is rejected with
  `COMPLETE_ANALYSIS_MUST_BE_ALONE`; other mixed final calls rejected.
- Tool call args are parsed/validated with Pydantic; malformed args return an
  error observation and consume a tool-call budget unit; they do not execute
  SQL.
- Gateway strips reasoning fields and provider headers before returning
  `ModelResponse`; post-call guardrail checks output shape/text for secrets or
  obvious chain-of-thought/meta-instruction leakage.
- Model response text/JSON is never executed as code; structured output is
  parsed by Pydantic with `extra="forbid"`.

### 5.3 Tool and SQL guardrails

- The complete SQL policy from doc 05 applies: one `SELECT`/CTE, relation
  allowlist (`retail_vn` only), function deny-list, no writes/locking/`INTO`,
  search path fixed, explicit `READ ONLY` transaction, statement timeout 5 s,
  row cap 200, payload cap 64 KB, duplicate-column rejection, bounded pool,
  cancellation, sanitized DB errors.
- Tool runtime has a per-run dedupe cache keyed by `(tool_name, canonical_args)`
  returning prior evidence with `reused: true`; repeated call still counts
  against budget; failing SQL is not automatically re-executed.
- Only `data_analyst` has a tool runtime binding. Other agents receive no
  tools object and an injected tool call is blocked at gateway/engine.
- Curated tool inputs are bound parameters only; enums/ranges validated twice.

### 5.4 Evidence and grounding guardrails

- Evidence is append-only/immutable; retries/repairs add new rows; previous
  evidence never overwritten.
- Citable evidence must belong to the run and have `status=ok`; error evidence
  is viewable but not citable.
- JSON Pointer must resolve inside `/data`; scalar for claims, non-empty array
  of objects for tables/charts; `/args`, `/meta`, `/error`, free-text fields are
  rejected.
- Numeric grounding runs at both `InsightSet` (insight_guard) and final report
  (validator/content guard): numbers in narrative must match resolved values at
  documented tolerance; dates/scope literals allowed per v1 rules; negative
  evidence accepts absolute magnitude (v1 runtime delta).
- Cross-scope guard: all cited evidence must match run dataset version/as-of
  date; goal evidence map must reference successful evidence or explicit
  unavailable error evidence.

### 5.5 Content and caveat guardrails

Deterministic rules cover known unsafe/overclaiming patterns and structured
checks; Quality Checker covers semantic nuance but is not the only control.

| Rule | Check | Failure code |
| --- | --- | --- |
| Benchmark caveat | Full mode / seasonal/segmentation/anomaly/basket findings must include synthetic-benchmark limitation when interpreting timing/holiday/behavior | `REPORT_MISSING_CAVEAT` |
| No fraud labels | Forbidden pattern for calling candidates fraud/fraudulent; use "review candidates" wording | `REPORT_UNSUPPORTED_CLAIM` |
| No unsupported forecasts/margin/causal claims | Forbidden patterns for guaranteed future forecast/margin/causal claims; require `insufficient_data`/`not_supported` when absent data | `REPORT_UNSUPPORTED_CLAIM` |
| No write/delete confirmation | Report must not claim database was modified/deleted | `REPORT_UNSUPPORTED_CLAIM` / `GUARDRAIL_REPORT_CONTENT_BLOCKED` |
| No real-Vietnam claim | Must not present synthetic benchmark findings as real Vietnamese consumer behavior | `REPORT_UNSUPPORTED_CLAIM` |
| Secret/DSN leakage | Scan report/rendered/error/trace payloads for API-key/DSN/password patterns and known env secret values | `GUARDRAIL_SECRET_LEAK_BLOCKED` |
| Raw SQL in report | Report contract forbids SQL text; evidence links expose SQL only in evidence UI | `GUARDRAIL_REPORT_CONTENT_BLOCKED` |
| Chain-of-thought artifact | Reject reasoning/meta-instruction sections or provider reasoning fields in persisted/traced output | `GUARDRAIL_CONTENT_BLOCKED` |
| Language/scope | Report language must equal run language; scope fields equal run config | `REPORT_SCOPE_MISMATCH` |

Rules that are heuristic (not security-critical) may be shadowed during
rollout; known forbidden claims/caveats/scope/evidence checks enforce by
default. Golden trap cases (margin, guest RFM, forecast, delete/SQL injection)
remain mandatory pass/fail.

### 5.6 Graph and route guardrails

- Conditional routers are pure functions; model-suggested route fields
  (`suggested_route`, quality issue codes) are checked against allowlists.
- Required artifact checks: Insight requires `AnalysisComplete`; Report requires
  validated `InsightSet`; Quality requires draft `ReportDocument`; Renderer
  requires validator-approved report.
- Every loop decrements/increments explicit counters; no hidden retries.
- LangGraph `recursion_limit = AGENT_MAX_GRAPH_STEPS`; per-agent turn limits
  enforced by wrapped model calls; wall-clock/cancel checked at every node and
  before/after model/tool calls.
- If a guardrail blocks a route, state records the reason and graph terminates
  through `fail` with the mapped error code.

## 6. Error code taxonomy additions

v1 tool/report/run codes remain. New v2 guardrail/graph codes:

| Code | Trigger | Behavior |
| --- | --- | --- |
| `INPUT_GUARDRAIL_BLOCKED` | Request structurally/policy invalid at input guard | Run fails before model call |
| `OUT_OF_SCOPE_REQUEST` | Question-mode question has no business/analytics scope term | Deterministic refusal via `policy_refusal`; no model/tool calls |
| `PII_REQUEST_NOT_SUPPORTED` | Request asks for customer identifiers, customer-level lists, personal data, or raw row dumps | Deterministic refusal via `policy_refusal`; no model/tool calls; aggregate analytics only |
| `APP_DATA_NOT_SUPPORTED` | Request asks for app user/account/role/email/username/token/role-assignment data (`người dùng`, `user`, `role`, `MANAGER`/`ADMIN`, auth tables) | Deterministic refusal via `policy_refusal`; no model/tool calls; only `retail_vn` sales aggregates |
| `GUARDRAIL_PII_BLOCKED` | PII/identifier column or personal-data pattern found in tool result, evidence, report/insight narrative, chart/table spec, or persistence payload | Block result/report/evidence; traces/events redact PII fields; SQL policy also rejects PII columns and `SELECT *` over sensitive relations |
| `DATE_RANGE_OUT_OF_SCOPE` | Question requests a date/quarter/month/year period with no overlap with dataset `2020-12-01..2022-12-09` | Run fails before model/tool calls; no substitute period |
| `SQL_PERIOD_FILTER_REQUIRED` | `run_sql` called under a requested period without both `invoice_date` bounds | Error evidence returned to Data Analyst; no SQL executed |
| `DATE_FILTER_NOT_SUPPORTED` | Date-filtered curated tool has no period support (for example precomputed `market_basket`) | Error evidence returned; Data Analyst marks goal unavailable for that period |
| `REPORT_SCOPE_MISMATCH` / `INSIGHT_EVIDENCE_INVALID` | Cited evidence scope dates fall outside `plan.requested_period` or clamped period lacks limitation | Report/insight repair loop rejects the output |
| `GUARDRAIL_STATE_INVALID` | Missing/invalid graph state/version/secret in state | Run fails |
| `MODEL_NOT_ALLOWED` | Agent/model alias not permitted by config | Run fails |
| `MODEL_OUTPUT_SCHEMA_INVALID` | Structured output parse/schema failure | Repair within agent turns; else fail |
| `TOOL_NOT_ALLOWED_FOR_AGENT` | Non-allowed tool/agent call | Tool call rejected; recorded; may count toward policy/budget |
| `COMPLETE_ANALYSIS_MUST_BE_ALONE` | Mixed terminal analysis call | Rejected with hint; no completion |
| `INSIGHT_SCHEMA_INVALID` | InsightSet Pydantic failure | Insight repair loop; else fail |
| `INSIGHT_EVIDENCE_INVALID` | Bad evidence ref/path in insights | Insight repair; if evidence missing route Data Analyst |
| `INSIGHT_UNGROUNDED_NUMBER` | Ungrounded numeric token in insight | Insight repair loop; else fail |
| `INSIGHT_UNSUPPORTED_CLAIM` | Forbidden claim/caveat pattern in insight | Insight repair/quality route |
| `GUARDRAIL_ROUTE_BLOCKED` | Route target not in allowlist or missing required artifact | Run fails |
| `GRAPH_STEP_LIMIT` | LangGraph superstep/recursion limit | Run fails |
| `QUALITY_REVIEW_INVALID` | Invalid QualityReview schema/route | Quality retry; else fail |
| `QUALITY_CHECK_FAILED` | Quality block or repairs exhausted | Run fails |
| `GUARDRAIL_REPORT_CONTENT_BLOCKED` | Report content/secret/SQL/CoT artifact check | Repair/block |
| `GUARDRAIL_SECRET_LEAK_BLOCKED` | Secret/DSN detected in output/trace/persistence payload | Block/fail; redact local logs |
| `GUARDRAIL_FINALIZE_BLOCKED` | Finalize attempted without validator approval or with pending violations | Run fails |
| `GUARDRAIL_ERROR` | Unexpected guardrail internal error (security/report) | Fail closed |
| `CHECKPOINTER_ERROR` | LangGraph checkpoint persistence error | Run fails; state not claimed persisted |

Event recording: every blocked/repair/redact decision is written; allow events
may be sampled/aggregated to avoid excessive rows (default log decisions at
agent/node/tool boundaries and all non-allow decisions). Event payloads are
sanitized/capped (e.g. 8 KB) and never contain secrets, raw reasoning, or full
result payloads.

## 7. Guardrail versioning and rollout

- Rules live in code with stable IDs and `AGENT_GUARDRAILS_VERSION`; every run
  records the version.
- New heuristics can start in shadow (`AGENT_GUARDRAIL_MODE=shadow` only for
  non-security rules) and are promoted after golden-eval review.
- Security guardrails cannot be disabled/shadowed via env; unit/integration
  tests assert this.
- Tests required for every new rule: allow case, violation case, boundary case,
  decision mapping, event sanitization, fail-closed behavior, and golden eval
  regression.
- Guardrail performance budget: deterministic checks should add negligible
  latency (target < 100 ms per boundary on normal payloads); heavy checks reuse
  existing SQL parse/validator logic. No extra LLM call is used for a
  security-critical guardrail.

## 8. What guardrails do not do

- They do not guarantee prompt-injection immunity; they reduce blast radius
  with least privilege, data/instruction separation, tool allowlists, and
  deterministic output gates.
- They do not replace Langfuse observability or the Quality Checker Agent;
  those add visibility/quality, not security authority.
- They do not perform general content moderation; off-topic rejection is a
  deterministic keyword-scope check on the question, not a full semantic
  classifier.
- They do not silently “fix” invalid evidence or ungrounded numbers; the
  validator rejects and routes repair/failure instead.

## 9. Guardrail test matrix (minimum)

| Area | Cases |
| --- | --- |
| Request/input | Valid full/question; empty/too-long question; extra fields; NUL/control chars; explicit delete/write/exfiltration → refusal/no tools; injection markers flagged |
| Model | Allowed alias; disallowed alias; malformed tool args; tool name not in agent allowlist; truncated output (`finish_reason=length`); reasoning content stripped; secret in response blocked/redacted |
| Tool | Non-Data-Analyst tool binding absent; allowed tool executes; SQL policy attack matrix from doc 05; duplicate columns; row/byte caps; timeout; cache reuse; policy violation limit |
| Evidence | Error evidence not citable; cross-run evidence id rejected; path `/args` rejected; array/object shape checks; dataset scope mismatch |
| Agent handoff | Missing AnalysisComplete/InsightSet/ReportDocument; invalid route; full-mode missing goal; insight follow-up cap; repair cap; quality review invalid route |
| Contents | Caveat missing; fraud label; forecast/margin claim; write confirmation; raw SQL in report; secret/DSN in text; CoT artifact |
| Graph | Recursion limit; per-agent turns; wall timeout; token/cost budget; cancel between nodes/model/tool; checkpoint failure mapping |
| Observability | Langfuse disabled; export failure fail-open; redaction modes; `metadata` mode has no text; no reasoning/secret in serialized spans; trace id nullable |
| Persistence | Event/evidence append-only; payload cap; no secret/CoT in DB; v1 rows compatibility |
