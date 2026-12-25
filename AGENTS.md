# AGENTS.md

## What this repo is
- Full-stack "Lattice" app: FastAPI + SQLAlchemy 2 + Alembic + PostgreSQL backend, React 19 + TypeScript + Vite frontend. Auth template extended with an AI purchasing-behavior analyst over the synthetic `retail_vn` benchmark (derived from UK Online Retail II, not real Vietnamese consumer data).
- Authoritative docs: `docs/agent/README.md` (design map), `docs/agent/09-implementation-status.md` (actual MVP state, runtime deltas, remaining work), `docs/dataset.md` (data facts/caveats).
- `README.md` template sections 7-11 are stale: they still call `/analytics` and `/reports` placeholders and list old test counts. Trust code/config and doc 09.
- Docs 01-08 are the design baseline. Proposed paths there (for example `analytics_agent/tools/` package) do not match actual code, which is flat in `backend/app/analytics_agent/`.

## Commands
- Backend tests: `cd backend && .venv/bin/python -m pytest -q` (single test: `.venv/bin/python -m pytest tests/test_auth.py::test_name -q`). Default run uses an isolated temp SQLite DB with a fresh schema per test.
- Backend tests against Postgres: `TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/app_test .venv/bin/python -m pytest -q`. The fixture drops/recreates all app tables per test, so only point `TEST_DATABASE_URL` at a dedicated test DB.
- Agent baseline tests (`tests/agent/test_analytics_tools.py`) read `backend/.env` and need live Postgres via `AGENT_DATABASE_URL`; they skip when unavailable. `tests/agent/test_sql_policy.py` live executor check returns early without a DB instead of failing.
- Frontend: `cd frontend && npm test`, `npm run lint`, `npm run build` (`tsc -b && vite build`); single file: `npx vitest run src/test/analytics.test.tsx`.
- E2E: `cd frontend && npm run test:e2e`; needs a running stack at `http://localhost:5173` (override with `E2E_BASE_URL`). Use `PLAYWRIGHT_CHANNEL=chrome` to avoid bundled Chromium install. Repo E2E covers auth/shell flow, not the analytics agent.
- Local dev without Docker: `docker compose up -d db`; backend from `backend/` (`alembic upgrade head`, then `uvicorn app.main:app --reload`); frontend `npm run dev`. Run backend commands from `backend/` because settings load `.env` and `.llm.env` relative to cwd.
- Docker: `docker compose up -d --build`; backend entrypoint runs `alembic upgrade head`. Frontend 5173, API 8000, Postgres 5432.
- No CI workflow, pre-commit hook, or repo-local OpenCode config exists; run the commands above for verification. Current baseline: 73 backend tests, 37 frontend tests, lint and build clean.

## Environment and secrets
- Compose root `.env` must define `RETAIL_AGENT_PASSWORD` (not in the root `.env.example`). Set it to the `retail_agent_ro` password embedded in `backend/.env`'s `AGENT_DATABASE_URL`; Compose builds its own DSN with host `db`.
- Model credentials live in `backend/.llm.env` (`LLM_API_KEY`, optional `LLM_MODEL`, `LLM_BASE_URL`). `Settings` loads `.env` then `.llm.env`.
- `LLM_REASONING_EFFORT` exists in `Settings` but is unused; the gateway sends `AGENT_MODEL_VARIANT` as `reasoning_effort`.
- Keep `VITE_API_BASE_URL` empty locally. Vite dev proxy and nginx proxy `/api` to the backend so the refresh cookie stays first-party. Never put secrets in `VITE_*`.
- `AGENT_ENABLED` defaults to `false` in code; local `backend/.env` sets it true. Disabled analytics endpoints return 503 `AGENT_DISABLED`.
- Never commit `.env` or `.llm.env`; both are gitignored.

## Dataset setup
- Fresh dataset build: `uv run --python 3.12 --with duckdb python scripts/dataset/build_dataset.py` (needs DuckDB `excel` extension/network). Writes and validates `data/processed/`.
- Load into Postgres: `backend/.venv/bin/python scripts/dataset/load_postgres.py --dsn postgresql://...` recreates tables in `retail_vn` only (leaves `public` untouched).
- Then run `backend/.venv/bin/python scripts/dataset/setup_analytics_prereqs.py`. It is idempotent: creates/updates `retail_agent_ro` with read-only session defaults/timeouts, builds `dataset_metadata`, `basket_item_stats`, `basket_pair_stats`, grants SELECT on existing `retail_vn` tables, and updates `AGENT_ENABLED`, `AGENT_DATABASE_URL`, `AGENT_DATASET_VERSION` in `backend/.env`.
- Setup prereqs does NOT update root `.env`; sync `RETAIL_AGENT_PASSWORD` after rerunning it.
- After adding a new `retail_vn` relation, rerun setup prereqs (or grant SELECT explicitly) so `retail_agent_ro` can read it. Add it to `ALLOWED_RELATIONS` in `sql_executor.py` if `run_sql` should access it.

## Architecture and invariants
- Two DB connections, never interchangeable: `DATABASE_URL` (app role) handles auth and public `analytics_runs`/`analytics_evidence`; `AGENT_DATABASE_URL` (`retail_agent_ro`, read-only, `retail_vn` only) handles curated tools and `run_sql`. Never run agent SQL on the app session.
- Analytics flow: `/api/analytics/*` routes -> `analytics_service` (in-process daemon worker, 1.5 s polling, no SSE/queue; restart marks in-flight runs failed `WORKER_RESTARTED`) -> `AnalyticsHarness` (model loop, tool cache, repair loop, budgets) -> curated tools / guarded `run_sql` / `finalize_report` validator -> deterministic renderer -> persisted report and Markdown.
- Core rule: model proposes, tools compute, validator checks, renderer displays. Do not let model-supplied numbers bypass evidence citations and numeric grounding validation.
- Model default: `opencode-go/deepseek-v4.1-flash`, variant `low`. `low` is the working default; `high`/`max` exceeded timeouts in early live runs and remain unbenchmarked. There is no silent fallback model.
- `run_sql` policy (`sql_executor.py`): one SELECT/CTE, allowlisted `retail_vn` relations only, dangerous schemas/functions rejected, 20k-char/200-row/64KB caps, 5 s statement timeout. Add allowed tables in `ALLOWED_RELATIONS` and policy tests.
- Basket tools require precomputed `basket_item_stats`/`basket_pair_stats`; never replace with a live pair join (~35 s vs 5 s timeout).
- Public `analytics_*` tables come from Alembic (`0002_analytics_agent`); `retail_vn` schema, data, and stats are built by dataset scripts, not Alembic.
- Data semantics: `retail_vn.v_sales_lines` is clean physical-product sales and excludes non-products, cancellations, returns, zero/negative prices; `fact_invoice_lines` keeps all lines for operational flags. Range is 2020-12-01..2022-12-09, as-of 2022-12-10; complete months are 2020-12..2022-11. Peak weekday is Thursday; actual seasonality peaks Nov-Dec; Tet windows are lower per day. Benchmark is synthetic, not real Vietnam data; no cost, margin, promotion, demographic, or future data.
- Curated-tool baseline values are exact assertions in `backend/tests/agent/test_analytics_tools.py` and docs 04/09. Changing formulas/SQL may require updating tests and docs; verify against DB, do not guess.
- Auth: access token lives in frontend memory only; refresh token is an `HttpOnly` cookie scoped to `/api/auth`. Never persist tokens in browser storage or expose them in responses/logs. Both roles share permissions defined in `backend/app/core/permissions.py`.
- Frontend `/analytics`, `/reports`, and `/reports/:runId` are live; `/settings` is the only placeholder. `frontend/src/routes/navigation.ts` still has legacy `PLACEHOLDER_MODULES` entries for analytics/reports; do not reuse them for those live routes.

## Testing quirks
- Backend `tests/conftest.py` sets env vars before importing the app and drops/recreates SQLAlchemy tables per test. Analytics API tests monkeypatch `analytics_service` (no live model calls); harness tests use a fake `ModelClient`.
- Frontend Vitest uses a stateful `FakeBackend` at the fetch boundary with the real router, auth store, and API client. Add API behavior/fixtures there; `src/test/setup.ts` clears storage after each test.
- Live model runs cost money and time and require `LLM_API_KEY`, `AGENT_DATABASE_URL`, and dataset prerequisites. Prefer fake clients/monkeypatched services for unit tests.
