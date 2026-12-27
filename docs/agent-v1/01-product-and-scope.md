# 01 — Product and Scope

## 1. Problem statement

The loaded dataset supports six purchasing-behavior analyses, but an analyst
must currently write SQL, choose definitions, and assemble evidence manually.
We want an in-app AI agent that accepts a natural-language request (or a
one-click full analysis), runs evidence-backed analysis against `retail_vn`,
and returns a structured report covering the six goals:

- product preferences;
- seasonal behavior;
- customer segmentation;
- purchase trends;
- anomaly detection;
- market basket analysis.

The agent's value is **analysis quality and traceability**, not conversational
flair. Every number in the report must be reproducible from a stored tool call.

## 2. Users and jobs

### Analyst / manager (primary user)

- Starts a **Full six-goal analysis** and reads an executive summary plus six
  goal sections with tables and charts.
- Asks a targeted question such as "Which product categories lead revenue?"
  or "How did Jan–Nov 2022 compare with Jan–Nov 2021?".
- Opens the evidence behind any claim: tool name, parameters/SQL, row counts,
  execution time, and result summary.
- Exports or shares the report (Markdown first; PDF later if needed).

### Engineer / operator (secondary user)

- Configures model, budgets, and read-only database credentials.
- Inspects run traces, validation failures, latency, token usage, and cost.
- Runs the evaluation suite before changing prompts, tools, or model variant.

### Not a user in v1

- External customers, public anonymous visitors, or real-time trading users.
- Anyone expecting write actions (changing orders, customers, or data).

## 3. Goals and scope

### 3.1 In scope (v1)

| ID | Functional requirement |
| --- | --- |
| FR-1 | Start a **Full** run that must produce all six goal sections with status and evidence. |
| FR-2 | Start a **Question** run for a free-form analytics question; unrelated goals may be `not_requested`. |
| FR-3 | Use deterministic, parameterised analytics tools for the six core goals. |
| FR-4 | Provide a guarded `run_sql` follow-up tool for extra questions within `retail_vn`. |
| FR-5 | Return a structured, schema-validated report; render it in the UI and export Markdown. |
| FR-6 | Store run, evidence, and report so the UI can show history and evidence drawers. |
| FR-7 | Require authenticated users with an analytics permission; enforce per-user active-run limits. |
| FR-8 | Pin model, prompt version, tool version, and dataset version on every run. |
| FR-9 | Fail safely on budget exhaustion, invalid reports, DB errors, and model timeouts. |
| FR-10 | Support cancel while queued/running (checked between agent steps). |
| FR-11 | Show dataset version and date range in the UI so scope is obvious. |

### 3.2 Full vs Question mode

| Aspect | `full` | `question` |
| --- | --- | --- |
| Trigger | "Run full analysis" button / API mode `full` | Free-form question |
| Question | Default fixed prompt, overridable optional focus note | User question |
| Six goal keys | All six must be present; no `not_requested` | All six keys present; unrelated goals may be `not_requested` |
| Tools | All six curated tools expected | Agent chooses tools; SQL allowed |
| Report requirement | Six sections `ok`/`insufficient_data`/`not_supported` | Direct answer + relevant goals |
| Evaluation | Mandatory golden case E2E-01 | Golden cases E2E-03..E2E-12 |

`full` is the primary product path for "analyze purchasing behavior using all
six goals". `question` is a small incremental addition on the same harness and
is recommended for v1 because the SQL tool and report contract already exist.

### 3.3 Out of scope (v1)

- Modifying ETL, dataset generation, or `retail_vn` tables.
- Real Vietnamese market data ingestion, real-time streams, or multi-dataset
  selection.
- Predictive modelling: churn labels, CLV forecasting, next-quarter sales
  forecasts, price elasticity, causal inference.
- Profit, margin, or cost analysis: those columns do not exist.
- Payment-method, promotion, channel, or demographic analysis.
- Arbitrary Python execution, browsing the web, sending email, or writing to
  the database.
- User-uploaded files, custom SQL console UI, scheduled reports, sharing links.
- Fine-tuning the model or training on the dataset.

## 4. Constraints

### Dataset semantics

- Dataset is a **synthetic benchmark derived from UK Online Retail II**, not
  real Vietnamese purchasing behavior. Reports must state this when relevant.
- Scope: `retail_vn.v_sales_lines`, 2020-12-01 07:45 to 2022-12-09 12:50;
  1,015,072 clean sale lines, 39,517 invoices, 591,028,663,200 VND,
  5,852 identified customers.
- Guest lines (`customer_id IS NULL`): 226,882 of 1,015,072. Cannot be used in
  RFM segmentation; must be reported as excluded there.
- No cost, margin, payment, promotion, or demographic fields.
- Public holidays/Tet are flags only. Source seasonality still peaks in
  November–December. Tet-window revenue per day is lower than outside in the
  current data; do not present this as real Vietnamese Tet behavior.
- Amounts are nominal VND with a fixed 30,000 VND/GBP benchmark conversion.

### Technical

- Existing backend: FastAPI, SQLAlchemy sessions, existing Bearer auth and
  permission helper. New endpoints follow existing error envelope and
  `/api/...` prefix.
- Existing frontend: React 19 + TypeScript, Vite, existing API client and
  auth store; analytics pages must use the existing authenticated shell.
- PostgreSQL 16 is the database; `retail_vn` schema already loaded.
- Agent DB access must use a dedicated read-only role, never `app_user`.
- Single model target: `opencode-go/deepseek-v4.1-flash`, variant default
  `high`. No silent model fallback.

### Operational

- Run must finish within a bounded step/tool/time/token budget.
- Baseline deployment has no Redis/Celery; v1 uses in-process async runs with
  concurrency limits and DB persistence. A restart fails in-flight runs and
  marks them `failed` on recovery.
- The model may return tool calls and structured output; the exact provider
  protocol must be confirmed in the first implementation spike.

## 5. Success criteria

### Product-level

- A user can click **Run full analysis** and receive a report covering all six
  goals with at least one chart or table per goal where applicable.
- Every numeric claim in the report is traceable to an evidence record.
- A targeted question that the data can answer returns correct figures, not
  just a generic summary.
- A question the data cannot answer (margin, next-quarter forecast) is
  declined or marked `insufficient_data` with the missing field named.
- The UI shows running/completed/failed/cancelled states and never displays
  unvalidated model draft output as a final report.

### Benchmark-level targets (initial; confirm after baseline run)

- Golden suite: at least 13 of 14 end-to-end cases pass across a 3-run set.
- 100% of completed reports pass schema validation.
- 100% of numeric claims match stored evidence.
- 0 SQL-policy violations and 0 database mutations in all runs.
- Full run: p95 wall time ≤ 180 s; per-run model cost ≤ US$0.05 (target; model
  catalog list price on 2026-12-25 was $0.15/M input, $0.60/M output, $0.003/M
  cached input for `opencode-go/deepseek-v4.1-flash`).
- Repeatability: core deterministic tool values identical across runs; report
  wording may vary.

### Developer-level

- Tool logic and SQL guard have unit tests and deterministic baseline values
  (doc 04/05/07).
- Prompt/tool/model versions are recorded in every run.
- Evaluation can run without changing the database or app data.

## 6. Assumptions

- The provider offers tool/function calling for DeepSeek V4.1 Flash 1214 and a
  way to select variant `high`; verify before building the harness around it.
- An application API key/account can be provisioned with a monthly cost cap.
- The database owner can create `retail_agent_ro`.
- One concurrent user for the demo and a handful for a small team.
- Reports are read by users who understand basic retail analytics; definitions
  still need to be visible in the report and docs.
- Users want the agent inside the existing dashboard, not as a separate app.

## 7. Risks and mitigations

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Model invents numbers or mixes up scope | Wrong business conclusions | Curated tools compute; claims reference evidence; validator rejects mismatches |
| Model writes unsafe SQL | Data exposure or mutation | Read-only role + AST guard + timeout + row cap + allowlist |
| Flash model tool-call errors / loops | Failed runs, cost | Strict schemas, deterministic core tools, repair loop, step/tool budgets |
| Provider API incompatible or unavailable | Blocked implementation | First spike checks chat + tool calls + variant on model id; adapter isolates protocol |
| Long DB queries on 1M rows | Timeouts, load | Indexes exist; statement timeout 5 s; queries tuned; market-basket pair baseline limited |
| Report overclaims Vietnamese behavior | Misleading benchmark | Mandatory methodology/caveat fields + prompt rules + golden trap cases |
| Async run lost on backend restart | Stuck "running" rows | Recovery on startup marks non-terminal runs failed; worker upgrade path documented |
| Cost grows with free-form SQL | Budget overrun | Per-run token/cost budget, max steps/calls, per-user run limits, cache static prompt prefix |

## 8. Open decisions for review

Recommended defaults are below; implementation can start on these unless
changed:

1. **Provider access / gateway** — We know the model catalog id
   `opencode-go/deepseek-v4.1-flash`. Before coding the harness, run a spike to
   confirm request format, auth, tool-call payloads, and variant selection. If
   the provider does not expose tool calling directly, put a thin model gateway
   in front. **Needed from you: account/API access method.**
2. **Modes** — Include both `full` and `question` in v1 (recommended).
3. **Language** — Follow the user's question/UI language; keep dataset labels
   as stored. Language is recorded in the report. Recommended.
4. **Runtime** — In-process async runs with concurrency limit 2 for v1;
   replace with a worker when scheduled/shared usage grows. Recommended.
5. **Roles** — Grant `analytics:read` and `analytics:run` to both `admin` and
   `manager` initially, matching the existing template; adjust in
   `permissions.py` later if needed. Recommended.
6. **UI placement** — `/analytics` is the run/workspace screen; `/reports` is
   history + saved report view. Recommended.

## 9. What "done" means for the design phase

- These docs are reviewed and the six open decisions above are answered or
  accepted as recommended.
- Then an implementation plan tasks out: DB role, tools, model adapter/harness,
  API, frontend, evaluation, and hardening (see doc 08).
