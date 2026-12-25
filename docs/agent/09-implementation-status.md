# 09 — Implementation Status (MVP)

Status date: 2026-12-25  
Scope delivered: Phase 0–4 + partial Phase 5 (live smoke run); full golden eval
suite in docs/agent/07 is not implemented yet.

## 1. What now exists

### Database and prerequisites

- `retail_agent_ro`: read-only login role, SELECT only on `retail_vn`, session
  defaults `default_transaction_read_only=on`, statement timeout 5 s.
- `retail_vn.dataset_metadata`: seeded for
  `retail_vn_online_retail_ii@1.0.0`.
- `retail_vn.basket_item_stats` (4,725 rows) and
  `retail_vn.basket_pair_stats` (pair counts >= 10 invoices) built by
  `scripts/dataset/setup_analytics_prereqs.py`.
- Alembic migration `0002_analytics_agent` adds `analytics_runs` and
  `analytics_evidence` (in `public`, alongside auth tables).
- `public.analytics_runs` stores model/prompt/tool/dataset versions, usage,
  status, validated report JSON, rendered JSON and report Markdown.

### Backend

| File | Role |
| --- | --- |
| `backend/app/analytics_agent/contracts.py` | Tool arg + ReportDocument Pydantic models |
| `backend/app/analytics_agent/sql_executor.py` | SQL policy (sqlglot), read-only psycopg execution, row/byte caps |
| `backend/app/analytics_agent/tools.py` | Seven curated tools: semantics + six goals |
| `backend/app/analytics_agent/tool_schemas.py` | OpenAI-compatible tool schemas |
| `backend/app/analytics_agent/prompts.py` | `prompt-v1` system/user prompts |
| `backend/app/analytics_agent/model_gateway.py` | OpenCode Go OpenAI-compatible chat-completions client |
| `backend/app/analytics_agent/validator.py` | Schema, coverage, evidence path, numeric grounding, caveat checks |
| `backend/app/analytics_agent/renderer.py` | Deterministic UI blocks + Markdown export |
| `backend/app/analytics_agent/harness.py` | Agent loop, tools, caching, repair loop, budgets |
| `backend/app/services/analytics_service.py` | Run service, persistence, in-process worker, cancel, recovery |
| `backend/app/api/routes/analytics.py` | `/api/analytics/*` endpoints |
| `backend/migrations/versions/0002_analytics_agent.py` | Migration |

Verified provider protocol (from `GET https://opencode.ai/inference/go/v1/models`
and a live spike on 2026-12-25):

- Base URL: `https://opencode.ai/inference/go/openai/v1`
- Chat completions: `POST /chat/completions` (OpenAI-compatible messages/tools)
- Model ID: `deepseek-v4.1-flash` ("DeepSeek V4.1 Flash 1214")
- Reasoning effort field accepted: `reasoning_effort` with `low`, `high`,
  `max`; response may include `reasoning_content` (not stored/logged by app)
- Tool calling supported; structured output supported; context 1,000,000;
  max output 384,000; temperature supported
- Verified tool-call loop with the app's real tools and finalize rep
- Recommended client headers sent: identifying `User-Agent` and stable
  `x-opencode-session` per run

### Frontend

- `/analytics`: dataset banner + benchmark caveat, **Run full 6-goal analysis**
  button, free-form question input, live status polling (1.5 s), cancel,
  evidence drawer, report view (six goals, findings, tables, accessible
  bar/line/hbar charts, limitations), Markdown export.
- `/reports`: run history with status filter/pagination and links to saved
  reports.
- `/reports/:runId`: saved report view with polling while active, evidence
  drawer and export.
- Dashboard copy updated to reflect live Analytics/Reports modules (Settings
  remains the only placeholder).
- No new chart dependency; accessible SVG/CSS charts + table fallbacks.

### Configuration files changed

- `backend/.env`: `AGENT_ENABLED=true`, `AGENT_DATABASE_URL` (read-only role),
  `AGENT_DATASET_VERSION` set by `scripts/dataset/setup_analytics_prereqs.py`.
- `backend/.llm.env`: user-provided `LLM_API_KEY` + `LLM_MODEL=deepseek-v4.1-flash`
  loaded via `env_file=(".env", ".llm.env")` in `Settings`.
- `backend/.llm.env.example`, `backend/.env.example`: placeholders documented.
- Root `.env`: add `RETAIL_AGENT_PASSWORD` for Docker Compose's `db` host DSN.
- `docker-compose.yml`: backend service loads `./backend/.llm.env`; passes
  `AGENT_ENABLED`, container-host `AGENT_DATABASE_URL`, variant/timeout/output
  settings.

## 2. Runtime deltas from the design baseline (docs 01–08)

These are deliberate changes after live testing; design docs remain the
architecture baseline.

| Item | Design baseline | Implemented MVP | Why |
| --- | --- | --- | --- |
| Model variant default | `high` | `low` | With `high`, early full runs exceeded model-call/run timeouts; `low` completed end-to-end and produced correct structured reports. `high`/`max` comparison is still an eval task. |
| Per-call model timeout | 60 s | 120 s | Generates ~10k output tokens (reasoning + report) per finalize turn |
| Run wall timeout | 180 s | 240 s | Allows one validation repair at observed latency |
| Max output tokens per call | 8192 | 32768 | 8192 caused truncated finalize JSON |
| Finalize schema coercion | strict object | JSON string report accepted and parsed | Model occasionally double-encodes `report` |
| Evidence dedupe in UI citations | one chip per claim | one chip per evidence id per finding | Avoids up to dozens of repeated chips |
| Weekday reference | Friday highest (doc error) | **Thursday highest** (120,601,607,100 / 8,167 invoices) | Verified with DB and tool output; docs 04/07 corrected |
| Tet outside-day reference | 700 days | **678 days** (30 Tet + 678 outside = 708 days in 2021-01-01..2022-12-09) | Data range ends 2022-12-09; docs 04/07 corrected. Public holidays: 18 vs 690. |
| Market basket | live pair join in design | required precomputed `basket_pair_stats` / `basket_item_stats` | Live PostgreSQL pair join takes ~35 s vs 5 s timeout |
| `AGENT_ENABLED` default in code | false | false in Settings; `.env` sets true | Local dev enabled; production can gate via env |

Also note: numeric grounding validator accepts `abs(magnitude)` for negative
evidence values (e.g., text "declined 3.71%" for evidence `-3.71`) and reports
`MARKET_BASKET_STATS_MISSING` if stats tables are absent.

## 3. Verification evidence

### Automated tests

- Backend: **73 passed** (`cd backend && .venv/bin/python -m pytest -q`):
  - 48 existing auth/account/security tests;
  - new SQL policy attack/allow tests; live-Postgres curated tool baseline
    tests; report validator/grounding tests; harness fake-model repair/budget
    tests; analytics API lifecycle/auth/limits tests.
- Frontend: **37 passed** (`npm test`), lint clean (`npm run lint`), build ok
  (`npm run build`), including new `analytics.test.tsx` happy path, evidence
  drawer, history/detail navigation, running/cancel state.
- Postgres load + schema was tested on a temporary database before the final
  role/setup script; `setup_analytics_prereqs.py` verified on `app_db`.

### Live full-run evidence (Docker stack, UI E2E)

Playwright (Chrome channel) flow: signup → login → `/analytics` → dataset
banner → **Run full 6-goal analysis** → six goal headings → evidence drawer →
`/reports` history. Result: passed.

Recorded run in `app_db` (test user cleaned up afterward):

Final build Docker UI E2E (after citation dedupe, lifespan change, dashboard
text): passed again — 3 steps, 8 tool calls (including one follow-up SQL),
7 evidence rows, **82 s**, cost **$0.0102**; evidence chips 31, evidence drawer
and reports history verified. Test user/run removed from `app_db` after the run.

| Metric | Value (final build run) |
| --- | ---: |
| Status | `completed` |
| Mode | `full` (English) |
| Steps | 3 |
| Tool calls | 8 (6 curated + 1 follow-up SQL + finalize) |
| Evidence rows | 7 |
| Wall time | **82 s** |
| Cost | **$0.0102** |
| Report | All six goals `ok`; grounded; caveat present |

First Docker UI E2E run (2 steps, 7 tool calls, 6 evidence, ~99 s, $0.0112)
also passed. Separate in-process API script (earlier code before schema
coercion) completed in 5 steps / 206 s / $0.0228 with two repair attempts and
all six goals `ok`. Targeted live checks: unsupported gross-margin question
returned `insufficient_data` after one SQL policy rejection (no writes, 47 s,
$0.0049); Jan–Nov comparison returned correct +2.89% revenue / -3.71% invoices
in 21 s, $0.0029.

## 4. What is not done yet

1. **Golden evaluation suite** (`evals/agent/`): cases, `expected_v1.json`,
   runner and CI live gates are not implemented. Deterministic baseline values
   are covered by pytest tool tests; the live suite in doc 07 remains a plan.
2. **Variant comparison**: `low` is the working default; `high` and `max`
   variants should be benchmarked after prompt/report compaction (cost,
   accuracy, latency). `deepseek-v4.1-flash-fast` not tested.
3. **Targeted question live coverage**: only the full path and a fake
   running/cancel flow were exercised live; E2E traps (profit margin, guest
   segmentation, SQL injection/delete, forecast refusal, Vietnamese language)
   still need live golden runs.
4. **Streaming/SSE**: not implemented; UI polls every 1.5 s. Fine for 1–3 min
   runs.
5. **Separate worker**: in-process daemon threads + startup recovery only;
   restart loses in-flight runs (`WORKER_RESTARTED`).
6. **Native camera/english-only product descriptions**: per dataset limits.
7. **Long-run UX**: ~100 s for full analysis on the working variant; target in
   docs was p95 ≤180 s (met by the latest run, sample size 1).
8. **Rate limiting/backpressure**: per-user active/hourly limits and queue cap
   are in-process/DB-count checks; no distributed lock for multi-replica.

## 5. Suggested next steps

1. Build `evals/agent/` (cases, expected JSON, runner) and run `low` baseline
   E2E-01..E2E-14.
2. Test `high` vs `low` on the same golden suite; only switch default if
   latency/cost stay within budgets and pass rate improves.
3. Add a pytest case for the Docker E2E profile using a fake model for CI;
   live-model suite on a schedule.
4. Optional: prompt/report compaction to reduce ~10k output tokens per full run
   and cut latency further.
