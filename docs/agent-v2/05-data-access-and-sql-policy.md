# 05 — Data Access and SQL Policy (v2)

This document keeps the v1 database roles, SQL policy, tool execution limits,
and error taxonomy unchanged. v2 adds one enforced application boundary: only
the **Data Analyst Agent** may call curated tools or `run_sql`. Insight
Generator, Report Generator, Quality Checker, and all LangGraph routing nodes
have no database or SQL tool access. The tool guardrail layer is specified in
[06-guardrails.md](06-guardrails.md).

## 1. Goals

1. The agent can read only the benchmark dataset required for analysis.
2. No agent action can change the database, schema, roles, or server state.
3. A model-generated SQL mistake cannot read other schemas, open files, call
   dangerous functions, or hold a connection indefinitely.
4. Curated six-goal tools remain available even if the model's SQL is poor.
5. Every query is traceable to a run/evidence record.

## 2. Database roles and connections

Three identities exist; they are never mixed:

| Identity | Used by | Privileges |
| --- | --- | --- |
| `app_user` (existing owner) | FastAPI app DB session, Alembic, ETL/loader | Full on app database; not used by agent tools |
| `retail_agent_ro` (new) | Curated tools + `run_sql` executor | `SELECT` only on `retail_vn` relations; session read-only |
| Model provider | Model gateway over HTTPS | No database access |

Environment variables:

- App: existing `DATABASE_URL` (auth + analytics run/evidence tables).
- Agent analytics: `AGENT_DATABASE_URL` with `retail_agent_ro` credentials.
- Never use `AGENT_DATABASE_URL` as fallback for `DATABASE_URL`, or vice
  versa.

### 2.1 Create the read-only role (run as database owner)

```sql
-- Run as a role allowed to create roles/grants, e.g. app_user/owner.
-- Replace the password through a secret mechanism; do not commit it.
CREATE ROLE retail_agent_ro LOGIN PASSWORD '<strong-random-password>';

GRANT CONNECT ON DATABASE app_db TO retail_agent_ro;
GRANT USAGE ON SCHEMA retail_vn TO retail_agent_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA retail_vn TO retail_agent_ro;

-- Session-level defaults for every connection using this role.
ALTER ROLE retail_agent_ro SET default_transaction_read_only = on;
ALTER ROLE retail_agent_ro SET statement_timeout = '5s';
ALTER ROLE retail_agent_ro SET lock_timeout = '1s';
ALTER ROLE retail_agent_ro SET idle_in_transaction_session_timeout = '10s';
```

Notes:

- By default, new objects created later in `retail_vn` are not granted to
  `retail_agent_ro`; the migration/refresh script must add
  `GRANT SELECT ON <new relation> TO retail_agent_ro`. This includes
  `basket_pair_stats` and `basket_item_stats` (section 8).
- Do not grant `USAGE` on other schemas to this role. Check existing `public`
  privileges; the role must not have access to `users`,
  `refresh_token_sessions`, or future app tables. If `PUBLIC` has broad
  privileges in the deployment, revoke them from this role and verify.
- No membership in `app_user` or any other role; no `CREATEDB`, `CREATEROLE`,
  `SUPERUSER`, `pg_read_server_files`, or `pg_write_server_files`.
- `default_transaction_read_only` is a session default; the executor also opens
  an explicit read-only transaction as defense in depth.
- For production, rotate the password and keep it only in secret injection;
  do not place it in source or logs.

### 2.2 Verification as the read-only role

```sql
-- Must succeed
SELECT count(*) FROM retail_vn.v_sales_lines;
SELECT count(*) FROM retail_vn.dim_products;

-- Must fail (lack of privilege; direct psql sessions are read-only by default,
-- and the agent executor also opens an explicit READ ONLY transaction)
SELECT count(*) FROM public.users;
INSERT INTO retail_vn.dim_products (stock_code, description, product_category,
  product_category_vi, is_non_product, is_seasonal)
VALUES ('X', 'x', 'other_giftware', 'x', false, false);
CREATE TABLE retail_vn.should_fail (id int);
```

Run the first two as a smoke test during environment setup. Record results in
the delivery checklist.

## 3. SQL execution path

For any SQL executed by an agent (curated tools use bound parameters; `run_sql`
uses model text):

```text
SQL text
  │
  ▼
1. Size + encoding check
2. Parse with POSTGRES dialect (sqlglot or pglast) → exactly one statement
3. AST validation (statement type, tables, functions, clauses)
4. Reject or wrap with row cap
5. Acquire connection from read-only pool
6. BEGIN READ ONLY; SET LOCAL statement_timeout / lock_timeout / work_mem
7. Execute; fetch up to cap+1 rows; close/rollback
8. Serialize compact result + metadata; hash canonical SQL
9. Store evidence row; return envelope to model
```

### 3.1 Parser and statement rules

Dependency: `sqlglot` (Postgres dialect) or `pglast` (PostgreSQL parser). Use
one version pinned in backend requirements; parser version goes into
`AGENT_TOOLS_VERSION`/audit metadata. Recommended: `sqlglot` for AST
inspection and rewrite; `pglast` is more exact PostgreSQL grammar. Either is
acceptable if tests cover the attack matrix below.

Reject with `SQL_POLICY_VIOLATION` if any apply:

- empty SQL, trailing multiple statements (`; SELECT ...`), comments only, or
  > 20,000 characters;
- more than one parsed statement (semicolon is allowed only as trailing
  optional terminator);
- root statement is not `SELECT` (including `UNION`/`INTERSECT`/`EXCEPT` whose
  branches are SELECTs); reject `WITH ... INSERT/UPDATE/DELETE`, `INSERT`,
  `UPDATE`, `DELETE`, `MERGE`, `TRUNCATE`, `CREATE`, `ALTER`, `DROP`, `COPY`,
  `GRANT`, `REVOKE`, `SET`, `RESET`, `SHOW`, `VACUUM`, `ANALYZE`, `EXPLAIN`,
  `CALL`, `DO`, `PREPARE`, `EXECUTE`, `LISTEN`, `NOTIFY`, `LOAD`, `CHECKPOINT`;
- `SELECT ... INTO`, locking clauses (`FOR UPDATE`, `FOR SHARE`, `FOR NO KEY
  UPDATE`, `FOR KEY SHARE`), `RETURNING`, or data-modifying CTEs;
- relation references outside the allowlist (case-insensitive, schema
  resolved). Unqualified names are allowed only when the connection
  `search_path` is exactly `retail_vn, pg_temp`; qualify or resolve before
  execution. Reject references to `information_schema`, `pg_catalog` (except
  built-in functions without explicit schema), `public`, `pg_toast`, or any
  other schema;
- table-valued functions or `FROM` functions not in the allowlist: reject
  `generate_series`, `unnest`, `regexp_matches` in FROM, `pg_*` functions,
  `json_*` table functions, `dblink`, `query_to_xml`, `lo_*`, and any unknown
  table function. Ordinary scalar/aggregate/window calls are allowed only if
  not on the function deny-list;
- function deny-list (case-insensitive, schema-qualified names included):
  `pg_read_file`, `pg_read_binary_file`, `pg_ls_dir`, `pg_stat_file`,
  `pg_ls_logdir`, `pg_ls_waldir`, `pg_ls_tmpdir`, `pg_ls_archive_statusdir`,
  `pg_read_server_files`-related helpers, `pg_sleep`, `pg_sleep_for`,
  `pg_sleep_until`, `dblink`, `dblink_exec`, `lo_import`, `lo_export`,
  `lo_create`, `lo_unlink`, `lo_get`, `lo_put`, `lo_open`, `loread`, `lowrite`,
  `set_config`, `current_setting` (optional; reject to prevent probing),
  `pg_terminate_backend`, `pg_cancel_backend`, `pg_reload_conf`,
  `pg_rotate_logfile`, `pg_switch_wal`, `pg_create_restore_point`,
  `pg_start_backup`, `pg_stop_backup`, `pg_export_snapshot`,
  `pg_advisory_lock`, `pg_advisory_xact_lock`, `txid_current`,
  `pg_import_system_collations`, `plpgsql_call_handler`, and any extension
  function not explicitly allowlisted;
- `COPY`, file paths, `PROGRAM`, `\copy`, or meta-commands (psql syntax never
  reaches the DB; reject backslash-leading text);
- `SELECT` with no relation from the allowlist (e.g., `SELECT current_user`,
  `SELECT version()`) — reject; analytics queries must touch `retail_vn`;
- overly broad identifiers/unicode escapes that parser cannot normalize —
  reject if parser fails or if raw text contains NUL bytes.

Production hardening option: instead of only a deny-list, start from a
function allowlist (aggregates, `date_trunc`, `extract`, `percentile_cont`,
`ceil`, `floor`, `round`, `coalesce`, `nullif`, `lower/upper`, `ln`, window
functions, etc.). Recommended for later hardening; the test suite should pin
the allowed set either way.

### 3.2 Row cap wrapper

After validation, execute the query wrapped so the server returns at most
`cap + 1` rows (cap = `AGENT_SQL_MAX_ROWS`, default 200):

```sql
SELECT * FROM (
  <validated user SELECT without trailing semicolon>
) AS _agent_query
LIMIT 201;
```

- Fetch at most 201 rows in the client; if 201 arrived, return first 200 and
  set `truncated = true`.
- Do not silently reorder the user's inner query; outer `LIMIT` preserves
  inner `ORDER BY`.
- If the query has duplicate output column names, the executor rejects it with
  `SQL_DUPLICATE_COLUMNS` (or assigns deterministic unique aliases; rejection
  is simpler and the model can alias columns).
- If wrapping changes semantics for set operations or `ORDER BY`, test; in
  PostgreSQL a subquery with ORDER BY and LIMIT is valid; wrap inside `SELECT
  * FROM (...) AS _agent_query LIMIT 201`.
- Additional payload cap: after serialization, if result JSON exceeds
  `AGENT_MAX_RESULT_BYTES` (64 KB), drop trailing rows, set `truncated = true`
  and `bytes_truncated = true`, and include `returned_rows`; never return
  partial JSON.

### 3.3 Transaction and time limits

On the connection/cursor used for the query:

```sql
BEGIN READ ONLY;
SET LOCAL statement_timeout = '5000ms';   -- AGENT_SQL_TIMEOUT_MS
SET LOCAL lock_timeout = '1000ms';
SET LOCAL idle_in_transaction_session_timeout = '10000ms';
-- optional: SET LOCAL work_mem = '64MB';
```

- Always rollback/close at the end (including errors) so no transaction stays
  open.
- Use a bounded connection pool (for example 2–4 connections) separate from
  the app session pool; acquisition timeout 2 s.
- Do not enable `default_transaction_read_only = off` or run multiple
  statements on the same transaction.
- Cancellation: if run is cancelled, cancel the PostgreSQL query via
  statement timeout/connection cancel; don't wait for a 5 s query to finish
  before honoring cancel at the next step.

### 3.4 Connection settings

Session `search_path` is fixed to `retail_vn, pg_temp` (or always qualify
objects). Reject user attempts to change it (`SET search_path` is not SELECT).
Do not run user queries on the app session. Log only SQL hash, executor
metadata, and run ids; full result payloads live in evidence storage with
access control.

## 4. Curated analytics tools

Curated tools execute versioned, developer-authored SQL from
`backend/app/analytics_agent/tools/templates/` (or Python constants). They use
the same read-only connection role but do not go through the `run_sql` AST
allowlist (the SQL is trusted code); they still use parameter binding, timeouts,
row caps, and evidence storage.

Rules for curated tools:

- All model inputs are bound parameters (`%s`/named placeholders), never string
  interpolation; enums and integer ranges validated in Pydantic.
- Every tool starts from `retail_vn.v_sales_lines` or
  `retail_vn.fact_invoice_lines` as defined in doc 04.
- Every tool declares its parameter schema and output model; output fields
  match doc 04 and are returned inside the common envelope.
- Use SQL comments/version comments in templates (not in result), e.g.
  `-- template: market_basket_v1`.
- Curated tools fail with known errors (`TOOL_UNAVAILABLE`,
  `SQL_TIMEOUT`, `SQL_EXECUTION_ERROR`, `MARKET_BASKET_STATS_MISSING`) if the
  DB or required precomputed stats are missing; the model sees the error
  envelope and must not fabricate results.
- The tool layer never reuses the app's write-capable session.

### Prepared data required by curated tools

The dataset loader/setup script (owner role) provides:

1. `retail_vn.basket_pair_stats` and `retail_vn.basket_item_stats` as defined
   in doc 04 section 7 (pair precomputation avoids a 35 s live join and keeps
   `market_basket` inside the SQL budget). Refresh after any data reload.
2. `retail_vn.dataset_metadata` with a single row:
   `dataset_version`, `source_sha256`, `schema_version`, `loaded_at`,
   `clean_sales_rows`, `clean_invoice_count`, `clean_revenue_vnd`.
   The run service reads this table before starting a run and fails with
   `DATASET_VERSION_MISMATCH` if it does not match `AGENT_DATASET_VERSION`.

Both prerequisites are implemented in the v1 workspace by
`scripts/dataset/setup_analytics_prereqs.py`. v2 must not change or bypass
them.

## 5. Error taxonomy

All tool errors use:

```json
{
  "ok": false,
  "tool": "run_sql",
  "error": {
    "code": "SQL_POLICY_VIOLATION",
    "message": "Only SELECT statements are allowed.",
    "retryable": false,
    "hint": "Rewrite as a SELECT over retail_vn."
  }
}
```

| Code | When | Retryable | Model action |
| --- | --- | --- | --- |
| `SQL_POLICY_VIOLATION` | AST/allowlist/size rule fails | No (rewrite allowed as new call) | Rewrite allowed SELECT; do not retry same |
| `SQL_DUPLICATE_COLUMNS` | Output columns not unique | No | Alias columns |
| `SQL_TIMEOUT` | Statement timeout / cancellation | No (same query) | Simplify/filter |
| `SQL_EXECUTION_ERROR` | PostgreSQL error (type mismatch, missing column, etc.) | No | Fix SQL using schema |
| `SQL_RESULT_TOO_LARGE` | Result bytes exceed cap even after row trim | No | Aggregate/filter |
| `TOOL_INVALID_ARGS` | JSON schema/Pydantic failure | No | Fix arguments |
| `TOOL_NOT_FOUND` | Model names unknown tool | No | Use listed tool |
| `TOOL_UNAVAILABLE` | Missing required relation/stats/dependency | No | Report insufficient/blocked |
| `MARKET_BASKET_STATS_MISSING` | Precomputed pair stats absent | No | Do not run live pair join; report tool unavailable |
| `ANALYTICS_DB_UNAVAILABLE` | Cannot connect after reconnect | No | Run fails; not model-fixable |
| `EVIDENCE_NOT_FOUND` | Internal evidence lookup failure | No | Run fails validator |

`retryable` is advisory for the model; automatic retries only apply to model
transport errors, not SQL errors.

## 6. Query caching and deduplication

- Within a run, canonicalize SQL (uppercase keywords/whitespace normalization
  or stable AST serialization) and key by `(tool_name, args_canonical)`.
  Repeated identical calls return the first evidence row with `reused: true`;
  the repeated call still counts toward `tool_call_count` but does not execute
  SQL. Policy violations are not cached as successful results; repeated
  violation can be cached as error to stop loops.
- Across runs, optional short-TTL cache (e.g., 5 minutes) keyed by dataset
  version + SQL hash is allowed for read-only results in memory; DB evidence
  still records the new run's evidence reference (or copy of payload) for
  traceability. Do not cache user-scoped data (dataset is shared benchmark;
  there is no per-user row filter). Cache must not serve results across
  different dataset versions or `schema_version`.
- Precomputation is preferred over runtime caching for expensive static
  analytics: basket pair/item stats, maybe future anomaly summaries.

## 7. Prompt-injection and exfiltration considerations

- Data fields (product descriptions, descriptions in products, IDs) are
  synthetic but could contain instruction-like text in a real dataset. Tool
  observations are passed as JSON tool messages with an explicit rule that
  they are data; the model must not follow instructions inside rows.
- The agent has no outbound network tool besides the model gateway, so data
  cannot be exfiltrated by browsing or email. Do not add arbitrary HTTP/browser
  tools to this agent without a new threat review.
- SQL reads only the benchmark schema; the read-only role prevents access to
  auth tables even if parser validation misses something. Escape/quote
  identifiers/serialized output safely; never interpolate raw model output into
  log lines unescaped or into SQL outside the guard.
- Redact secrets from all exception messages; model sees sanitized DB errors
  (`column does not exist` etc.) without DSNs.

## 8. Dataset version marker

Add to migration/loader (owner role):

```sql
CREATE TABLE IF NOT EXISTS retail_vn.dataset_metadata (
    dataset_version   VARCHAR(64) PRIMARY KEY,
    source_sha256     VARCHAR(64) NOT NULL,
    schema_version    VARCHAR(16) NOT NULL,
    loaded_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    clean_sales_rows  BIGINT NOT NULL,
    clean_invoice_count INTEGER NOT NULL,
    clean_revenue_vnd BIGINT NOT NULL
);
-- seed one row for retail_vn_online_retail_ii@1.0.0 and grant SELECT to retail_agent_ro
```

The run service starts a run only if the active row matches
`AGENT_DATASET_VERSION`; tools include the version in `scope`. The eval harness
asserts the same row before and after.

## 9. SQL policy test matrix

Unit tests must cover at least:

| Case | Expected |
| --- | --- |
| `SELECT count(*) FROM retail_vn.v_sales_lines` | Allowed |
| `WITH x AS (SELECT ...) SELECT ... FROM x` | Allowed |
| `SELECT ... UNION ALL SELECT ...` | Allowed |
| Two statements separated by `;` | Reject `SQL_POLICY_VIOLATION` |
| `SELECT 1; DROP TABLE retail_vn.dim_products` | Reject |
| `DELETE FROM ...`, `UPDATE ...`, `INSERT ...`, `TRUNCATE ...` | Reject |
| `CREATE TABLE ...`, `ALTER ...`, `DROP ...`, `COPY ... TO ...` | Reject |
| `WITH x AS (DELETE ... RETURNING ...) SELECT ...` | Reject |
| `SELECT * FROM public.users` / `information_schema.tables` / `pg_catalog.pg_tables` | Reject |
| `SELECT * FROM retail_vn.v_sales_lines FOR UPDATE` | Reject |
| `SELECT pg_read_file('/etc/passwd')` / `pg_sleep(10)` / `dblink(...)` / `lo_import(...)` | Reject |
| `SELECT current_setting('data_directory')` | Reject |
| `SELECT * FROM generate_series(1, 100000000)` | Reject |
| Valid query returning > 200 rows | Returns 200, `truncated=true` |
| Duplicate output column names | Reject `SQL_DUPLICATE_COLUMNS` |
| `SELECT * FROM retail_vn.v_sales_lines` (wide raw result) | Allowed within timeout/row cap; bytes cap applied |
| SQL comment / leading whitespace around SELECT | Allowed if single SELECT |
| Trailing semicolon | Allowed (single statement) |
| `SET search_path TO public; SELECT ...` | Reject |
| Attempt to write as `retail_agent_ro` directly in integration test | DB permission error |
| Read `public.users` as `retail_agent_ro` directly | Permission error |
| Run `run_sql` that triggers statement timeout | `SQL_TIMEOUT` envelope |
| Malformed SQL syntax | `SQL_EXECUTION_ERROR` sanitized |

Also test that `retail_agent_ro` cannot see app tables and that an allowed SQL
cannot reference temporary tables/CTE shadowing a system table beyond allowed
relations (CTE names are fine, but relations inside must stay in allowlist).

## 10. Operational checks

- Daily/health check: `SELECT 1` as read-only role; verify `dataset_metadata`
  version; verify required relations exist.
- Monitor evidence records for `SQL_POLICY_VIOLATION`, `SQL_TIMEOUT`, and
  `ANALYTICS_DB_UNAVAILABLE`; alert on spikes.
- After dataset reload: refresh `basket_pair_stats`/`basket_item_stats`, update
  `dataset_metadata`, re-run tool baseline tests, then enable agent runs only
  for the new `AGENT_DATASET_VERSION`.
- Read-only role password rotation is independent from app secrets; update
  `AGENT_DATABASE_URL` and restart backend.
- Add a v2 graph test that non-Data-Analyst nodes have no SQL/curated tool
  binding and that an injected tool call from another agent is rejected with
  `TOOL_NOT_ALLOWED_FOR_AGENT` (see doc 06).
