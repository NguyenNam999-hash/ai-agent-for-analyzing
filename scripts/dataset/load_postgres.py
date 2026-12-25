#!/usr/bin/env python3
"""Create the retail_vn schema in PostgreSQL and load the processed CSVs.

Requires psycopg 3 (already present in backend/.venv in this repository).

Examples:
    backend/.venv/bin/python scripts/dataset/load_postgres.py \
        --dsn postgresql://app_user:change-me@localhost:5432/app_db

    DATABASE_URL=postgresql+psycopg://user:pass@host:5432/db \
        backend/.venv/bin/python scripts/dataset/load_postgres.py

WARNING: this recreates the tables in the retail_vn schema. Other schemas
(for example public auth tables) are not touched.
"""

from __future__ import annotations

import argparse
import gzip
import os
import sys
from pathlib import Path

import psycopg

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[1]
DEFAULT_SCHEMA = SCRIPT_DIR / "schema_postgres.sql"
DEFAULT_PROCESSED = REPO_ROOT / "data" / "processed"

LOAD_ORDER = [
    ("dim_products", "dim_products.csv.gz"),
    ("dim_customers", "dim_customers.csv.gz"),
    ("dim_calendar", "dim_calendar.csv.gz"),
    ("fact_invoice_lines", "fact_invoice_lines.csv.gz"),
]

CHUNK_SIZE = 1 << 20


def normalize_dsn(dsn: str) -> str:
    """Accept both libpq URLs and SQLAlchemy PostgreSQL URLs."""
    if dsn.startswith("postgresql+psycopg://"):
        return "postgresql://" + dsn[len("postgresql+psycopg://") :]
    if dsn.startswith("postgres://"):
        return "postgresql://" + dsn[len("postgres://") :]
    return dsn


def copy_gzip_csv(cur: psycopg.Cursor, table: str, path: Path) -> None:
    statement = (
        f"COPY retail_vn.{table} FROM STDIN "
        "WITH (FORMAT csv, HEADER true)"
    )
    with gzip.open(path, "rb") as source, cur.copy(statement) as copy:
        while chunk := source.read(CHUNK_SIZE):
            copy.write(chunk)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dsn",
        default=os.environ.get("DATABASE_URL"),
        help="PostgreSQL connection URL (default: $DATABASE_URL)",
    )
    parser.add_argument(
        "--processed-dir",
        type=Path,
        default=DEFAULT_PROCESSED,
        help="Directory containing the processed .csv.gz files",
    )
    parser.add_argument(
        "--schema",
        type=Path,
        default=DEFAULT_SCHEMA,
        help="Path to schema_postgres.sql",
    )
    args = parser.parse_args()

    if not args.dsn:
        parser.error("pass --dsn or set DATABASE_URL")
    processed = args.processed_dir.resolve()
    for _, file_name in LOAD_ORDER:
        if not (processed / file_name).exists():
            parser.error(f"missing input file: {processed / file_name}")

    dsn = normalize_dsn(args.dsn)
    schema_sql = args.schema.resolve().read_text(encoding="utf-8")

    with psycopg.connect(dsn) as connection:
        connection.autocommit = True
        with connection.cursor() as cursor:
            cursor.execute(schema_sql)

        for table, file_name in LOAD_ORDER:
            with connection.cursor() as cursor:
                copy_gzip_csv(cursor, table, processed / file_name)
            print(f"loaded {table}")

        with connection.cursor() as cursor:
            cursor.execute("ANALYZE retail_vn.fact_invoice_lines")
            cursor.execute(
                """
                SELECT 'fact_invoice_lines', count(*)
                FROM retail_vn.fact_invoice_lines
                UNION ALL
                SELECT 'v_sales_lines', count(*)
                FROM retail_vn.v_sales_lines
                UNION ALL
                SELECT 'dim_products', count(*)
                FROM retail_vn.dim_products
                UNION ALL
                SELECT 'dim_customers', count(*)
                FROM retail_vn.dim_customers
                UNION ALL
                SELECT 'dim_calendar', count(*)
                FROM retail_vn.dim_calendar
                ORDER BY 1
                """
            )
            for name, count in cursor.fetchall():
                print(f"{name}: {count}")


if __name__ == "__main__":
    try:
        main()
    except psycopg.Error as exc:
        print(f"PostgreSQL error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
