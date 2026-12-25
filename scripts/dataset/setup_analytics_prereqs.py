#!/usr/bin/env python3
"""Create analytics prerequisites in PostgreSQL and wire backend/.env.

Idempotent for local development:
  - creates/updates read-only role retail_agent_ro with a generated password
  - creates retail_vn.dataset_metadata and seeds it from dataset_manifest.json
  - rebuilds retail_vn.basket_item_stats and retail_vn.basket_pair_stats
  - grants SELECT on retail_vn relations to retail_agent_ro
  - updates backend/.env with AGENT_ENABLED and AGENT_DATABASE_URL

Run from repository root with backend/.venv/bin/python.
"""

from __future__ import annotations

import argparse
import json
import secrets
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
BACKEND_ENV = ROOT / "backend" / ".env"
MANIFEST = ROOT / "data" / "processed" / "dataset_manifest.json"
DATASET_VERSION = "retail_vn_online_retail_ii@1.0.0"


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def update_env(path: Path, updates: dict[str, str]) -> None:
    existing_lines = path.read_text().splitlines() if path.exists() else []
    seen: set[str] = set()
    new_lines: list[str] = []
    for line in existing_lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in updates:
                new_lines.append(f"{key}={updates[key]}")
                seen.add(key)
                continue
        new_lines.append(line)
    if new_lines and new_lines[-1].strip():
        new_lines.append("")
    for key, value in updates.items():
        if key not in seen:
            new_lines.append(f"{key}={value}")
    path.write_text("\n".join(new_lines) + "\n")
    path.chmod(0o600)


def libpq_url(url: str) -> str:
    if url.startswith("postgresql+psycopg://"):
        return "postgresql://" + url[len("postgresql+psycopg://") :]
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://") :]
    return url


def build_agent_dsn(app_url: str, password: str) -> str:
    parts = urlsplit(libpq_url(app_url))
    host = parts.hostname or "localhost"
    port = parts.port or 5432
    database = parts.path.lstrip("/") or "app_db"
    netloc = f"retail_agent_ro:{quote(password, safe='')}@{host}:{port}"
    return urlunsplit(("postgresql", netloc, "/" + database, "", ""))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-dsn", default=None)
    parser.add_argument("--env-file", type=Path, default=BACKEND_ENV)
    args = parser.parse_args()

    env = read_env(args.env_file)
    app_url = args.app_dsn or env.get("DATABASE_URL")
    if not app_url:
        raise SystemExit("DATABASE_URL not found in backend/.env or --app-dsn")
    admin_dsn = libpq_url(app_url)
    manifest = json.loads(MANIFEST.read_text())
    dataset_version = f"retail_vn_online_retail_ii@{manifest['version']}"

    # Reuse existing agent password if .env already has a role URL, else generate.
    agent_password = None
    existing = env.get("AGENT_DATABASE_URL", "")
    if existing:
        try:
            agent_password = urlsplit(libpq_url(existing)).password
        except ValueError:
            agent_password = None
    if not agent_password:
        agent_password = secrets.token_urlsafe(32)

    print("Connecting as owner role...")
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            exists = cur.execute(
                "SELECT 1 FROM pg_roles WHERE rolname = 'retail_agent_ro'"
            ).fetchone()
            if exists:
                cur.execute(
                    sql.SQL("ALTER ROLE retail_agent_ro LOGIN PASSWORD {}").format(
                        sql.Literal(agent_password)
                    )
                )
            else:
                cur.execute(
                    sql.SQL("CREATE ROLE retail_agent_ro LOGIN PASSWORD {}").format(
                        sql.Literal(agent_password)
                    )
                )
            for setting in (
                "default_transaction_read_only = on",
                "statement_timeout = '5s'",
                "lock_timeout = '1s'",
                "idle_in_transaction_session_timeout = '10s'",
            ):
                cur.execute(sql.SQL("ALTER ROLE retail_agent_ro SET " + setting))

            # Database identifier cannot be parameterized; quote via psycopg.sql.
            dbname = cur.execute("SELECT current_database()").fetchone()[0]
            cur.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO retail_agent_ro").format(
                    sql.Identifier(dbname)
                )
            )
            cur.execute("GRANT USAGE ON SCHEMA retail_vn TO retail_agent_ro")

            print("Creating dataset metadata, item stats, and pair stats tables...")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS retail_vn.dataset_metadata (
                    dataset_version     VARCHAR(64) PRIMARY KEY,
                    source_sha256       VARCHAR(64) NOT NULL,
                    schema_version      VARCHAR(16) NOT NULL,
                    loaded_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
                    clean_sales_rows    BIGINT NOT NULL,
                    clean_invoice_count INTEGER NOT NULL,
                    clean_revenue_vnd   BIGINT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS retail_vn.basket_item_stats (
                    stock_code     VARCHAR(40) PRIMARY KEY,
                    invoice_count  INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS retail_vn.basket_pair_stats (
                    stock_code_a   VARCHAR(40) NOT NULL,
                    stock_code_b   VARCHAR(40) NOT NULL,
                    invoice_count  INTEGER NOT NULL,
                    PRIMARY KEY (stock_code_a, stock_code_b),
                    CONSTRAINT basket_pair_order_chk CHECK (stock_code_a < stock_code_b)
                );
                """
            )
            cur.execute("TRUNCATE retail_vn.basket_item_stats, retail_vn.basket_pair_stats")
            print("Computing basket item stats...")
            cur.execute(
                """
                INSERT INTO retail_vn.basket_item_stats (stock_code, invoice_count)
                SELECT stock_code, count(*)::int
                FROM (
                    SELECT DISTINCT invoice_id, stock_code
                    FROM retail_vn.v_sales_lines
                ) b
                GROUP BY stock_code
                """
            )
            print("Computing basket pair stats (threshold count >= 10; this can take ~35s)...")
            cur.execute(
                """
                WITH b AS MATERIALIZED (
                    SELECT DISTINCT invoice_id, stock_code
                    FROM retail_vn.v_sales_lines
                )
                INSERT INTO retail_vn.basket_pair_stats (stock_code_a, stock_code_b, invoice_count)
                SELECT a.stock_code, b2.stock_code, count(*)::int
                FROM b a
                JOIN b b2
                  ON a.invoice_id = b2.invoice_id
                 AND a.stock_code < b2.stock_code
                GROUP BY a.stock_code, b2.stock_code
                HAVING count(*) >= 10
                """
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS basket_pair_stats_invoice_count_idx "
                "ON retail_vn.basket_pair_stats (invoice_count DESC)"
            )
            cur.execute("ANALYZE retail_vn.basket_item_stats")
            cur.execute("ANALYZE retail_vn.basket_pair_stats")

            totals = cur.execute(
                """
                SELECT count(*), count(DISTINCT invoice_id), sum(line_amount_vnd)
                FROM retail_vn.v_sales_lines
                """
            ).fetchone()
            source_sha = manifest["source"]["sha256"]
            cur.execute(
                """
                INSERT INTO retail_vn.dataset_metadata
                    (dataset_version, source_sha256, schema_version, loaded_at,
                     clean_sales_rows, clean_invoice_count, clean_revenue_vnd)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (dataset_version) DO UPDATE SET
                    source_sha256 = EXCLUDED.source_sha256,
                    schema_version = EXCLUDED.schema_version,
                    loaded_at = EXCLUDED.loaded_at,
                    clean_sales_rows = EXCLUDED.clean_sales_rows,
                    clean_invoice_count = EXCLUDED.clean_invoice_count,
                    clean_revenue_vnd = EXCLUDED.clean_revenue_vnd
                """,
                (
                    dataset_version,
                    source_sha,
                    "1.0",
                    datetime.now(UTC),
                    totals[0],
                    totals[1],
                    totals[2],
                ),
            )
            cur.execute(
                "GRANT SELECT ON ALL TABLES IN SCHEMA retail_vn TO retail_agent_ro"
            )
            item_count = cur.execute(
                "SELECT count(*) FROM retail_vn.basket_item_stats"
            ).fetchone()[0]
            pair_count = cur.execute(
                """
                SELECT count(*) FROM retail_vn.basket_pair_stats
                WHERE invoice_count >= ceil(0.005 * %s)
                """,
                (totals[1],),
            ).fetchone()[0]
            print(
                f"Dataset metadata: {totals[0]} lines, {totals[1]} invoices, "
                f"{totals[2]} VND; basket items {item_count}; pairs>=0.5% {pair_count}"
            )

    agent_dsn = build_agent_dsn(app_url, agent_password)
    update_env(
        args.env_file,
        {
            "AGENT_ENABLED": "true",
            "AGENT_DATABASE_URL": agent_dsn,
            "AGENT_DATASET_VERSION": dataset_version,
        },
    )
    print(f"Updated {args.env_file} with AGENT_ENABLED, AGENT_DATABASE_URL, AGENT_DATASET_VERSION")


if __name__ == "__main__":
    main()
