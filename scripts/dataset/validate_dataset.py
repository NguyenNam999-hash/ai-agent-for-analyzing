#!/usr/bin/env python3
"""Validate the Vietnam-localised benchmark files against the raw workbook.

Every check is recorded in data/processed/dataset_manifest.json. The script
exits non-zero if any invariant fails.

Run:
    uv run --with duckdb python scripts/dataset/validate_dataset.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import timedelta
from pathlib import Path

import duckdb

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from catalog import (  # noqa: E402
    DATE_SHIFT_DAYS,
    GBP_TO_VND,
    NON_PRODUCT_CODES,
    NON_PRODUCT_CODE_PREFIXES,
)

REPO_ROOT = SCRIPT_DIR.parents[1]
DEFAULT_XLSX = REPO_ROOT / "data" / "online_retail_II.xlsx"
DEFAULT_PROCESSED = REPO_ROOT / "data" / "processed"

SHEETS = [
    ("2009-2010", "Year 2009-2010"),
    ("2010-2011", "Year 2010-2011"),
]

EXPECTED_RAW_ROWS = {"2009-2010": 525_461, "2010-2011": 541_910}
EXPECTED_CANONICAL_ROWS = 1_044_848
EXPECTED_INVOICES = 53_628
EXPECTED_CUSTOMERS = 5_942
EXPECTED_PRODUCTS = 5_131
MONTH_SHARE_TOLERANCE_PP = 0.5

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

FACT_VALUE_COLUMNS = [
    "invoice_id",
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


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sql_quote(value: object) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def sql_path(path: Path) -> str:
    return sql_quote(path)


class Checks:
    def __init__(self) -> None:
        self.items: list[dict[str, object]] = []

    def add(self, name: str, passed: bool, detail: object) -> None:
        self.items.append({"name": name, "passed": bool(passed), "detail": detail})

    @property
    def failed(self) -> list[dict[str, object]]:
        return [item for item in self.items if not item["passed"]]


def scalar(con: duckdb.DuckDBPyConnection, sql: str) -> object:
    return con.execute(sql).fetchone()[0]


def load_raw_sheets(con: duckdb.DuckDBPyConnection, xlsx_path: Path) -> None:
    for label, sheet in SHEETS:
        table = f"raw_{label.replace('-', '_')}"
        con.execute(f"DROP TABLE IF EXISTS {table}")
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


def build_canonical_raw(con: duckdb.DuckDBPyConnection) -> None:
    cols = ", ".join(f'"{c}"' for c in RAW_COLUMNS)
    con.execute("DROP TABLE IF EXISTS canonical_raw")
    con.execute(
        f"""
        CREATE TABLE canonical_raw AS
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


def create_raw_derived_view(con: duckdb.DuckDBPyConnection) -> None:
    """Raw-side typed projection used by invariants independent of outputs."""
    con.execute("DROP TABLE IF EXISTS raw_derived")
    con.execute(
        f"""
        CREATE TABLE raw_derived AS
        SELECT
            invoice_id,
            upper(trim(stock_code_raw)) AS stock_code,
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
        FROM canonical_raw
        """
    )


def load_processed(con: duckdb.DuckDBPyConnection, processed: Path) -> None:
    fact_path = processed / "fact_invoice_lines.csv.gz"
    product_path = processed / "dim_products.csv.gz"
    customer_path = processed / "dim_customers.csv.gz"
    calendar_path = processed / "dim_calendar.csv.gz"

    con.execute(
        f"""
        CREATE TABLE p_fact AS
        SELECT * FROM read_csv(
            {sql_path(fact_path)},
            header = true,
            nullstr = '',
            columns = {{
                'line_id': 'BIGINT',
                'invoice_id': 'VARCHAR',
                'line_no': 'SMALLINT',
                'invoice_ts': 'TIMESTAMP',
                'invoice_date': 'DATE',
                'stock_code': 'VARCHAR',
                'quantity': 'INTEGER',
                'unit_price_vnd': 'BIGINT',
                'line_amount_vnd': 'BIGINT',
                'customer_id': 'INTEGER',
                'is_cancellation': 'BOOLEAN',
                'is_return': 'BOOLEAN',
                'is_zero_price': 'BOOLEAN',
                'is_negative_price': 'BOOLEAN',
                'is_adjustment': 'BOOLEAN',
                'source_sheet': 'VARCHAR'
            }}
        )
        """
    )
    con.execute(
        f"""
        CREATE TABLE p_products AS
        SELECT * FROM read_csv(
            {sql_path(product_path)},
            header = true,
            nullstr = '',
            columns = {{
                'stock_code': 'VARCHAR',
                'description': 'VARCHAR',
                'product_category': 'VARCHAR',
                'product_category_vi': 'VARCHAR',
                'is_non_product': 'BOOLEAN',
                'is_seasonal': 'BOOLEAN'
            }}
        )
        """
    )
    con.execute(
        f"""
        CREATE TABLE p_customers AS
        SELECT * FROM read_csv(
            {sql_path(customer_path)},
            header = true,
            nullstr = '',
            columns = {{
                'customer_id': 'INTEGER',
                'province': 'VARCHAR',
                'region': 'VARCHAR'
            }}
        )
        """
    )
    con.execute(
        f"""
        CREATE TABLE p_calendar AS
        SELECT * FROM read_csv(
            {sql_path(calendar_path)},
            header = true,
            nullstr = '',
            columns = {{
                'calendar_date': 'DATE',
                'year': 'SMALLINT',
                'quarter': 'SMALLINT',
                'month': 'SMALLINT',
                'iso_week': 'SMALLINT',
                'day_of_month': 'SMALLINT',
                'day_of_week': 'SMALLINT',
                'day_name': 'VARCHAR',
                'is_weekend': 'BOOLEAN',
                'is_vn_public_holiday': 'BOOLEAN',
                'vn_holiday_name': 'VARCHAR',
                'is_tet_period': 'BOOLEAN'
            }}
        )
        """
    )


def transformed_raw_columns_sql() -> str:
    """SQL projection matching the intended fact values, without line ids."""
    return f"""
        SELECT
            invoice_id,
            base_ts + INTERVAL {DATE_SHIFT_DAYS} DAY AS invoice_ts,
            CAST(base_ts + INTERVAL {DATE_SHIFT_DAYS} DAY AS DATE) AS invoice_date,
            stock_code,
            quantity,
            unit_price_vnd,
            quantity * unit_price_vnd AS line_amount_vnd,
            customer_id,
            starts_with(invoice_id, 'C') AS is_cancellation,
            quantity < 0 AS is_return,
            unit_price_vnd = 0 AS is_zero_price,
            unit_price_vnd < 0 AS is_negative_price,
            starts_with(invoice_id, 'A') AS is_adjustment,
            source_sheet
        FROM raw_derived
    """


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xlsx", type=Path, default=DEFAULT_XLSX)
    parser.add_argument("--processed", type=Path, default=DEFAULT_PROCESSED)
    args = parser.parse_args()

    xlsx_path = args.xlsx.resolve()
    processed = args.processed.resolve()
    manifest_path = processed / "dataset_manifest.json"

    for required in (
        "fact_invoice_lines.csv.gz",
        "dim_products.csv.gz",
        "dim_customers.csv.gz",
        "dim_calendar.csv.gz",
    ):
        if not (processed / required).exists():
            raise FileNotFoundError(processed / required)

    work_db = processed / ".validate.duckdb"
    if work_db.exists():
        work_db.unlink()

    con = duckdb.connect(str(work_db))
    checks = Checks()
    metrics: dict[str, object] = {}
    manifest: dict[str, object] = {
        "dataset": "retail_vn_online_retail_ii",
        "version": "1.0.0",
        "approach": "C - hybrid: structure-preserving remap with Vietnam metadata",
    }

    try:
        con.execute("INSTALL excel; LOAD excel;")
        load_raw_sheets(con, xlsx_path)
        build_canonical_raw(con)
        create_raw_derived_view(con)
        load_processed(con, processed)

        # --- Source and canonical counts ---------------------------------
        raw_counts = {
            label: con.execute(
                f"SELECT count(*) FROM raw_{label.replace('-', '_')}"
            ).fetchone()[0]
            for label, _ in SHEETS
        }
        raw_total = sum(raw_counts.values())
        checks.add(
            "source_sheet_rows",
            raw_counts == EXPECTED_RAW_ROWS,
            {"observed": raw_counts, "expected": EXPECTED_RAW_ROWS},
        )

        canonical_rows = scalar(con, "SELECT count(*) FROM canonical_raw")
        checks.add(
            "canonical_row_count",
            canonical_rows == EXPECTED_CANONICAL_ROWS,
            {"observed": canonical_rows, "expected": EXPECTED_CANONICAL_ROWS},
        )
        duplicates_removed = raw_total - canonical_rows
        manifest["source"] = {
            "file": xlsx_path.name,
            "sha256": sha256_file(xlsx_path),
            "sheets": raw_counts,
            "raw_rows": raw_total,
        }
        manifest["canonical"] = {
            "rows": canonical_rows,
            "cross_sheet_duplicate_rows_removed": duplicates_removed,
        }

        fact_rows = scalar(con, "SELECT count(*) FROM p_fact")
        checks.add(
            "fact_row_count_matches_canonical",
            fact_rows == canonical_rows,
            {"fact_rows": fact_rows, "canonical_rows": canonical_rows},
        )

        # --- Structural keys and arithmetic ------------------------------
        duplicate_line_ids = scalar(
            con,
            "SELECT count(*) - count(DISTINCT line_id) FROM p_fact",
        )
        duplicate_invoice_line_nos = scalar(
            con,
            """
            SELECT count(*) FROM (
                SELECT invoice_id, line_no
                FROM p_fact
                GROUP BY 1, 2
                HAVING count(*) > 1
            )
            """,
        )
        invalid_required = scalar(
            con,
            """
            SELECT count(*)
            FROM p_fact
            WHERE line_id IS NULL OR invoice_id IS NULL OR invoice_id = ''
               OR line_no IS NULL OR invoice_ts IS NULL OR invoice_date IS NULL
               OR stock_code IS NULL OR stock_code = '' OR quantity IS NULL
               OR unit_price_vnd IS NULL OR line_amount_vnd IS NULL
               OR is_cancellation IS NULL OR is_return IS NULL
               OR is_zero_price IS NULL OR is_negative_price IS NULL
               OR is_adjustment IS NULL OR source_sheet IS NULL
            """,
        )
        invalid_amount = scalar(
            con,
            """
            SELECT count(*) FROM p_fact
            WHERE line_amount_vnd <> quantity * unit_price_vnd
            """,
        )
        invalid_invoice_date = scalar(
            con,
            """
            SELECT count(*) FROM p_fact
            WHERE invoice_date <> CAST(invoice_ts AS DATE)
            """,
        )
        checks.add(
            "fact_primary_key_and_required_fields",
            duplicate_line_ids == 0
            and duplicate_invoice_line_nos == 0
            and invalid_required == 0,
            {
                "duplicate_line_ids": duplicate_line_ids,
                "duplicate_invoice_line_nos": duplicate_invoice_line_nos,
                "invalid_required_fields": invalid_required,
            },
        )
        checks.add(
            "fact_amount_and_date_formulas",
            invalid_amount == 0 and invalid_invoice_date == 0,
            {
                "invalid_line_amount": invalid_amount,
                "invalid_invoice_date": invalid_invoice_date,
            },
        )

        # --- Exact row-level transformed multiset ------------------------
        con.execute(
            f"""
            CREATE TABLE expected_fact AS
            {transformed_raw_columns_sql()}
            """
        )
        cols = ", ".join(FACT_VALUE_COLUMNS)
        only_processed = scalar(
            con,
            f"""
            SELECT count(*) FROM (
                SELECT {cols} FROM p_fact
                EXCEPT ALL
                SELECT {cols} FROM expected_fact
            )
            """,
        )
        only_expected = scalar(
            con,
            f"""
            SELECT count(*) FROM (
                SELECT {cols} FROM expected_fact
                EXCEPT ALL
                SELECT {cols} FROM p_fact
            )
            """,
        )
        checks.add(
            "row_level_transform_exact",
            only_processed == 0 and only_expected == 0,
            {"only_in_processed": only_processed, "only_in_expected": only_expected},
        )

        # --- Date-shift and time-pattern invariants ----------------------
        raw_min, raw_max = con.execute(
            "SELECT min(base_ts), max(base_ts) FROM raw_derived"
        ).fetchone()
        fact_min, fact_max = con.execute(
            "SELECT min(invoice_ts), max(invoice_ts) FROM p_fact"
        ).fetchone()
        expected_min = raw_min + timedelta(days=DATE_SHIFT_DAYS)
        expected_max = raw_max + timedelta(days=DATE_SHIFT_DAYS)
        checks.add(
            "date_shift_constant",
            fact_min == expected_min and fact_max == expected_max,
            {
                "shift_days": DATE_SHIFT_DAYS,
                "original_range": [raw_min.isoformat(sep=" "), raw_max.isoformat(sep=" ")],
                "vietnam_range": [fact_min.isoformat(sep=" "), fact_max.isoformat(sep=" ")],
            },
        )

        weekday_hour_mismatch = scalar(
            con,
            """
            WITH raw_w AS (
                SELECT isodow(base_ts) AS dow, extract('hour' FROM base_ts) AS hr,
                       count(*) AS n
                FROM raw_derived GROUP BY 1, 2
            ),
            fact_w AS (
                SELECT isodow(invoice_ts) AS dow,
                       extract('hour' FROM invoice_ts) AS hr, count(*) AS n
                FROM p_fact GROUP BY 1, 2
            )
            SELECT coalesce(sum(abs(coalesce(raw_w.n, 0) - coalesce(fact_w.n, 0))), 0)
            FROM raw_w FULL OUTER JOIN fact_w USING (dow, hr)
            """,
        )
        checks.add(
            "weekday_hour_distribution",
            weekday_hour_mismatch == 0,
            {"total_absolute_count_difference": int(weekday_hour_mismatch)},
        )

        month_diff = con.execute(
            """
            WITH raw_m AS (
                SELECT extract('month' FROM base_ts) AS m, count(*) AS n
                FROM raw_derived GROUP BY 1
            ),
            raw_total AS (SELECT count(*) AS n FROM raw_derived),
            fact_m AS (
                SELECT extract('month' FROM invoice_ts) AS m, count(*) AS n
                FROM p_fact GROUP BY 1
            ),
            fact_total AS (SELECT count(*) AS n FROM p_fact)
            SELECT coalesce(max(abs(
                coalesce(raw_m.n, 0) * 1.0 / raw_total.n
                - coalesce(fact_m.n, 0) * 1.0 / fact_total.n
            )), 0) * 100
            FROM raw_m FULL OUTER JOIN fact_m USING (m)
            CROSS JOIN raw_total CROSS JOIN fact_total
            """,
        ).fetchone()[0]
        metrics["month_share_max_abs_diff_pp"] = round(float(month_diff), 6)
        checks.add(
            "month_share_drift_within_tolerance",
            float(month_diff) <= MONTH_SHARE_TOLERANCE_PP,
            {
                "max_abs_diff_pp": round(float(month_diff), 6),
                "tolerance_pp": MONTH_SHARE_TOLERANCE_PP,
            },
        )

        # --- Invoice, quantity, price, customer structure ----------------
        raw_invoice_count = scalar(
            con, "SELECT count(DISTINCT invoice_id) FROM canonical_raw"
        )
        fact_invoice_count = scalar(con, "SELECT count(DISTINCT invoice_id) FROM p_fact")
        checks.add(
            "distinct_invoice_count",
            raw_invoice_count == fact_invoice_count == EXPECTED_INVOICES,
            {
                "raw": raw_invoice_count,
                "fact": fact_invoice_count,
                "expected": EXPECTED_INVOICES,
            },
        )

        invoice_size_mismatch = scalar(
            con,
            """
            WITH raw_sizes AS (
                SELECT invoice_id, count(*) AS lines
                FROM canonical_raw GROUP BY 1
            ),
            fact_sizes AS (
                SELECT invoice_id, count(*) AS lines
                FROM p_fact GROUP BY 1
            )
            SELECT count(*)
            FROM raw_sizes FULL OUTER JOIN fact_sizes USING (invoice_id)
            WHERE coalesce(raw_sizes.lines, -1) <> coalesce(fact_sizes.lines, -1)
            """,
        )
        checks.add(
            "invoice_size_distribution",
            invoice_size_mismatch == 0,
            {"mismatched_invoices": int(invoice_size_mismatch)},
        )

        quantity_mismatch = scalar(
            con,
            """
            WITH raw_q AS (
                SELECT quantity, count(*) AS n FROM raw_derived GROUP BY 1
            ),
            fact_q AS (
                SELECT quantity, count(*) AS n FROM p_fact GROUP BY 1
            )
            SELECT coalesce(sum(abs(coalesce(raw_q.n, 0) - coalesce(fact_q.n, 0))), 0)
            FROM raw_q FULL OUTER JOIN fact_q USING (quantity)
            """,
        )
        checks.add(
            "quantity_distribution",
            quantity_mismatch == 0,
            {"total_absolute_count_difference": int(quantity_mismatch)},
        )

        price_summary = con.execute(
            """
            SELECT
                min(unit_price_vnd), max(unit_price_vnd),
                count(*) FILTER (WHERE unit_price_vnd = 0),
                count(*) FILTER (WHERE unit_price_vnd < 0)
            FROM p_fact
            """
        ).fetchone()
        raw_price_summary = con.execute(
            """
            SELECT
                min(unit_price_vnd), max(unit_price_vnd),
                count(*) FILTER (WHERE unit_price_vnd = 0),
                count(*) FILTER (WHERE unit_price_vnd < 0),
                min(unit_price_vnd) FILTER (WHERE unit_price_vnd > 0),
                max(unit_price_vnd) FILTER (WHERE unit_price_vnd > 0)
            FROM raw_derived
            """
        ).fetchone()
        checks.add(
            "price_level_and_sign_structure",
            float(price_summary[0]) == float(raw_price_summary[0])
            and float(price_summary[1]) == float(raw_price_summary[1])
            and int(price_summary[2]) == int(raw_price_summary[2])
            and int(price_summary[3]) == int(raw_price_summary[3]),
            {
                "fx_rate_gbp_to_vnd": GBP_TO_VND,
                "min_unit_price_vnd": int(price_summary[0]),
                "max_unit_price_vnd": int(price_summary[1]),
                "zero_price_lines": int(price_summary[2]),
                "negative_price_lines": int(price_summary[3]),
            },
        )
        metrics["positive_price_min_vnd"] = int(raw_price_summary[4] or 0)
        metrics["positive_price_max_vnd"] = int(raw_price_summary[5] or 0)

        raw_customer_counts = con.execute(
            """
            SELECT count(DISTINCT customer_id),
                   count(*) FILTER (WHERE customer_id IS NULL)
            FROM raw_derived
            """
        ).fetchone()
        fact_customer_counts = con.execute(
            """
            SELECT count(DISTINCT customer_id),
                   count(*) FILTER (WHERE customer_id IS NULL)
            FROM p_fact
            """
        ).fetchone()
        checks.add(
            "customer_id_null_and_distinct_structure",
            raw_customer_counts == fact_customer_counts
            and int(fact_customer_counts[0]) == EXPECTED_CUSTOMERS,
            {
                "raw": [int(raw_customer_counts[0]), int(raw_customer_counts[1])],
                "fact": [int(fact_customer_counts[0]), int(fact_customer_counts[1])],
                "expected_distinct": EXPECTED_CUSTOMERS,
            },
        )

        customer_revenue_mismatch = scalar(
            con,
            """
            WITH raw_rev AS (
                SELECT customer_id, sum(quantity * unit_price_vnd) AS amount
                FROM raw_derived
                WHERE customer_id IS NOT NULL
                GROUP BY 1
            ),
            fact_rev AS (
                SELECT customer_id, sum(line_amount_vnd) AS amount
                FROM p_fact
                WHERE customer_id IS NOT NULL
                GROUP BY 1
            )
            SELECT count(*)
            FROM raw_rev FULL OUTER JOIN fact_rev USING (customer_id)
            WHERE coalesce(raw_rev.amount, -1) <> coalesce(fact_rev.amount, -1)
            """,
        )
        checks.add(
            "customer_revenue_ranking_structure",
            customer_revenue_mismatch == 0,
            {"mismatched_customers": int(customer_revenue_mismatch)},
        )

        # --- Flags derived from source semantics -------------------------
        flag_counts = con.execute(
            """
            SELECT
                count(*) FILTER (WHERE is_cancellation),
                count(*) FILTER (WHERE is_return),
                count(*) FILTER (WHERE is_zero_price),
                count(*) FILTER (WHERE is_negative_price),
                count(*) FILTER (WHERE is_adjustment)
            FROM p_fact
            """
        ).fetchone()
        raw_flag_counts = con.execute(
            """
            SELECT
                count(*) FILTER (WHERE starts_with(invoice_id, 'C')),
                count(*) FILTER (WHERE quantity < 0),
                count(*) FILTER (WHERE unit_price_vnd = 0),
                count(*) FILTER (WHERE unit_price_vnd < 0),
                count(*) FILTER (WHERE starts_with(invoice_id, 'A'))
            FROM raw_derived
            """
        ).fetchone()
        checks.add(
            "quality_flag_counts",
            tuple(int(v) for v in flag_counts) == tuple(int(v) for v in raw_flag_counts),
            {
                "cancellation": int(flag_counts[0]),
                "return_or_negative_quantity": int(flag_counts[1]),
                "zero_price": int(flag_counts[2]),
                "negative_price": int(flag_counts[3]),
                "adjustment_invoice": int(flag_counts[4]),
            },
        )

        # --- Dimension integrity -----------------------------------------
        product_rows = scalar(con, "SELECT count(*) FROM p_products")
        product_distinct = scalar(con, "SELECT count(DISTINCT stock_code) FROM p_products")
        customer_rows = scalar(con, "SELECT count(*) FROM p_customers")
        customer_distinct = scalar(
            con, "SELECT count(DISTINCT customer_id) FROM p_customers"
        )
        calendar_rows = scalar(con, "SELECT count(*) FROM p_calendar")
        calendar_distinct = scalar(
            con, "SELECT count(DISTINCT calendar_date) FROM p_calendar"
        )
        missing_product = scalar(
            con,
            """
            SELECT count(*) FROM p_fact f
            LEFT JOIN p_products p USING (stock_code)
            WHERE p.stock_code IS NULL
            """,
        )
        missing_customer = scalar(
            con,
            """
            SELECT count(*) FROM p_fact f
            LEFT JOIN p_customers c USING (customer_id)
            WHERE f.customer_id IS NOT NULL AND c.customer_id IS NULL
            """,
        )
        missing_calendar = scalar(
            con,
            """
            SELECT count(*) FROM p_fact f
            LEFT JOIN p_calendar c ON c.calendar_date = f.invoice_date
            WHERE c.calendar_date IS NULL
            """,
        )
        checks.add(
            "dimension_keys_and_referential_integrity",
            product_rows == product_distinct == EXPECTED_PRODUCTS
            and customer_rows == customer_distinct == EXPECTED_CUSTOMERS
            and calendar_rows == calendar_distinct
            and missing_product == 0
            and missing_customer == 0
            and missing_calendar == 0,
            {
                "products": product_rows,
                "customers": customer_rows,
                "calendar_days": calendar_rows,
                "missing_product_fk": int(missing_product),
                "missing_customer_fk": int(missing_customer),
                "missing_calendar_fk": int(missing_calendar),
            },
        )

        # --- Top market-basket pairs -------------------------------------
        non_product_codes = [row[0] for row in con.execute(
            "SELECT stock_code FROM p_products WHERE is_non_product ORDER BY 1"
        ).fetchall()]
        non_product_sql = ", ".join(sql_quote(code) for code in non_product_codes)
        con.execute(
            f"""
            CREATE TABLE raw_baskets AS
            SELECT DISTINCT invoice_id, stock_code
            FROM raw_derived
            WHERE NOT starts_with(invoice_id, 'C')
              AND quantity > 0
              AND unit_price_vnd > 0
              AND stock_code NOT IN ({non_product_sql})
            """
        )
        con.execute(
            """
            CREATE TABLE fact_baskets AS
            SELECT DISTINCT f.invoice_id, f.stock_code
            FROM p_fact f
            JOIN p_products p USING (stock_code)
            WHERE NOT f.is_cancellation
              AND NOT f.is_return
              AND f.unit_price_vnd > 0
              AND NOT p.is_non_product
            """
        )

        def top_pairs(table: str) -> list[tuple[str, str, int]]:
            return con.execute(
                f"""
                SELECT a.stock_code, b.stock_code, count(*) AS pair_invoices
                FROM {table} a
                JOIN {table} b
                  ON a.invoice_id = b.invoice_id AND a.stock_code < b.stock_code
                GROUP BY 1, 2
                ORDER BY pair_invoices DESC, 1, 2
                LIMIT 20
                """
            ).fetchall()

        raw_top_pairs = top_pairs("raw_baskets")
        fact_top_pairs = top_pairs("fact_baskets")
        checks.add(
            "top_20_market_basket_pairs",
            raw_top_pairs == fact_top_pairs,
            {
                "top_5": [
                    {"pair": [a, b], "invoice_count": int(count)}
                    for a, b, count in fact_top_pairs[:5]
                ]
            },
        )

        # --- Calendar metadata -------------------------------------------
        calendar_start, calendar_end = con.execute(
            "SELECT min(calendar_date), max(calendar_date) FROM p_calendar"
        ).fetchone()
        fact_start, fact_end = con.execute(
            "SELECT min(invoice_date), max(invoice_date) FROM p_fact"
        ).fetchone()
        holiday_days = scalar(
            con,
            "SELECT count(*) FROM p_calendar WHERE is_vn_public_holiday",
        )
        tet_days = scalar(
            con, "SELECT count(*) FROM p_calendar WHERE is_tet_period"
        )
        weekend_days = scalar(
            con, "SELECT count(*) FROM p_calendar WHERE is_weekend"
        )
        checks.add(
            "calendar_coverage_and_holidays",
            calendar_start == fact_start
            and calendar_end == fact_end
            and holiday_days == 18
            and tet_days == 30,
            {
                "start": calendar_start.isoformat(),
                "end": calendar_end.isoformat(),
                "vn_public_holiday_days": int(holiday_days),
                "tet_period_days": int(tet_days),
                "weekend_days": int(weekend_days),
            },
        )

        # --- Province metadata distribution ------------------------------
        province_rows = con.execute(
            """
            SELECT count(*) AS customers,
                   count(DISTINCT province) AS provinces,
                   count(*) FILTER (WHERE province IS NULL OR province = '') AS blank
            FROM p_customers
            """
        ).fetchone()
        checks.add(
            "province_metadata_complete",
            int(province_rows[0]) == EXPECTED_CUSTOMERS
            and int(province_rows[2]) == 0
            and 0 < int(province_rows[1]) <= 20,
            {
                "customers": int(province_rows[0]),
                "provinces": int(province_rows[1]),
                "blank": int(province_rows[2]),
            },
        )

        # --- Output metadata ---------------------------------------------
        outputs: dict[str, object] = {}
        for file_name, table in (
            ("fact_invoice_lines.csv.gz", "p_fact"),
            ("dim_products.csv.gz", "p_products"),
            ("dim_customers.csv.gz", "p_customers"),
            ("dim_calendar.csv.gz", "p_calendar"),
        ):
            path = processed / file_name
            outputs[file_name] = {
                "rows": int(scalar(con, f"SELECT count(*) FROM {table}")),
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        manifest["outputs"] = outputs
        manifest["transforms"] = {
            "gbp_to_vnd": GBP_TO_VND,
            "date_shift_days": DATE_SHIFT_DAYS,
            "date_shift_weeks": DATE_SHIFT_DAYS // 7,
            "vietnam_timezone_label": "Asia/Ho_Chi_Minh (stored as naive local timestamp)",
            "stock_code": "trim + upper",
            "description": "collapse whitespace; modal description per stock_code",
            "source_currency": "GBP",
            "target_currency": "VND",
            "non_product_codes": sorted(NON_PRODUCT_CODES),
            "non_product_code_prefixes": list(NON_PRODUCT_CODE_PREFIXES),
        }
        manifest["metrics"] = metrics
        manifest["checks"] = checks.items
        manifest["all_checks_passed"] = not checks.failed
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        print(
            f"Validated {len(checks.items)} checks; failed: {len(checks.failed)}; "
            f"manifest: {manifest_path}"
        )
        for item in checks.failed:
            print(f"FAILED: {item['name']}: {item['detail']}")
        if checks.failed:
            raise SystemExit(1)
    finally:
        con.close()
        if work_db.exists():
            work_db.unlink()
        for suffix in ("-wal", "-tmp"):
            sidecar = Path(str(work_db) + suffix)
            if sidecar.exists():
                sidecar.unlink()


if __name__ == "__main__":
    main()
