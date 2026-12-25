#!/usr/bin/env python3
"""Build the Vietnam-localised Online Retail II benchmark dataset.

Pipeline:
  1. Read both sheets of the source workbook exactly as text.
  2. Remove only cross-sheet duplicate copies of the same source row.
  3. Apply the deterministic Vietnam metadata layer (fixed FX, week-aligned
     calendar shift, normalized product codes, province assignment, product
     categories, calendar flags).
  4. Write database-ready gzip CSV files and run the invariant validator.

Run from the repository root:
    uv run --with duckdb python scripts/dataset/build_dataset.py
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import shutil
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import duckdb

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from catalog import (  # noqa: E402
    DATE_SHIFT_DAYS,
    GBP_TO_VND,
    PROVINCES,
    classify_product,
    normalize_stock_code,
    province_for_bucket,
    vn_holiday_for,
)

REPO_ROOT = SCRIPT_DIR.parents[1]
DEFAULT_XLSX = REPO_ROOT / "data" / "online_retail_II.xlsx"
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "processed"

SHEETS = [
    ("2009-2010", "Year 2009-2010"),
    ("2010-2011", "Year 2010-2011"),
]

RAW_COLUMNS = [
    "invoice_id",
    "stock_code_raw",
    "description_raw",
    "quantity_raw",
    "invoice_ts_raw",
    "price_raw",
    "customer_id_raw",
    "source_country",
]

FACT_COLUMNS = [
    "line_id",
    "invoice_id",
    "line_no",
    "invoice_ts",
    "invoice_date",
    "stock_code",
    "quantity",
    "unit_price_vnd",
    "line_amount_vnd",
    "customer_id",
    "is_cancellation",
    "is_return",
    "is_zero_price",
    "is_negative_price",
    "is_adjustment",
    "source_sheet",
]


def sql_quote(value: object) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def read_raw_sheets(con: duckdb.DuckDBPyConnection, xlsx_path: Path) -> None:
    """Load each worksheet as text into raw_<label> tables."""
    for label, sheet in SHEETS:
        table = f"raw_{label.replace('-', '_')}"
        con.execute(f"DROP TABLE IF EXISTS {table}")
        # Threads=1 keeps the scan order deterministic; we still avoid relying
        # on row order for identity because dedupe uses multiset occurrence.
        con.execute(
            f"""
            CREATE TABLE {table} AS
            SELECT
                {sql_quote(label)} AS source_sheet,
                trim("InvoiceID") AS invoice_id,
                trim("StockCode") AS stock_code_raw,
                "Description" AS description_raw,
                trim("Quantity") AS quantity_raw,
                trim("InvoiceDate") AS invoice_ts_raw,
                trim("Price") AS price_raw,
                trim("CustomerID") AS customer_id_raw,
                trim("Country") AS source_country
            FROM read_xlsx({sql_quote(xlsx_path)}, sheet={sql_quote(sheet)}, all_varchar=true)
            """
        )


def build_canonical(con: duckdb.DuckDBPyConnection) -> None:
    """Drop only duplicate copies of identical rows across the two sheets.

    Within a single sheet, repeated identical rows are retained because they
    can represent separate physical line entries. Across sheets, the same row
    is kept max(count_sheet1, count_sheet2) times.
    """
    cols = ", ".join(f'"{c}"' for c in RAW_COLUMNS)
    con.execute("DROP TABLE IF EXISTS canonical")
    con.execute(
        f"""
        CREATE TABLE canonical AS
        WITH a AS (
            SELECT *, row_number() OVER (PARTITION BY {cols}) AS occ
            FROM raw_2009_2010
        ),
        b AS (
            SELECT *, row_number() OVER (PARTITION BY {cols}) AS occ
            FROM raw_2010_2011
        ),
        u AS (SELECT * FROM a UNION ALL SELECT * FROM b),
        r AS (
            SELECT *, row_number() OVER (
                PARTITION BY {cols}, occ ORDER BY source_sheet
            ) AS rn
            FROM u
        )
        SELECT {cols}, source_sheet
        FROM r
        WHERE rn = 1
        """
    )


def build_typed_lines(con: duckdb.DuckDBPyConnection) -> None:
    """Apply the deterministic transforms and quality flags to canonical rows."""
    con.execute("DROP TABLE IF EXISTS typed_lines")
    con.execute(
        f"""
        CREATE TABLE typed_lines AS
        WITH base AS (
            SELECT
                invoice_id,
                upper(trim(stock_code_raw)) AS stock_code,
                nullif(
                    trim(regexp_replace(coalesce(description_raw, ''), '\\s+', ' ', 'g')),
                    ''
                ) AS description,
                CAST(quantity_raw AS INTEGER) AS quantity,
                DATE '1899-12-30'
                    + CAST(floor(CAST(invoice_ts_raw AS DOUBLE)) AS INTEGER)
                    + CAST(
                        round(
                            (CAST(invoice_ts_raw AS DOUBLE)
                             - floor(CAST(invoice_ts_raw AS DOUBLE))) * 86400
                        ) AS BIGINT
                      ) * INTERVAL 1 SECOND AS base_ts,
                CAST(
                    round(CAST(replace(price_raw, ',', '.') AS DOUBLE) * {GBP_TO_VND})
                    AS BIGINT
                ) AS unit_price_vnd,
                TRY_CAST(nullif(customer_id_raw, '') AS INTEGER) AS customer_id,
                source_sheet
            FROM canonical
        )
        SELECT
            invoice_id,
            stock_code,
            description,
            quantity,
            base_ts + INTERVAL {DATE_SHIFT_DAYS} DAY AS invoice_ts,
            CAST(base_ts + INTERVAL {DATE_SHIFT_DAYS} DAY AS DATE) AS invoice_date,
            unit_price_vnd,
            quantity * unit_price_vnd AS line_amount_vnd,
            customer_id,
            starts_with(invoice_id, 'C') AS is_cancellation,
            starts_with(invoice_id, 'A') AS is_adjustment,
            quantity < 0 AS is_return,
            unit_price_vnd = 0 AS is_zero_price,
            unit_price_vnd < 0 AS is_negative_price,
            source_sheet
        FROM base
        """
    )

    raw_bad_customer = con.execute(
        """
        SELECT count(*)
        FROM canonical
        WHERE customer_id_raw IS NOT NULL AND customer_id_raw <> ''
          AND TRY_CAST(customer_id_raw AS INTEGER) IS NULL
        """
    ).fetchone()[0]
    if raw_bad_customer:
        raise ValueError(
            f"{raw_bad_customer} customer_id_raw values cannot be parsed as INTEGER"
        )

    bad = con.execute(
        """
        SELECT
            count(*) FILTER (WHERE invoice_id IS NULL OR invoice_id = ''),
            count(*) FILTER (WHERE stock_code IS NULL OR stock_code = ''),
            count(*) FILTER (WHERE quantity IS NULL),
            count(*) FILTER (WHERE invoice_ts IS NULL),
            count(*) FILTER (WHERE unit_price_vnd IS NULL)
        FROM typed_lines
        """
    ).fetchone()
    if any(bad):
        raise ValueError(f"Unparseable required fields in typed_lines: {bad}")


def write_gzip_csv(
    path: Path, header: list[str], rows: list[tuple[object, ...]]
) -> None:
    with gzip.open(path, "wt", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        for row in rows:
            writer.writerow(
                ["" if value is None else value for value in row]
            )


def build_dim_products(
    con: duckdb.DuckDBPyConnection, out_dir: Path
) -> list[tuple[object, ...]]:
    product_rows = con.execute(
        """
        WITH descriptions AS (
            SELECT
                stock_code,
                coalesce(description, 'Unknown') AS description,
                count(*) AS n
            FROM typed_lines
            GROUP BY 1, 2
        ),
        ranked AS (
            SELECT
                stock_code,
                description,
                row_number() OVER (
                    PARTITION BY stock_code
                    ORDER BY n DESC, description
                ) AS rn
            FROM descriptions
        )
        SELECT stock_code, description
        FROM ranked
        WHERE rn = 1
        ORDER BY stock_code
        """
    ).fetchall()

    rows: list[tuple[object, ...]] = []
    for stock_code, description in product_rows:
        meta = classify_product(stock_code, description)
        rows.append(
            (
                stock_code,
                description,
                meta["product_category"],
                meta["product_category_vi"],
                "true" if meta["is_non_product"] else "false",
                "true" if meta["is_seasonal"] else "false",
            )
        )

    write_gzip_csv(
        out_dir / "dim_products.csv.gz",
        [
            "stock_code",
            "description",
            "product_category",
            "product_category_vi",
            "is_non_product",
            "is_seasonal",
        ],
        rows,
    )
    return rows


def build_dim_customers(
    con: duckdb.DuckDBPyConnection, out_dir: Path
) -> list[tuple[object, ...]]:
    customers = con.execute(
        """
        SELECT DISTINCT customer_id
        FROM typed_lines
        WHERE customer_id IS NOT NULL
        ORDER BY customer_id
        """
    ).fetchall()

    rows: list[tuple[object, ...]] = []
    for (customer_id,) in customers:
        digest = hashlib.md5(f"customer:{customer_id}".encode("utf-8")).hexdigest()
        bucket = int(digest[:8], 16) % 1000
        province, region = province_for_bucket(bucket)
        rows.append((customer_id, province, region))

    write_gzip_csv(
        out_dir / "dim_customers.csv.gz",
        ["customer_id", "province", "region"],
        rows,
    )
    return rows


def build_dim_calendar(
    con: duckdb.DuckDBPyConnection, out_dir: Path
) -> list[tuple[object, ...]]:
    start, end = con.execute(
        "SELECT min(invoice_date), max(invoice_date) FROM typed_lines"
    ).fetchone()
    if start is None or end is None:
        raise ValueError("typed_lines has no invoice dates")

    rows: list[tuple[object, ...]] = []
    day = start
    while day <= end:
        iso = day.isocalendar()
        is_holiday, holiday_name, is_tet_period = vn_holiday_for(day)
        rows.append(
            (
                day.isoformat(),
                day.year,
                (day.month - 1) // 3 + 1,
                day.month,
                iso.week,
                day.day,
                day.isoweekday(),
                day.strftime("%A"),
                "true" if day.isoweekday() >= 6 else "false",
                "true" if is_holiday else "false",
                holiday_name or "",
                "true" if is_tet_period else "false",
            )
        )
        day += timedelta(days=1)

    write_gzip_csv(
        out_dir / "dim_calendar.csv.gz",
        [
            "calendar_date",
            "year",
            "quarter",
            "month",
            "iso_week",
            "day_of_month",
            "day_of_week",
            "day_name",
            "is_weekend",
            "is_vn_public_holiday",
            "vn_holiday_name",
            "is_tet_period",
        ],
        rows,
    )
    return rows


def build_fact(con: duckdb.DuckDBPyConnection, out_dir: Path) -> None:
    con.execute(
        """
        CREATE OR REPLACE TABLE fact_ordered AS
        SELECT
            invoice_id,
            invoice_ts,
            invoice_date,
            stock_code,
            quantity,
            unit_price_vnd,
            line_amount_vnd,
            customer_id,
            is_cancellation,
            is_return,
            is_zero_price,
            is_negative_price,
            is_adjustment,
            source_sheet,
            row_number() OVER (
                PARTITION BY invoice_id
                ORDER BY invoice_ts, stock_code, quantity, unit_price_vnd,
                         customer_id, source_sheet
            ) AS line_no
        FROM typed_lines
        """
    )
    con.execute(
        """
        CREATE OR REPLACE TABLE fact_invoice_lines AS
        SELECT
            row_number() OVER (ORDER BY invoice_ts, invoice_id, line_no) AS line_id,
            invoice_id,
            CAST(line_no AS SMALLINT) AS line_no,
            invoice_ts,
            invoice_date,
            stock_code,
            quantity,
            unit_price_vnd,
            line_amount_vnd,
            customer_id,
            is_cancellation,
            is_return,
            is_zero_price,
            is_negative_price,
            is_adjustment,
            source_sheet
        FROM fact_ordered
        """
    )

    max_line_no = con.execute(
        "SELECT max(line_no) FROM fact_invoice_lines"
    ).fetchone()[0]
    if max_line_no > 32767:
        raise ValueError(f"line_no exceeds SMALLINT range: {max_line_no}")

    fact_path = out_dir / "fact_invoice_lines.csv.gz"
    con.execute(
        f"""
        COPY (
            SELECT {", ".join(FACT_COLUMNS)}
            FROM fact_invoice_lines
            ORDER BY line_id
        ) TO {sql_quote(fact_path)} (FORMAT CSV, HEADER true, COMPRESSION GZIP)
        """
    )


def run_validation(xlsx_path: Path, out_dir: Path) -> None:
    validator = SCRIPT_DIR / "validate_dataset.py"
    subprocess.run(
        [
            sys.executable,
            str(validator),
            "--xlsx",
            str(xlsx_path),
            "--processed",
            str(out_dir),
        ],
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xlsx", type=Path, default=DEFAULT_XLSX)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args()

    xlsx_path = args.xlsx.resolve()
    out_dir = args.out_dir.resolve()
    if not xlsx_path.exists():
        raise FileNotFoundError(xlsx_path)

    out_dir.mkdir(parents=True, exist_ok=True)
    work_db = out_dir / ".build.duckdb"
    if work_db.exists():
        work_db.unlink()

    con = duckdb.connect(str(work_db))
    try:
        con.execute("INSTALL excel; LOAD excel;")
        read_raw_sheets(con, xlsx_path)
        build_canonical(con)
        build_typed_lines(con)

        products = build_dim_products(con, out_dir)
        customers = build_dim_customers(con, out_dir)
        calendar = build_dim_calendar(con, out_dir)
        build_fact(con, out_dir)

        raw_by_sheet = {
            label: con.execute(
                f"SELECT count(*) FROM raw_{label.replace('-', '_')}"
            ).fetchone()[0]
            for label, _ in SHEETS
        }
        canonical_count = con.execute("SELECT count(*) FROM canonical").fetchone()[0]
        typed_count = con.execute("SELECT count(*) FROM typed_lines").fetchone()[0]
        if canonical_count != typed_count:
            raise AssertionError("typed_lines row count drifted from canonical")

        print(
            "Built canonical rows: "
            f"{canonical_count:,} (raw {sum(raw_by_sheet.values()):,}); "
            f"products {len(products):,}; customers {len(customers):,}; "
            f"calendar days {len(calendar):,}"
        )
    finally:
        con.close()
        if work_db.exists():
            work_db.unlink()
        for suffix in ("-wal", "-tmp"):
            sidecar = Path(str(work_db) + suffix)
            if sidecar.exists():
                sidecar.unlink()

    # Also remove stale metadata files from older runs, keeping outputs clean.
    old_manifest = out_dir / "dataset_manifest.json"
    if old_manifest.exists():
        old_manifest.unlink()

    run_validation(xlsx_path, out_dir)
    print(f"Outputs written to {out_dir}")


if __name__ == "__main__":
    main()
