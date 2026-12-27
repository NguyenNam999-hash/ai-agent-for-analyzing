# 08 — Delivery Plan and Acceptance Checklist

## 1. Delivery strategy

Build in thin vertical slices, with deterministic verification first and the
real model integrated after the analytics tools and guardrails exist. This
reduces the chance that prompt tuning hides data/SQL bugs.

Suggested sequence:

```text
Phase 0  Decisions + provider spike
Phase 1  Data access prerequisites + curated analytics tools + baseline tests
Phase 2  Model gateway + harness + report validator + scripted tests
Phase 3  API + persistence + async worker + permissions
Phase 4  Frontend /analytics + /reports
Phase 5  Evaluation harness + golden baseline with DeepSeek V4.1 Flash 1214
Phase 6  Hardening + docs + demo sign-off
```

No calendar estimate is promised here; each phase ends with concrete
acceptance checks.

## 2. Phase 0 — Confirm decisions and provider spike

### Work

- Confirm the six decisions in [01-product-and-scope.md](01-product-and-scope.md)
  section 8 / [README](README.md).
- Create read-only role and precomputed basket stats prerequisites? Those are
  Phase 1 work, but confirm credentials/permissions with the DB owner now.
- **Provider spike (must happen before harness coding):**
  - call `opencode-go/deepseek-v4.1-flash` with the configured key/endpoint;
  - verify how variant `high` is selected and recorded;
  - verify OpenAI-style or provider-native tool/function calling, argument
    JSON, finish reasons, usage token fields (input/output/cache), context
    window, max output;
  - verify a minimal two-turn tool call and a `finalize_report` style call;
  - test retry/timeout behavior; capture pricing from current catalog and
    record `cost_table_version`;
  - if the provider protocol lacks direct tool calling or structured output,
    decide the gateway approach before Phase 2; do not build adapters blindly.

### Exit criteria

- Spike script/notes exist; exact request/response shape documented in
  `backend/app/analytics_agent/model_gateway.py` implementation plan.
- One successful tool-call round trip with the real model and variant `high`
  recorded (no production prompts yet).
- Decisions recorded; blockers identified.

## 3. Phase 1 — Data access and curated analytics tools

### Work

1. **DB prerequisites (owner role):**
   - create `retail_agent_ro`, grants, session limits (doc 05);
   - add `retail_vn.dataset_metadata` and seed for
     `retail_vn_online_retail_ii@1.0.0`;
   - build `retail_vn.basket_item_stats` and `retail_vn.basket_pair_stats`
     (pair count ≥ 10 invoice threshold) with refresh script; grant SELECT to
     `retail_agent_ro`;
   - verify access matrix and read-only role with smoke SQL.
2. **Backend analytics module:**
   - environment settings for `AGENT_DATABASE_URL`, dataset version, budgets;
   - read-only executor/connection pool with transaction settings and
     evidence envelope;
   - implement curated tools:
     - `get_dataset_semantics`,
     - `product_preferences`,
     - `seasonal_profile`,
     - `customer_segments`,
     - `purchase_trends`,
     - `detect_anomalies`,
     - `market_basket`;
   - implement `sql_policy.py` and `run_sql` tool;
   - define Pydantic argument/output models and JSON schemas matching doc 03/04.
3. **Tests:**
   - baseline expected values from doc 04/07 (or generate `expected_v1.json`);
   - reconciliation tests (category sums, segment counts, support/lift formulas);
   - SQL policy attack matrix from doc 05;
   - parameter validation, missing stats error, row/byte cap, timeout.

### Exit criteria

- All tool baseline tests pass against the loaded dataset; values match doc 04
  and doc 07 section 6 exactly (or documented tolerance).
- SQL policy tests pass; `retail_agent_ro` cannot read `public.users` or write.
- `market_basket` tool returns top pair 22386/85099B with 1,428 invoices,
  support 3.614%, confidence 63.61%, lift 6.264, well under 5 s.
- No live model required for this phase.

## 4. Phase 2 — Model gateway, harness, validator

### Work

1. **Report contract:** Pydantic models + JSON schema for `ReportDocument`,
   evidence envelope, tool args; validator rules from doc 03 section 10.
2. **Model gateway:** provider adapter for `opencode-go/deepseek-v4.1-flash`;
   variant config; usage/cost tracking; retries/timeouts; no fallback; secret
   redaction. Use the Phase 0 protocol notes.
3. **Harness:**
   - prompt builder `prompt-v1`;
   - static tool schemas; semantic card;
   - loop with state machine, budgets, cancellation checks, caching, repair
     loop, evidence store interface;
   - tool dispatch and error/observation formatting.
4. **Report validator + deterministic renderer:**
   - schema, scope, coverage, evidence pointers, numeric grounding, caveat
     checks, render specs;
   - Markdown renderer and structured `rendered` view model;
   - tests with good/bad reports.
5. **Fake model tests:** scripted `FakeModelClient` for:
   - clean full run (scripted tool calls + valid report);
   - invalid report → repair → success;
   - repair budget exhaustion;
   - malformed tool args, repeated calls, no-tool-call reminder, budget/timeout,
     cancel, SQL policy violation limit.
6. **First live smoke:** one `full` run and one targeted question with the real
   model, reading traces, not yet UI/API.

### Exit criteria

- Fake-model loop tests pass; report validator rejects ungrounded claims and
  missing goals; deterministic renderer produces Markdown/view model.
- Real model completes a full run with six valid goal sections and grounded
  claims within budgets (or errors are diagnosed and fixed).
- No report is saved unless validator approves.

## 5. Phase 3 — API, persistence, worker

### Work

- Alembic migration for `analytics_runs`, `analytics_evidence` (doc 02 section
  5) with indexes/constraints; verify upgrade/downgrade in test Postgres.
- Permissions `analytics:read`, `analytics:run` in `permissions.py`; tests for
  403 for missing permission.
- Service + routes for doc 06 endpoints:
  - `GET /api/analytics/dataset`,
  - `POST /api/analytics/runs`,
  - `GET /api/analytics/runs`,
  - `GET /api/analytics/runs/{id}`,
  - evidence list/detail,
  - export Markdown,
  - cancel.
- In-process async worker: queue, semaphore, startup stale-run recovery,
  per-user active/hourly limits, queue cap, feature flag.
- Run metadata: model/prompt/tools/dataset versions, token/cost usage, status,
  report/rendered JSON, error codes; no chain-of-thought.
- API tests: auth, validation, limits, polling states, export, cancel, no
  secrets leaked.
- Update `.env.example` / README deployment notes.

### Exit criteria

- API tests pass; full lifecycle works via HTTP with FakeModel and real model
  against test Postgres.
- Cancel and startup recovery behave per doc 02/06; disabled feature returns
  documented errors.
- DB migration tested on PostgreSQL 16; existing auth tests still pass.

## 6. Phase 4 — Frontend

### Work

- Remove placeholder flags from `/analytics`, `/reports`; add `/reports/:runId`
  (or query fallback).
- `/analytics`: dataset banner/caveat, full-run button, question input,
  language, active-run status/cancel, report view, evidence drawer, export.
- `/reports`: list/history, filters/pagination, report view.
- Accessible SVG/CSS bar/line charts derived from `rendered.blocks`; tables
  always shown.
- Client service hooks call existing `apiRequest` with memory token; polling
  with cleanup; error/empty/forbidden/disabled states.
- Vitest + Testing Library tests for screens/states; Playwright smoke with
  fake/stubbed backend if live model not in CI.

### Exit criteria

- `npm test`, `npm run lint`, `npm run build` pass.
- Full-run UI works end-to-end against backend; report sections all six goals
  display; evidence drawer opens; Markdown export downloads.
- Accessibility checks: keyboard operation, aria-live status, chart table
  fallback, status not color-only.
- Existing auth/e2e flows unaffected.

## 7. Phase 5 — Evaluation harness and baseline

### Work

- Create `evals/agent/` layout from doc 07; implement golden cases
  `E2E-01..E2E-14` and `expected_v1.json` generator/checker.
- Deterministic tests L1–L5 in CI; live-model eval runner with matrix config.
- Run baseline with `deepseek-v4.1-flash` variant `high`: 14 cases × 3 runs;
  record pass matrix, facts matched, grounding, policy, latency, tokens, cost.
- Inspect failures; iterate on prompt/tool descriptions/validator hints (version
  changes!) and rerun. If model instability persists, test `max` variant or
  adjust budgets; document results.
- Optional narrative rubric review for a sample.

### Exit criteria

- Release gates in doc 07 section 8 met or explicitly waived with documented
  reasons and risk acceptance.
- Baseline results stored; model/prompt/tool/dataset versions recorded.
- Repeat run shows stable deterministic values and no policy/grounding failures.

## 8. Phase 6 — Hardening and handover

### Work

- Load/performance check: concurrent runs (2) on DB; p95 run time; slow SQL
  alerts; pool exhaustion; no app DB lock contention.
- Logging/metrics dashboards or documented queries; cost alert/budget.
- Secret rotation instructions for model key and DB role; feature flag docs.
- Runbook: how to reload dataset + refresh pair stats + update metadata; how
  to re-run eval; how to roll back model/prompt version; how to recover
  failed/stale runs.
- Update README with analytics feature summary and links.
- Demo: full six-goal run, targeted question, evidence drawer, unsupported
  question refusal, export.

### Exit criteria

- Runbook complete; operator can rebuild/refresh eval and reload data.
- Cost, timeout, and failure limits verified; no unvalidated draft can reach
  `completed`.
- User accepts demo report and docs.

## 9. Acceptance checklist (MVP)

### Data and tools

- [ ] `retail_agent_ro` exists with SELECT only on `retail_vn`; cannot read
      `public.users` or write.
- [ ] `dataset_metadata` seeded and verified by run service.
- [ ] `basket_item_stats` / `basket_pair_stats` built and used by market basket
      tool; no live 35 s pair join.
- [ ] All six curated tools pass baseline tests against doc 04/07 values.
- [ ] `run_sql` satisfies doc 05 SQL policy test matrix.

### Harness

- [ ] Model `opencode-go/deepseek-v4.1-flash`, variant `high`, recorded on each
      run; no silent fallback.
- [ ] Loop enforces step/tool/time/token/cost/repair limits.
- [ ] Report validator checks schema, six goals, evidence refs, grounding,
      caveats, render specs; repair loop works.
- [ ] Tool errors become observations; malformed output cannot complete a run.
- [ ] Trace/evidence persisted without chain-of-thought or secrets.

### API / UI

- [ ] Endpoints and status codes from doc 06 work; auth/permission checks pass.
- [ ] `/analytics` can run full and question modes, show states/report/evidence,
      cancel, export; `/reports` lists history.
- [ ] All UI states accessible and tested; existing auth tests/smoke pass.

### Evaluation

- [ ] Deterministic L1–L5 pass in CI.
- [ ] Golden E2E suite run with results; release gates met or documented waiver.
- [ ] Cost/latency targets measured and recorded.
- [ ] Baseline report saved for future comparisons.

### Documentation / operations

- [ ] README, runbook, env example, migration notes updated.
- [ ] Demo script and known limitations documented.
- [ ] Data reload procedure includes pair stats refresh + version bump + eval
      re-baseline.

## 10. Risk register and mitigations

| Risk | Likelihood | Impact | Mitigation / trigger |
| --- | --- | --- | --- |
| Provider lacks direct tool calling / variant parameter | Medium | High (blocks Phase 2) | Phase 0 spike before coding; use gateway if needed |
| Flash model fills report incorrectly or loops | Medium | Medium | Curated tools + strict schema + repair loop + budgets; eval measures |
| Model invents numbers or citations | Low–Medium | High | Evidence-only claims, resolved paths, numeric grounding validator |
| Slow SQL / pair join | Known for live join | High for timeout | Precomputed basket stats; 5 s timeout; tune queries; monitor |
| Agent DB role misconfigured | Low | High | Dedicated role, grants review, access tests, read-only transactions |
| Prompt injection through product descriptions | Low (synthetic) | Medium | Data/instruction separation, no external tools, read-only DB |
| Run cost overruns | Medium | Medium | Token/cost budgets, per-user limits, prompt caching, eval cost tracking |
| Async run lost on restart | Medium in dev | Low–Medium | Startup recovery; worker upgrade path; document |
| Dataset definition drift | Medium | High | Version marker + expected baseline; changes require tools/eval version bump |
| Scope creep (forecasting, churn, real VN data) | Medium | Medium | Explicit non-goals; `insufficient_data` behavior + golden traps |

## 11. Demo script (end-of-project)

1. Open `/analytics`; show dataset banner (version, date range, clean counts,
   benchmark caveat).
2. Click **Run full 6-goal analysis**; show queued/running state, evidence count,
   cancel availability.
3. Completed report: executive summary, six sections, citations; open an
   evidence drawer for market basket or product preferences.
4. Ask targeted question: "Compare Jan–Nov 2022 with Jan–Nov 2021" → show
   revenue/invoice/AOV nuance and caveats.
5. Ask unsupported question: "What is gross margin by category?" → proper
   limitation.
6. Export Markdown; open `/reports` history and reopen.
7. Show eval summary: golden pass matrix, grounding/policy checks, cost/latency.

## 12. Decisions needed before Phase 1 coding

1. **Model provider access:** endpoint/API key or gateway for
   `opencode-go/deepseek-v4.1-flash`; who owns the key and spend cap?
2. **Mode scope:** both `full` and `question` in v1 (recommended) or full only?
3. **Language:** follow question/UI (recommended); any fixed report language?
4. **Runtime:** in-process async worker for v1 (recommended) or external queue
   required now?
5. **Roles/visibility:** analytics permissions for both roles and shared
   workspace visibility (recommended) or per-user private runs?
6. **Database permissions:** confirmation that the owner can create
   `retail_agent_ro`, `dataset_metadata`, and basket stats tables/grants.

Once these are confirmed, Phase 1 can start with the read-only role, stats
tables, curated tools, and SQL policy.
