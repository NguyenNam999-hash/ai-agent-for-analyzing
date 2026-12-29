# Lattice — FastAPI Authentication & Dashboard Template

A reusable, responsive starter for authenticated dashboards:

- **Backend:** FastAPI · SQLAlchemy 2 · Alembic · PostgreSQL · Argon2id (`pwdlib`) · PyJWT
- **Frontend:** React 19 · TypeScript · Vite · React Router · hand-built design system with light/dark themes
- **Auth:** short-lived access token (frontend memory only) + rotating, database-backed refresh session in an `HttpOnly` cookie
- **Roles:** `admin` and `manager`, with identical template permissions defined in one place
- **Tests:** pytest (SQLite and Postgres), Vitest + Testing Library, Playwright smoke flow
- **AI Purchasing-Behavior Analyst:** six-goal analysis agent on the `retail_vn` benchmark, exposed at `/analytics` and `/reports`

### AI analyst quick start (v2 multi-agent)

1. Load dataset prerequisites: `uv run --python 3.12 --with duckdb python scripts/dataset/build_dataset.py`, then load `retail_vn` and run `backend/.venv/bin/python scripts/dataset/setup_analytics_prereqs.py` (creates read-only `retail_agent_ro`, dataset metadata, basket stats, and wires `backend/.env`).
2. Put the model key in `backend/.llm.env` (see `backend/.llm.env.example`). For Docker Compose also set `RETAIL_AGENT_PASSWORD` in root `.env`; optional Langfuse tracing uses `LANGFUSE_ENABLED=true` plus keys/host in root `.env` (and `backend/.env` for local backend). Never commit `.env`/`.llm.env`.
3. Run `docker compose up -d --build` (backend runs `alembic upgrade head`), then open `http://localhost:5173/analytics`. Default `AGENT_ORCHESTRATOR=langgraph_multi_agent`; `legacy_loop` is the rollback path.
4. Design/status/runbook: [`docs/agent-v2/README.md`](docs/agent-v2/README.md), [`docs/agent-v2/11-implementation-status.md`](docs/agent-v2/11-implementation-status.md), [`docs/agent-v2/12-operations-runbook.md`](docs/agent-v2/12-operations-runbook.md), demo evidence [`docs/agent-v2/demo/README.md`](docs/agent-v2/demo/README.md); dataset docs: [`docs/dataset.md`](docs/dataset.md).

---

## 1. Quick start with Docker

Requirements: Docker Engine with Compose v2.

```bash
cp .env.example .env
# Edit .env and set a strong SECRET_KEY (the compose defaults are development-only).
docker compose up --build
```

| Service | URL |
| --- | --- |
| Frontend | http://localhost:5173 |
| API | http://localhost:8000 |
| OpenAPI docs (non-production) | http://localhost:8000/docs |
| PostgreSQL | `localhost:5432` (`app_user` / `change-me` / `app_db` by default) |

The backend container runs `alembic upgrade head` on startup, so a clean database is migrated automatically. The frontend nginx container proxies `/api` to the backend on the same origin, so the refresh cookie is first-party and no credentialed CORS is needed in the default topology.

Stop with `docker compose down`; add `-v` to remove the Postgres volume.

> Compose defaults (`APP_ENV=development`, `COOKIE_SECURE=false`, placeholder secret) are for local use only. See [Production notes](#8-production-notes).

---

## 2. Local development (without Docker)

Requirements: Python 3.11+ (3.12 recommended), Node 22+, PostgreSQL 16.

Start only the database:

```bash
docker compose up -d db
```

### Backend

```bash
cd backend
cp .env.example .env            # edit SECRET_KEY and DATABASE_URL if needed
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload   # http://localhost:8000
```

### Frontend

```bash
cd frontend
npm ci
npm run dev                     # http://localhost:5173
```

Vite proxies `/api` to `http://localhost:8000` (`frontend/vite.config.ts`), so leave `VITE_API_BASE_URL` empty for local development.

---

## 3. Environment variables

### Backend (`backend/.env`)

| Variable | Default / example | Notes |
| --- | --- | --- |
| `APP_ENV` | `development` | `development`, `test`, or `production`. Production enables strict validation and disables API docs. |
| `SECRET_KEY` | placeholder | At least 32 characters. Production rejects placeholder-like values. Generate with `python -c "import secrets; print(secrets.token_urlsafe(64))"`. |
| `DATABASE_URL` | `postgresql+psycopg://app_user:change-me@localhost:5432/app_db` | SQLAlchemy URL. `postgresql+psycopg://` uses psycopg 3. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | 1–120. |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `14` | 1–90. Sets the refresh cookie `Max-Age`. |
| `FRONTEND_ORIGINS` | `http://localhost:5173` | Comma-separated, explicit origins. Used for CORS and CSRF Origin checks. Wildcards are rejected. |
| `COOKIE_SECURE` | `false` | Must be `true` in production. |
| `COOKIE_SAMESITE` | `lax` | `lax`, `strict`, or `none`. `none` requires `COOKIE_SECURE=true`. |
| `COOKIE_DOMAIN` | unset | Optional cookie `Domain`. |
| `LOG_LEVEL` | `INFO` | Structured JSON logs to stdout. |
| `AGENT_ENABLED` | `false` (local `.env` sets `true`) | Enables `/api/analytics/*`; disabled returns 503 `AGENT_DISABLED`. |
| `AGENT_DATABASE_URL` | read-only `retail_agent_ro` DSN | Separate read-only analytics connection; never app role. |
| `AGENT_DATASET_VERSION` | `retail_vn_online_retail_ii@1.0.0` | Must match `retail_vn.dataset_metadata`; mismatch rejects before model calls. |
| `AGENT_ORCHESTRATOR` | `langgraph_multi_agent` | `legacy_loop` is the rollback window path. |
| `AGENT_MODEL_VARIANT` | `low` | Gateway `reasoning_effort`; no silent fallback model. |
| `AGENT_RUN_TIMEOUT_SECONDS` | `300` | Wall-clock guard; raises `RUN_TIMEOUT`. |
| `AGENT_RUN_COST_LIMIT_USD` | `0.05` | App price-table cost guard; raises `COST_BUDGET_EXCEEDED`. |
| `AGENT_CHECKPOINTER` / `_SCHEMA` | `postgres` / `agent_runtime` | LangGraph Postgres/InMemory saver schema. |
| `AGENT_CHECKPOINT_RETENTION_DAYS` / `AGENT_EVENT_RETENTION_DAYS` | `14` / `90` | Retention defaults for `scripts/agent_ops.py retention`. |
| `LANGFUSE_ENABLED` + `LANGFUSE_PUBLIC_KEY`/`LANGFUSE_SECRET_KEY`/`LANGFUSE_HOST` (or `LANGFUSE_BASE_URL`) | `false` | Fail-open tracing; `AGENT_TRACE_CONTENT_MODE=redacted` by default. |

Full v2 environment reference and operator procedures: [`docs/agent-v2/12-operations-runbook.md`](docs/agent-v2/12-operations-runbook.md). Invalid combinations fail at startup with a validation error: short secret, non-HTTPS production origins, insecure production cookies, `SameSite=None` without `Secure`, empty origins, or expiry values outside range.

### Frontend (`frontend/.env.local` for Vite, or build arg for Docker)

| Variable | Default | Notes |
| --- | --- | --- |
| `VITE_API_BASE_URL` | empty | Empty means same-origin `/api` (Vite proxy in dev, nginx proxy in Compose). Set to an explicit API origin for split deployments. Never put secrets in `VITE_*` variables. |

Only non-sensitive preferences are persisted in the browser: `lattice-theme` (light/dark) and `lattice-sidebar-collapsed`. **No auth token is stored in `localStorage`, `sessionStorage`, IndexedDB, or a JS-readable cookie.**

---

## 4. Database migrations

Run from `backend/` with the virtualenv active and `DATABASE_URL` configured:

```bash
alembic upgrade head
alembic current
alembic downgrade -1
alembic revision --autogenerate -m "describe change"
```

- Migrations: `0001_initial`, `0002_analytics_agent` (`analytics_runs`, `analytics_evidence`), `0003_agent_v2` (v2 version/stage/quality/trace fields, evidence provenance, `analytics_run_events`).
- Auth tables: `users` and `refresh_token_sessions` with unique indexes on `email`, `username`, and `token_hash`; composite index on `(user_id, expires_at)`; `expires_at` index; check constraint on role; cascade delete on user sessions.
- LangGraph checkpoint tables live in separate `agent_runtime` schema (created by `graph/checkpointer.py`), not Alembic.
- Alembic reads the URL from `app.core.config.get_settings()`; `alembic.ini`'s URL is only a fallback placeholder.
- In Docker Compose, `backend/scripts/start.sh` runs `alembic upgrade head` before starting Uvicorn.

---

## 5. API

Base prefix: `/api`. JSON unless noted. Errors always use:

```json
{
  "detail": {
    "code": "VALIDATION_ERROR",
    "message": "The supplied data is invalid.",
    "fields": { "email": "value is not a valid email address" }
  }
}
```

`fields` is present only for field-level errors. Successful responses never include password hashes, refresh-token hashes, or the refresh token itself.

| Method | Endpoint | Auth | Success | Purpose |
| --- | --- | --- | --- | --- |
| `POST` | `/api/auth/signup` | Public, Origin | `201` | Register a user. Always creates role `manager`. |
| `POST` | `/api/auth/login` | Public, Origin | `200` | Authenticate; JSON access token + `Set-Cookie` refresh token. |
| `POST` | `/api/auth/refresh` | Refresh cookie, Origin | `200` | Rotate refresh session; new access token + rotated cookie. |
| `POST` | `/api/auth/logout` | Refresh cookie, Origin | `200` | Revoke the current refresh session and clear the cookie. |
| `POST` | `/api/auth/change-password` | Bearer | `204` | Verify current password, save new hash, revoke all sessions, clear cookie. |
| `GET` | `/api/account/me` | Bearer | `200` | Fresh account data: `id`, `email`, `username`, `role`, `created_at`. |
| `GET` | `/api/health` | Public | `200` | Container health check. |

### Request/response contracts

Signup request (unknown fields such as `role` are rejected with `422`):

```json
{
  "email": "user@example.com",
  "username": "example_user",
  "password": "StrongPassword123!",
  "confirm_password": "StrongPassword123!"
}
```

Login response (also the refresh response shape):

```json
{
  "access_token": "<access-token>",
  "token_type": "bearer",
  "expires_in": 900,
  "user": {
    "id": "uuid",
    "email": "user@example.com",
    "username": "example_user",
    "role": "manager"
  }
}
```

Change-password request:

```json
{
  "current_password": "CurrentPassword123!",
  "new_password": "NewStrongPassword123!",
  "confirm_new_password": "NewStrongPassword123!"
}
```

### Validation rules

- **Email:** valid email, trimmed and lowercased before uniqueness checks and storage.
- **Username:** 3–32 characters, lowercase letters/digits/underscores, starts with a letter (`^[a-z][a-z0-9_]{2,31}$`). Input is trimmed/lowercased server-side.
- **Password:** 12–128 characters, at least one uppercase, one lowercase, one digit, and one symbol. Confirmation must match.
- **Status codes:** `400` confirmation mismatch / wrong current password / password reuse; `401` missing, invalid, or expired auth; `403` disallowed Origin or permission; `409` duplicate email/username; `422` schema/policy validation.
- Login failures always return the same generic `401` message and code, and verify against a dummy Argon2 hash when the account is unknown to reduce timing differences.

### Administrative provisioning

Public signup can never assign `admin`. Create privileged accounts with direct database access:

```bash
cd backend
source .venv/bin/activate
python -m app.cli create-user --email admin@example.com --username admin_user --role admin
# prompts for password + confirmation; validates the same password policy
```

With Docker: `docker compose exec backend python -m app.cli create-user --email admin@example.com --username admin_user --role admin`.

---

## 6. Security design

### Token lifecycle

1. **Access token** — JWT (HS256) with `sub`, `type=access`, `role`, `ver` (token version), `jti`, `iat`, `exp`. Lifetime 15 minutes by default. Returned in JSON, held only in the frontend `authStore` module memory, and sent as `Authorization: Bearer`. It is gone on a full page refresh.
2. **Refresh token** — 64 random bytes (`secrets.token_urlsafe`), opaque, delivered only as a cookie. Only its SHA-256 hash is stored in `refresh_token_sessions.token_hash`. Cookie flags: `HttpOnly`, `Path=/api/auth`, `SameSite` from config, `Secure` from config (required in production), `Max-Age` matching expiry.
3. **Startup** — the frontend starts with no token, calls `POST /api/auth/refresh` once with `credentials: 'include'`; the browser sends the refresh cookie. On success it stores the new access token in memory; on failure it clears state and shows public routes.
4. **Protected requests** — `apiRequest` attaches the Bearer token. On `401` it calls `refreshSession()` once, which is single-flight (concurrent 401s share one refresh request), then retries each original request once. It never loops: if refresh fails, state is cleared and the request rejects.
5. **Rotation** — refresh selects the session `FOR UPDATE`, revokes it, creates a replacement, links `replaced_by_session_id`, and commits atomically. Reuse of an already-rotated token returns `401` and revokes **all** active refresh sessions for that user as a theft response.
6. **Logout** — revokes the presented refresh session, clears the cookie with matching attributes, and clears frontend memory. Other devices stay signed in.
7. **Change password** — verifies the current password, hashes the new one, increments `users.token_version` (immediately invalidating all existing access tokens), revokes every active refresh session, clears the cookie, returns `204`. The frontend clears auth state and redirects to login with a `password-changed` notice.

### CSRF / cookies / CORS

- Cookie-authenticated and public auth `POST` endpoints (`/signup`, `/login`, `/refresh`, `/logout`) run a strict `Origin` check against `FRONTEND_ORIGINS`. In production a missing `Origin` is rejected; in development/test non-browser clients without `Origin` are allowed.
- `SameSite=Lax` is the default for same-site deployments. Cross-site deployments need `COOKIE_SAMESITE=none`, `COOKIE_SECURE=true`, HTTPS, and explicit `FRONTEND_ORIGINS`.
- CORS uses an explicit origin list with `allow_credentials=True`; wildcard origins are rejected by configuration validation.
- `HttpOnly` alone is not treated as CSRF protection.

### Roles and permissions

`backend/app/core/permissions.py` is the single source of truth: `Role`, `PERMISSIONS`, `permissions_for()`, and `role_has_permission()`. Routes depend on `require_permission("...")` from `backend/app/api/dependencies.py`. Both roles map to `dashboard:view`, `account:read`, `account:change_password`, `analytics:read`, and `analytics:run`. Add a permission and optionally narrow one role's set there; no route-handler changes are needed. Run detail exposes Langfuse `trace_id` to admins only; event payloads are sanitized.

### Logging

Structured JSON logs include request id, method, path, status, duration, and user id for auth events. Headers, bodies, cookies, passwords, hashes, and tokens are never logged. The formatter also recursively redacts sensitive keys and `Bearer ...` patterns.

---

## 7. Frontend

### Pages

- `/signup` — email, username, password, confirm password; field-level validation, live password checklist, API error mapping, success redirect to `/login` with a notice and prefilled email. **Signup does not auto-login.**
- `/login` — validation, generic auth errors, loading state, safe `next` redirect handling, notices for account-created / signed-out / password-changed.
- `/dashboard` — protected. Welcome message, neutral “Workspace snapshot” facts derived from the template and session, and getting-started steps. No fabricated business metrics.
- `/analytics` — live v2 analyst workspace: dataset/architecture banner, full six-goal/single-goal/question runs, stage timeline/current agent while active, quality/validated badges, sanitized run events, evidence drawer with agent/node provenance, Markdown export, cancel/error states.
- `/reports` — live report history with status/date/duration/tokens/cost filters; `/reports/:runId` — saved report view with quality badge, evidence provenance, Markdown/PDF export.
- `/settings` — protected placeholder route only.
- `/account` — protected, reached through the avatar dropdown (never listed in the sidebar). Loads profile data from `GET /api/account/me`, shows username/email/role/member-since, and provides the change-password form. After success, clears inputs/state and redirects to login with notice.
- `*` — redirects to `/` (which routes by auth state).

### Shell

- **Header:** mobile menu button, breadcrumb, round avatar with initials (e.g. `hai_nam` → `HN`), username, email, theme toggle on the right. On small screens username/email collapse and appear inside the dropdown. Avatar opens an accessible menu (`aria-haspopup`, `aria-expanded`, `role=menu/menuitem`, focus moves to first item, ArrowUp/Down/Home/End, Escape closes and restores focus, outside click closes, Tab closes). Items: **Account settings**, **Logout**.
- **Sidebar:** Dashboard + Analytics, Reports (live), and Settings (placeholder) links, active route styling and `aria-current`, desktop collapse/expand persisted as a non-sensitive preference, mobile drawer with overlay, close button, Escape close, and close-on-navigate.
- **Theme:** `data-theme` on `<html>`, pre-paint inline script to avoid flash, tokens for both themes, toggle on auth pages and in the header, preference stored under `lattice-theme`. `prefers-color-scheme` is used until an explicit preference exists.
- **Accessibility:** semantic landmarks, skip link, visible focus rings, labelled inputs with `aria-invalid`/`aria-describedby`, live alerts, reduced-motion support, keyboard-operable menu/drawer, password reveal buttons in tab order.

### Auth state and API client

- `src/auth/authStore.ts`: external store consumed via `useSyncExternalStore`. Holds `status`, `user`, `accessToken` (memory only), and a transient sign-out `notice`. Handles single-flight refresh, login, logout, and `startInitialization` (guarded to run once per provider mount; StrictMode-safe).
- `src/auth/ProtectedRoute.tsx`: waits for initialization; redirects unauthenticated users to `/login?next=...`; preserves sign-out notices; `PublicOnlyRoute` keeps authenticated users away from auth pages and honors safe `next`.
- `src/api/http.ts`: `ApiError`, low-level credentialed fetch, consistent error parsing.
- `src/api/client.ts`: `apiRequest` attaches Bearer, performs one shared refresh + retry on 401, and exposes `accountApi.getMe/changePassword` and `authApi.signup`.

---

## 8. Production notes

- Set `APP_ENV=production`, a strong random `SECRET_KEY`, `COOKIE_SECURE=true`, and HTTPS origins in `FRONTEND_ORIGINS`. The app refuses to start with insecure production settings.
- Terminate TLS at a reverse proxy/load balancer in front of the frontend and backend. Compose is a development topology (HTTP on port 5173).
- Same-origin deployment (nginx proxying `/api`) is recommended. For split origins, set `VITE_API_BASE_URL` at build time, include both origins appropriately, and use `COOKIE_SAMESITE=none` + `COOKIE_SECURE=true`; CORS must keep explicit trusted origins.
- API docs are disabled when `APP_ENV=production`.
- Never commit `.env`; inject secrets via your platform's secret manager. Rotate `SECRET_KEY` deliberately (it invalidates all access tokens; refresh sessions remain until revoked/expired).
- Put rate limiting / brute-force protection (e.g. at the gateway or with a shared store) in front of `/api/auth/login`, `/signup`, and `/refresh` for internet-facing deployments. This template does not include an application-level rate limiter.
- Run `alembic upgrade head` as a release step (already in the backend container entrypoint).
- Configure `AGENT_*` limits/versions and optional Langfuse keys (`LANGFUSE_*`, redacted content mode) explicitly in production; tracing export is fail-open and never changes run status. Use a dedicated Langfuse project and restrict access.
- Keep `RETAIL_AGENT_PASSWORD` in root `.env` in sync with `backend/.env` `AGENT_DATABASE_URL`; never use the app role for analytics SQL.
- Back up PostgreSQL before dataset reloads/migrations/retention and follow the backup/restore, rollback, stale-run recovery, and incident procedures in [`docs/agent-v2/12-operations-runbook.md`](docs/agent-v2/12-operations-runbook.md).
- Run `backend/.venv/bin/python backend/scripts/agent_ops.py retention` (dry-run) and schedule `--apply` after its window; the in-process worker assumes a single backend process (startup marks orphaned runs `WORKER_RESTARTED`).

---

## 9. Project structure

```text
.
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── dependencies.py        # bearer auth, permission dependency, Origin check
│   │   │   └── routes/{auth,account}.py
│   │   ├── core/{config,errors,logging,permissions,security}.py
│   │   ├── db/
│   │   │   ├── base.py, session.py
│   │   │   └── models/{user,refresh_token_session}.py
│   │   ├── schemas/{auth,account,common}.py
│   │   ├── services/{auth_service,account_service}.py
│   │   ├── cli.py                     # server-side admin provisioning
│   │   └── main.py
│   ├── migrations/
│   │   ├── env.py, script.py.mako
│   │   └── versions/0001_initial.py
│   ├── scripts/start.sh
│   ├── tests/
│   │   ├── conftest.py, helpers.py
│   │   ├── test_auth.py               # signup, login, refresh, rotation/reuse, logout, password change
│   │   ├── test_account.py            # /me, roles, error shapes
│   │   └── test_security.py           # hashing, JWT, Origin/CORS, settings validation, headers
│   ├── .env.example, alembic.ini, Dockerfile, requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/{http,client,types}.ts
│   │   ├── auth/{authStore.ts,AuthProvider.tsx,ProtectedRoute.tsx}
│   │   ├── components/layout/{AppHeader,AppSidebar,AppLayout,AuthLayout}.tsx
│   │   ├── components/ui/{Alert,Avatar,Button,Card,FullScreenLoader,InputField,Logo,PageHeader,PasswordChecklist,Spinner}.tsx
│   │   ├── pages/{Login,Signup,Dashboard,Account,Placeholder}Page.tsx
│   │   ├── routes/navigation.ts
│   │   ├── styles/{tokens,base,components,layout,pages,index}.css
│   │   ├── theme/ThemeProvider.tsx
│   │   ├── utils/{navigation,user,validation}.ts
│   │   └── test/                      # Vitest setup, FakeBackend, renderApp, suites
│   ├── e2e/smoke.spec.ts
│   ├── Dockerfile, nginx.conf, playwright.config.ts
│   ├── vite.config.ts, tsconfig*.json, eslint.config.js, package.json
├── docker-compose.yml
├── .env.example
├── .gitignore
└── README.md
```

---

## 10. Testing

### Backend

```bash
cd backend
source .venv/bin/activate
python -m pytest -q
```

- Default run uses an isolated temporary **SQLite** database so it works without external services. No dev database is touched.
- To run the same suite against **PostgreSQL** (dedicated test database; tables are dropped/recreated per test):

```bash
TEST_DATABASE_URL=postgresql+psycopg://app_user:change-me@localhost:5432/app_test \
  python -m pytest -q
```

Coverage includes all 20 required backend cases: valid signup, invalid email, password mismatch, duplicate email/username, hashed password storage (Argon2), login success/failure, refresh success, rotation, reuse detection, expiry, logout revocation + cookie clearing, unauthenticated `/me`, `/me` shape without secrets, wrong current password, confirmation mismatch, hash update + session revocation + immediate access-token invalidation, and identical admin/manager access. Plus role-escalation rejection, JWT type/tamper/expiry checks, Origin/CORS checks, production settings validation, and error-shape checks.

### Frontend

```bash
cd frontend
npm test          # Vitest + Testing Library (55 tests)
npm run lint      # ESLint (flat config, TypeScript, React Hooks, refresh)
npm run build     # tsc -b + Vite production build
```

The Vitest suite runs against a stateful in-memory fake backend at the `fetch` boundary (real API client, real auth store, real router). It covers signup/login validation and submission, memory-only token storage, startup session restoration, protected redirects with safe `next`, header identity/dropdown (incl. keyboard and outside click), Account navigation/logout, sidebar active state/collapse/mobile drawer, theme toggle on public and protected pages, account data loading from `/api/account/me`, password-change success/error paths, and single-flight refresh/retry without loops.

### End-to-end smoke test (Playwright)

With the Docker stack running (`docker compose up -d --build`) or a local dev backend + frontend:

```bash
cd frontend
npx playwright install chromium        # once
npm run test:e2e                       # uses bundled Chromium
# or use an installed Google Chrome without downloading browsers:
PLAYWRIGHT_CHANNEL=chrome npm run test:e2e
```

`e2e/smoke.spec.ts` drives a real browser through the required flow: signup → login → dashboard welcome → header avatar/username/email → avatar dropdown → Account settings → API profile data → change password → signed out → blocked protected route → old password rejected → login with new password → logout → protected route inaccessible. It also asserts the refresh cookie is `HttpOnly`, `Path=/api/auth`, `SameSite=Lax`, invisible to `document.cookie`/storage, and that a page reload restores the session. Each run uses a unique email/username, so it can be repeated against the same database. Override the target with `E2E_BASE_URL`.

### Verified results for this implementation

| Check | Result |
| --- | --- |
| Backend pytest (SQLite default) | 193 passed |
| Alembic `upgrade head` → `downgrade 0002` → `upgrade head` on Postgres 16 | passed (Phase 4; 0003 applied in Phase 6 drill) |
| Frontend `npm test` | 55 passed |
| Frontend `npm run lint` | passed, no warnings |
| Frontend `npm run build` | passed (TypeScript + Vite) |
| Deterministic eval L1–L6 (`evals/agent/run_eval.py --deterministic`) | passed |
| Live v2/v1 golden matrix `20261229T022605Z` | both 13/14 all-reps, gate met |
| Phase 6 live API/UI demo + Langfuse trace + backup/restore drill | passed (see `docs/agent-v2/demo/`) |

Known benign warning: Starlette's `TestClient` emits an `anyio` `BlockingPortal` deprecation warning on the pinned FastAPI/Starlette versions; it does not affect test results.

---

## 11. Assumptions and decisions

- **Signup behavior:** creates the account and redirects to login with a success notice; it does not auto-login.
- **Unknown request fields:** rejected (`extra="forbid"`), so a public signup body containing `role` fails with `422` rather than being silently ignored.
- **Admin provisioning:** CLI-only via direct DB access; there is no admin signup path or admin user-management UI.
- **Refresh reuse response:** revokes every active session for that user (conservative family revocation without extra schema columns).
- **IP metadata:** `ip_address` exists in the schema but is left `NULL` by default for privacy; `user_agent` is stored truncated to 512 characters.
- **Logout UX:** avatar dropdown Logout acts immediately (no confirmation dialog) and shows a “Signed out” notice on the login page.
- **Password change UX:** all sessions are revoked (no renewal flow); login shows the `password-changed` notice. `next` may still point back to `/account`, so the user can return there after re-authenticating.
- **Placeholders:** Only Settings remains a placeholder; Analytics and Reports are live v2 surfaces.

## 12. Known limitations / not included

- No email verification, password-reset flow, MFA, or account editing endpoints (not in scope).
- No application-level login rate limiting / lockout; add at the gateway or with a shared store before internet exposure.
- Expired/revoked refresh-session rows are retained for audit until deleted by a maintenance job (not included); they can never be reused after revocation or expiry.
- The mobile drawer handles Escape, overlay click, close button, and closes on navigation, but does not implement a full focus trap. The desktop collapsed rail uses `aria-label`/`title` tooltips for icon-only links.
- Theme persistence uses `localStorage` (allowed, non-sensitive). Clearing site data resets to the OS preference.
- Compose publishes Postgres on `5432` with development credentials for convenience; change or remove that port mapping and credentials for any shared environment.
