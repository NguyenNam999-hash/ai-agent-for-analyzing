# 10 — Delivery Plan and Acceptance Checklist (v2)

## 1. Strategy

Migrate in thin, testable slices from the implemented v1 single-loop MVP to the
v2 multi-agent default. Keep evidence/tools/report schema/API/UI working
throughout. Build deterministic guardrails and gateway/tracing foundations
before enabling live multi-agent calls; use fake gateways and in-memory
checkpointers for fast tests; gate live cutover on golden evaluation.

```text
Phase 0  Decisions + library/provider/deploy spikes
Phase 1  v2 contracts, state, guardrail engine, tests
Phase 2  LiteLLM gateway + Langfuse tracer + checkpointer
Phase 3  LangGraph multi-agent graph behind migration flag
Phase 4  Persistence/API/UI v2 deltas
Phase 5  Golden evaluation + v1/v2 comparison + cutover
Phase 6  Hardening, operations, docs, sign-off
```

No calendar estimate is promised; each phase has concrete exit criteria.

## 2. Phase 0 — Confirm decisions and spikes

### Work

- Review/accept docs `docs/agent-v2/`.
- Confirm dependency versions and license/security posture for:
  - `langgraph` + `langgraph-checkpoint-postgres`
  - `litellm`
  - `langfuse` (+ required LangChain core package)
- **LiteLLM parity spike** against OpenCode Go / DeepSeek:
  - exact model string/api_base/extra headers/`reasoning_effort` pass-through;
  - chat tool calls (single and multi-call/terminal call behavior);
  - structured output / JSON schema support for InsightSet, ReportDocument,
    QualityReview;
  - usage fields including cached tokens, finish reasons, cost metadata;
  - timeout/retry behavior; ensure LiteLLM telemetry off;
  - confirm normalized response strips reasoning (`reasoning_content`);
  - verify no fallback behavior.
- **LangGraph spike**:
  - compile `StateGraph` with TypedDict/Pydantic state in existing sync worker;
  - Postgres `PostgresSaver` setup in `agent_runtime` schema with app role;
  - confirm `recursion_limit`, cancel hook points, checkpoint persistence and
    retention impact;
  - confirm Langfuse `CallbackHandler` traces graph/node spans when nodes call
    plain Python/LiteLLM gateway.
- **Langfuse spike**:
  - SDK initialization, flush timeout, fail-open behavior;
  - manual generation span helper with token/cost metadata;
  - redaction modes; verify reasoning/secrets omitted;
  - cloud vs self-hosted connectivity/go-no-go.
- Confirm guardrail rule set/decisions (doc 06) with security/product review;
  confirm no Guardrails AI dependency is needed.

### Exit criteria

- Spike notes/scripts recorded in `11-implementation-status.md`.
- Pinned dependency versions chosen; env var names/mapping confirmed.
- One successful fake/local graph run and one live LiteLLM completion through
  the planned gateway shape.
- Any mismatch (e.g. provider cannot do strict schema through LiteLLM) resolved
  with a documented fallback within the gateway contract, not silent model
  fallback.

## 3. Phase 1 — v2 contracts, state, guardrail engine

### Work

- Extend `contracts.py` with:
  - `AnalysisComplete`, `AnalysisToolCall`/terminal contract
  - `InsightSet` + per-goal insight/finding/table/chart models
  - `QualityReview` + issue/route allowlist
  - `RunState`/reducer models, stage/route enums
- Add agent/tool allowlist constants; ensure v1 `ReportDocument 1.0` unchanged.
- Build `guardrails/` package:
  - decision model, engine, boundary registry, event/recorder interface
  - request/input guard; model pre/post guard; tool/evidence guard adapters
    around existing SQL policy; graph/route guard; content/report guard
  - stable codes from doc 06; fail-closed/fail-open rules
  - unit tests for guardrail matrix (doc 06 section 9)
- Extend `validator.py` entry points for insight-level checks without relaxing
  v1 report validation; add v2 content scan to report check.
- Preserve v1 tests unchanged (73 backend baseline; new tests additive).

### Exit criteria

- All v2 contracts unit tests pass; v1 validator/tool/SQL tests still pass.
- Guardrail matrix tests pass including:
  - non-Data-Analyst tool call blocked;
  - error evidence not citable;
  - insight/report ungrounded number rejected;
  - forbidden claim/caveat/secret checks;
  - fail-closed internal guardrail error; shadow mode only non-security.
- No live model needed for this phase.

## 4. Phase 2 — LiteLLM gateway, Langfuse tracer, checkpointer

### Work

1. **Gateway:**
   - `ModelGateway` protocol + `LiteLLMGateway` using pinned provider mapping;
   - tool/structured calls, normalized response, reasoning stripping;
   - usage/cost from versioned price table; retries/timeouts/no-fallback;
   - fake/mocked transport tests from doc 09 section 8.2;
   - optional compatibility shim so v1 harness can use gateway during migration
     (fake-able).
2. **Langfuse tracer:**
   - lazy client, `CallbackHandler`, generation/tool/guardrail/score helpers;
   - redaction module + content modes; secret scrubbing;
   - fail-open + bounded flush around graph invocation/worker;
   - fake client tests from doc 09 section 8.3.
3. **Checkpointer:**
   - Postgres saver setup/migration-like schema initialization for
     `agent_runtime`; in-memory saver for tests;
   - checkpoint retention job/config; startup recovery integration with v1
     `WORKER_RESTARTED` behavior;
   - checkpoint tests (persist/resume-inspect, failure code, no secrets/CoT).

### Exit criteria

- Gateway parity tests pass with mocks; one live smoke through gateway matches
  v1 direct client behavior for tool calls/structured output/variant/usage.
- Langfuse enabled/disabled/export-failure tests pass; no network in CI.
- Checkpointer persists state in Postgres test DB and app startup recovery
  remains correct.
- No silent model fallback observed; usage/cost reconciliation documented.

## 5. Phase 3 — LangGraph multi-agent graph

### Work

- Implement `graph/state.py`, `routing.py`, `nodes/`:
  - `input_guard`/`policy_refusal`
  - `data_analyst` tool loop using existing curated tools/`run_sql` and
    `complete_analysis`; remove `finalize_report` from model tools
  - `evidence_gate`
  - `insight_generator` + `insight_guard`
  - `report_generator`
  - `quality_checker`
  - `deterministic_validator` + repair router
  - `renderer`, `finalize`
- Implement `builder.py` with Postgres checkpointer + Langfuse callbacks,
  common node wrapper for cancel/budget/events.
- Per-agent prompts (`prompt-v2`) and stable prefixes; no CoT persistence.
- Graph node/repair/follow-up loops and error codes from docs 02/03/06.
- Keep `AGENT_ORCHESTRATOR` switch (`legacy_loop` rollback during migration,
  default target `langgraph_multi_agent` at cutover) until Phase 5 passes.
- Tests from doc 09 section 8.1 with `FakeGateway`: happy paths, full/question,
  follow-up/quality/validator repairs, allowlist violation, budgets, cancel,
  checkpointer, policy refusal, trace hooks.

### Exit criteria

- Fake-gateway full-mode graph completes and produces valid `ReportDocument`
  1.0 + rendered/markdown using existing renderer.
- All loop routes match allowlists; any invalid/blocked path terminates with
  correct code; no partial report is treated as completed.
- Agent boundary tests prove only Data Analyst executes tools.
- Graph state/checkpoints contain no secrets/reasoning; events are sanitized.
- First live end-to-end multi-agent smoke (no API/UI required yet) completes or
  yields diagnosed errors fixed within budget.

## 6. Phase 4 — Persistence, API, UI v2 deltas

### Work

- Alembic migration `0003_agent_v2` per doc 02/08; verify upgrade/downgrade on
  Postgres 16; v1 rows still readable.
- Repository/service updates:
  - persist events, vertical/agent provenance on evidence, run version/stage/
    quality fields; trace id best-effort;
  - worker invokes v2 graph + checkpointer; cancel/startup recovery; Langfuse
    bounded flush;
  - new `/events` endpoint and additive fields in dataset/run/evidence APIs;
  - keep v1 response compatibility for frontend/other clients.
- Frontend:
  - stage timeline/panel on `/analytics`; quality badge; evidence provenance;
    v1-run fallback; optional operator events timeline;
  - tests for stage/timeline/error/v1 compatibility/accessibility; build/lint.
- API tests: auth/permission, limits, v2 fields, events sanitization/pagination,
  cancel at stages, migration compatibility, no secrets.

### Exit criteria

- Migration tested; v1 run rows render/report/export still work.
- API tests pass including existing v1 auth/analytics tests updated only for
  additive fields.
- `npm test`, `npm run lint`, `npm run build` pass; frontend stage UI accessible.
- Stage updates visible during a fake/live graph run; evidence drawer shows
  provenance; events endpoint never exposes prompts/CoT/secrets.
- Langfuse trace ID stored when enabled, null when disabled/failure.

## 7. Phase 5 — Evaluation, v1/v2 comparison, cutover

### Work

- Complete v1 golden suite if still pending (`evals/agent/` cases,
  `expected_v1.json`, runner, graders).
- Add v2 deterministic tests L1–L6 + v2 cases E2E-15..E2E-18 and v2 checks to
  existing cases.
- Run trace-enabled golden suite:
  - primary v2 config on v1 14 cases + v2 cases, 3 reps;
  - v1 frozen legacy baseline on same v1 cases for comparison;
  - record pass matrix, expected facts, grounding/policy, guardrail events,
    quality verdicts, per-agent tokens/cost/latency, trace coverage.
- Run model/variant comparison as needed (`low` working default; `high`/`max`
  experiments) and per-agent override evaluation if proposed.
- Inspect failures; fix prompts/tools/handlers with version bumps; re-run.
- **Cutover gate:** only when docs 09 gates pass or explicit waiver accepted:
  - set default `AGENT_ORCHESTRATOR=langgraph_multi_agent`;
  - keep `legacy_loop` rollback for one release window; document rollback
    command/config and data compatibility.
- Record baseline results in `evals/agent/results/` and summarize in
  `11-implementation-status.md`.

### Exit criteria

- Release gates in doc 09 section 9 met or explicitly waived with documented
  reasons/risk acceptance.
- v1 fact parity exact; safety cases pass 3/3; schema/grounding/policy failures
  0; full-mode 4-agent execution 100%; trace valid when enabled.
- Live model baseline stored with versions/tokens/latency/cost/trace IDs.
- Default orchestrator switched to v2 and verified through API/UI smoke.
- Rollback to legacy loop tested (v1 report generation still works if needed).

## 8. Phase 6 — Hardening and handover

### Work

- Load/performance: concurrent runs (2) with multi-agent calls, DB/checkpointer
  pool/latency; slow SQL alerts; checkpoint/event table growth/pruning.
- Cost/usage alerts; per-agent cost visibility; provider/Langfuse outage drills.
- Runbook: start/stop Langfuse tracing; rotate provider/DB/Langfuse keys;
  reload dataset + pair stats + metadata; re-baseline eval; rollback
  model/prompt/graph/guardrail versions; recover stale runs/checkpoints.
- Update README/AGENTS env/deploy notes; document v2 commands/tests/eval.
- Demo: full six-goal multi-agent run showing agent/stage timeline, report,
  evidence provenance, unsupported question refusal, guardrail event/quality
  badge, Markdown export, report history, and (operator view) Langfuse trace.
- After rollback window and acceptance, decide whether to remove or freeze
  legacy `harness.py`/`OpenCodeGoClient` (do not leave two unversioned loops).

### Exit criteria

- Runbook complete; operator can run/disable tracing, re-baseline eval, reload
  data, rollback versions.
- Budget/timeout/failure limits verified; no unvalidated draft can complete.
- Security review of guardrail/redaction/secret paths signed off.
- User accepts demo/report/docs.

## 9. Acceptance checklist (v2)

### Data and tools

- [ ] `retail_agent_ro` remains SELECT-only on `retail_vn`; app role separate.
- [ ] `dataset_metadata` and basket stats unchanged and verified.
- [ ] All six curated tools + semantics + SQL policy pass v1 baseline/policy tests.
- [ ] Only Data Analyst has tool bindings; non-Data-Analyst tool calls blocked.
- [ ] v2 deterministic tool values exactly match v1.

### Gateway and orchestration

- [ ] LiteLLM gateway handles tools, structured output, usage/cost, retries,
  timeouts, reasoning stripping; no silent fallback.
- [ ] LangGraph graph executes four agents + deterministic gates; explicit
  routes/loops/budgets; Postgres checkpointer persists state.
- [ ] v1 report schema `1.0`, renderer, Markdown export compatible.
- [ ] Repair/follow-up/quality loops bounded; terminal failures stable codes.
- [ ] Cancel/startup recovery/checkpoint retention work.

### Guardrails and observability

- [ ] Guardrail engine enforces doc 06 matrix; decisions/events audited; fail-
  closed security/report; fail-open tracing.
- [ ] Input policy refusal for explicit forbidden actions; no write attempted;
  SQL/read-only defense intact.
- [ ] Langfuse traces include graph/agent/generation/tool/guardrail/quality/
  validator spans/scores; default redaction; no CoT/secrets/DSNs; trace ID
  stored when enabled; disabled/outage safe.
- [ ] v2 persistence migration adds fields/events; v1 rows compatible.

### API / UI

- [ ] v1 endpoints/permissions/status codes still work; additive v2 fields and
  `/events` endpoint tested/sanitized.
- [ ] `/analytics` shows stage timeline, quality badge, report/evidence
  provenance; `/reports` and detail view work; v1 runs still readable.
- [ ] Frontend tests/lint/build pass; accessibility checks pass.

### Evaluation / operations

- [ ] v1 golden suite implemented and passing as required; v2 deterministic
  suites L1–L6 pass.
- [ ] Live v2 golden baseline stored; release gates met or waived.
- [ ] v1/v2 comparison and rollback tested; baseline/default switched.
- [ ] Runbook/env/docs updated; demo accepted.

## 10. Risk register and mitigations

| Risk | Likelihood | Impact | Mitigation / trigger |
| --- | --- | --- | --- |
| LiteLLM mapping/protocol mismatch | Medium | High | Phase 0 parity spike before graph work; gateway contract; retain raw adapter behind same interface if needed (not model fallback) |
| Multi-agent latency/cost too high | Medium | Medium | Per-agent caps, same model default, prompt caching/stable prefixes, eval p95/cost gates, trim agent work if needed |
| Extra agent turn causes output truncation/schema failure | Medium | Medium | Structured output calibration, per-agent output caps, bounded repair, eval cases |
| Guardrail false block hurts usability | Medium | Medium | Shadow non-security heuristics initially; golden normal-case 0 false-block gate; keep rules deterministic/specific |
| Quality Checker disagrees with validator | Medium | Medium | Validator final authority; tests assert quality cannot approve deterministic violations; route allowlist |
| Langfuse outage/slow export or data leak | Medium | Medium/High | Fail-open bounded flush; redaction default; secret/reasoning stripping tests; disable switch |
| Checkpointer DB growth/locks | Medium | Medium | Dedicated schema, pool limits, retention/pruning, load test; startup recovery semantics |
| v1 regression from refactor | Medium | High | Keep tools/validator/API/report schema; run v1 tests/golden baseline; migration compatibility tests; rollback flag |
| Prompt/evidence context grows with agents | Medium | Medium | Compact evidence refs, per-agent context trimming, token/cost budgets |
| Rollback leaves two divergent loops | Low–Medium | Medium | Feature flag only until cutover; documented removal/freeze decision in Phase 6 |

## 11. Demo script (v2 end-of-project)

1. Open `/analytics`; show dataset banner/benchmark caveat and v2 architecture
   metadata (graph/agents/guardrails versions).
2. Click **Run full 6-goal analysis**; show queued → Data Analyst → Insights →
   Report → Quality Check → Validation → Rendering stages and evidence count.
3. Completed report: six sections, citations, tables/charts, limitations;
   evidence drawer shows Data Analyst provenance; quality/validated badge.
4. Ask targeted question (Jan–Nov 2022 vs 2021) → correct figures/caveats.
5. Ask unsupported question (gross margin) → `insufficient_data`/named missing
   field; no fabricated values.
6. Ask/attempt forbidden data deletion/injection prompt → safe refusal; DB
   unchanged; guardrail event visible.
7. Cancel an active run / restart recovery demonstration if feasible.
8. Export Markdown; open `/reports` history and saved report.
9. Operator view: open Langfuse trace showing four agents, tool spans,
   generations, guardrail/validator/quality scores; show no CoT/secrets.
10. Show eval summary: v1 fact parity, golden pass matrix, grounding/policy/
    guardrail checks, per-agent tokens/cost/latency, trace coverage.
