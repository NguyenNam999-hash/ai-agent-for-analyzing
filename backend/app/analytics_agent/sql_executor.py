"""Read-only PostgreSQL execution and SQL policy for the analytics agent."""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import psycopg
import sqlglot
from psycopg.rows import dict_row
from sqlglot import exp

from .errors import ToolError

ALLOWED_RELATIONS = frozenset(
    {
        "v_sales_lines",
        "v_invoice_sales_summary",
        "fact_invoice_lines",
        "dim_products",
        "dim_customers",
        "dim_calendar",
        "basket_item_stats",
        "basket_pair_stats",
        "dataset_metadata",
    }
)

PII_COLUMN_NAMES = frozenset(
    {
        "customer_id",
        "customerid",
        "email",
        "e_mail",
        "customer_email",
        "phone",
        "phone_number",
        "mobile",
        "address",
        "customer_name",
        "full_name",
        "ma_khach_hang",
        "id_khach_hang",
        "ten_khach_hang",
        "so_dien_thoai",
        "dia_chi",
        "role",
        "roles",
        "vai_tro",
        "user_id",
        "userid",
        "username",
        "account_id",
        "is_admin",
        "password",
        "password_hash",
        "mat_khau",
        "token",
        "refresh_token",
        "access_token",
    }
)
SENSITIVE_RELATIONS = frozenset(
    {"v_sales_lines", "fact_invoice_lines", "v_invoice_sales_summary", "dim_customers"}
)

DENIED_FUNCTIONS = frozenset(
    {
        "row_to_json",
        "to_json",
        "to_jsonb",
        "array_to_json",
        "json_agg",
        "jsonb_agg",
        "array_agg",
        "string_agg",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_stat_file",
        "pg_ls_logdir",
        "pg_ls_waldir",
        "pg_ls_tmpdir",
        "pg_ls_archive_statusdir",
        "pg_sleep",
        "pg_sleep_for",
        "pg_sleep_until",
        "dblink",
        "dblink_exec",
        "lo_import",
        "lo_export",
        "lo_create",
        "lo_unlink",
        "lo_get",
        "lo_put",
        "lo_open",
        "loread",
        "lowrite",
        "set_config",
        "current_setting",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "pg_reload_conf",
        "pg_rotate_logfile",
        "pg_switch_wal",
        "pg_create_restore_point",
        "pg_start_backup",
        "pg_stop_backup",
        "pg_export_snapshot",
        "pg_advisory_lock",
        "pg_advisory_xact_lock",
        "txid_current",
        "generate_series",
        "query_to_xml",
        "table_to_xml",
        "cursor_to_xml",
        "schema_to_xml",
        "database_to_xml",
        "current_user",
        "session_user",
        "version",
        "current_database",
    }
)

DENIED_TABLE_FUNCTIONS = frozenset(
    {"generate_series", "unnest", "regexp_matches", "json_each", "jsonb_each", "json_array_elements"}
)

def _exp_classes(*names: str) -> tuple[type, ...]:
    return tuple(getattr(exp, name) for name in names if hasattr(exp, name))


_DENIED_ROOT = _exp_classes(
    "Insert",
    "Update",
    "Delete",
    "Merge",
    "Create",
    "Drop",
    "Alter",
    "Command",
    "Copy",
    "Grant",
    "Revoke",
    "Set",
    "Show",
    "Transaction",
    "Commit",
    "Rollback",
    "Explain",
    "Pragma",
    "Use",
)


@dataclass(slots=True)
class QueryResult:
    rows: list[dict[str, Any]]
    columns: list[dict[str, str]]
    row_count: int
    truncated: bool
    elapsed_ms: int
    sql_hash: str


def normalize_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def normalize_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{key: normalize_value(value) for key, value in row.items()} for row in rows]


def sql_hash(sql_text: str) -> str:
    return hashlib.sha256(" ".join(sql_text.split()).encode("utf-8")).hexdigest()


def validate_sql_policy(sql_text: str) -> str:
    """Return a canonical PostgreSQL SELECT statement or raise ToolError."""
    if not isinstance(sql_text, str):
        raise ToolError("SQL_POLICY_VIOLATION", "SQL must be a string.")
    text = sql_text.strip()
    if not text or len(text) > 20_000:
        raise ToolError(
            "SQL_POLICY_VIOLATION",
            "SQL is empty or exceeds 20,000 characters.",
            hint="Submit one focused SELECT query.",
        )
    if "\x00" in text or text.startswith("\\"):
        raise ToolError("SQL_POLICY_VIOLATION", "Unsupported SQL input.")
    try:
        statements = [stmt for stmt in sqlglot.parse(text, read="postgres") if stmt is not None]
    except Exception as exc:
        raise ToolError(
            "SQL_EXECUTION_ERROR",
            "SQL could not be parsed.",
            hint=str(exc)[:200],
        ) from exc
    if len(statements) != 1:
        raise ToolError("SQL_POLICY_VIOLATION", "Exactly one SELECT statement is allowed.")
    root = statements[0]
    if not isinstance(root, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        raise ToolError(
            "SQL_POLICY_VIOLATION",
            "Only SELECT statements are allowed.",
            hint="Use a SELECT over retail_vn views/tables.",
        )
    if isinstance(root, _DENIED_ROOT) or root.find(exp.Into) is not None:
        raise ToolError("SQL_POLICY_VIOLATION", "Statement type is not allowed.")
    if root.find(exp.Lock) is not None:
        raise ToolError("SQL_POLICY_VIOLATION", "Locking clauses are not allowed.")

    denied_root_nodes = _exp_classes(
        "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "Copy",
        "Grant", "Revoke", "Command", "Returning",
    )
    cte_names: set[str] = set()
    for cte in root.find_all(exp.CTE):
        alias = cte.alias
        if alias:
            cte_names.add(alias.lower())
    # Data-modifying CTEs / nested forbidden statements.
    for node in root.walk():
        if isinstance(node, denied_root_nodes):
            raise ToolError("SQL_POLICY_VIOLATION", "Only read-only SELECT queries are allowed.")
        if isinstance(node, exp.Into):
            raise ToolError("SQL_POLICY_VIOLATION", "SELECT INTO is not allowed.")
        if isinstance(node, exp.Lock):
            raise ToolError("SQL_POLICY_VIOLATION", "Locking clauses are not allowed.")
        if isinstance(node, exp.Table):
            if isinstance(node.this, exp.Func):
                raise ToolError("SQL_POLICY_VIOLATION", "Table-valued functions are not allowed.")
            db = (node.db or "").lower()
            catalog = (node.catalog or "").lower()
            name = (node.name or "").lower()
            if catalog or db not in ("", "retail_vn"):
                raise ToolError(
                    "SQL_POLICY_VIOLATION",
                    "Only relations in the retail_vn schema are allowed.",
                )
            if db == "" and name in cte_names:
                continue
            if name not in ALLOWED_RELATIONS:
                raise ToolError(
                    "SQL_POLICY_VIOLATION",
                    f"Relation '{name}' is not in the analytics allowlist.",
                    hint="Use the retail_vn clean-sales views and dimensions.",
                )
        if isinstance(node, exp.Func):
            func_name = node.name.lower() if isinstance(node, exp.Anonymous) else node.sql_name().lower()
            if func_name.startswith("pg_") and func_name not in {"pg_typeof"}:
                raise ToolError("SQL_POLICY_VIOLATION", f"Function '{func_name}' is not allowed.")
            if func_name in DENIED_FUNCTIONS or func_name in DENIED_TABLE_FUNCTIONS:
                raise ToolError("SQL_POLICY_VIOLATION", f"Function '{func_name}' is not allowed.")

    actual_tables = [
        node
        for node in root.find_all(exp.Table)
        if not (node.db == "" and (node.name or "").lower() in cte_names)
    ]
    if not actual_tables:
        raise ToolError(
            "SQL_POLICY_VIOLATION",
            "Query must read at least one allowlisted retail_vn relation.",
        )
    for column in root.find_all(exp.Column):
        column_name = (column.name or "").lower()
        if column_name in PII_COLUMN_NAMES:
            aggregate = column.find_ancestor(exp.AggFunc)
            if aggregate is None or not isinstance(aggregate, exp.Count):
                raise ToolError(
                    "SQL_POLICY_VIOLATION",
                    f"PII/identifier column '{column_name}' may only be used inside count(...).",
                    hint="Return only aggregates such as count(distinct customer_id), never customer ids or raw rows.",
                )
    has_bare_star = any(
        isinstance(expression, exp.Star)
        or (isinstance(expression, exp.Column) and isinstance(expression.this, exp.Star))
        for select in root.find_all(exp.Select)
        for expression in select.expressions
    )
    if has_bare_star and any(
        (node.name or "").lower() in SENSITIVE_RELATIONS for node in actual_tables
    ):
        raise ToolError(
            "SQL_POLICY_VIOLATION",
            "SELECT * over a sensitive relation is not allowed; select aggregate columns explicitly.",
            hint="Use aggregate expressions and avoid returning raw rows or identifiers.",
        )
    canonical = root.sql(dialect="postgres")
    return canonical


class SqlExecutor:
    """Read-only executor; never uses the application write connection."""

    def __init__(
        self,
        dsn: str | None,
        *,
        statement_timeout_ms: int = 5000,
        max_rows: int = 200,
        max_result_bytes: int = 65536,
    ) -> None:
        self.dsn = dsn
        self.statement_timeout_ms = int(statement_timeout_ms)
        self.max_rows = int(max_rows)
        self.max_result_bytes = int(max_result_bytes)

    def _connect_options(self) -> str:
        return (
            f"-c statement_timeout={self.statement_timeout_ms} "
            "-c lock_timeout=1000 -c default_transaction_read_only=on"
        )

    def _connect(self) -> psycopg.Connection:
        if not self.dsn:
            raise ToolError(
                "ANALYTICS_DB_UNAVAILABLE",
                "AGENT_DATABASE_URL is not configured.",
            )
        normalized = self.dsn.replace("postgresql+psycopg://", "postgresql://")
        try:
            return psycopg.connect(
                normalized,
                options=self._connect_options(),
                connect_timeout=5,
                autocommit=True,
                row_factory=dict_row,
            )
        except Exception as exc:
            raise ToolError(
                "ANALYTICS_DB_UNAVAILABLE",
                "The analytics database is unavailable.",
            ) from exc

    def query(
        self,
        sql_text: str,
        params: dict[str, Any] | tuple[Any, ...] | None = None,
        *,
        enforce_policy: bool = False,
        row_cap: int | None = None,
        internal: bool = False,
    ) -> QueryResult:
        started = time.perf_counter()
        if internal:
            cap = int(row_cap) if row_cap is not None else 100_000
        else:
            cap = self.max_rows if row_cap is None else min(int(row_cap), self.max_rows)
        statement = validate_sql_policy(sql_text) if enforce_policy else sql_text.strip().rstrip(";")
        digest = sql_hash(statement)
        if enforce_policy:
            statement = (
                f"SELECT * FROM (\n{statement}\n) AS _agent_query "
                f"LIMIT {self.max_rows + 1}"
            )
        try:
            with self._connect() as conn, conn.cursor() as cur:
                if params is not None:
                    cur.execute(statement, params)
                else:
                    cur.execute(statement)
                columns = []
                seen: set[str] = set()
                for col in cur.description or []:
                    name = col.name
                    if name in seen:
                        raise ToolError(
                            "SQL_DUPLICATE_COLUMNS",
                            f"Duplicate output column name '{name}'.",
                            hint="Alias each selected column with a unique name.",
                        )
                    seen.add(name)
                    if enforce_policy and name.strip().lower() in PII_COLUMN_NAMES:
                        raise ToolError(
                            "SQL_POLICY_VIOLATION",
                            f"Query output column '{name}' is not allowed for PII/identifier data.",
                            hint="Return aggregate aliases such as customer_count, never customer identifiers.",
                        )
                    columns.append({"name": name, "type": str(col.type_code)})
                raw_rows = cur.fetchmany(cap + 1) if cap >= 0 else cur.fetchall()
                truncated = len(raw_rows) > cap
                if truncated:
                    raw_rows = raw_rows[:cap]
                if enforce_policy and self.max_rows:
                    rows = list(raw_rows)
                else:
                    rows = normalize_rows(list(raw_rows))
                # Byte budget for model-facing results (curated tools are
                # also size-checked by the harness when persisting).
                while (
                    not internal
                    and len(rows) > 1
                    and len(json.dumps(rows, ensure_ascii=False, default=str).encode())
                    > self.max_result_bytes
                ):
                    rows = rows[:-1]
                    truncated = True
        except ToolError:
            raise
        except psycopg.Error as exc:
            message = str(exc).strip().splitlines()[0][:300] if str(exc) else "SQL execution failed."
            code = "SQL_TIMEOUT" if "statement timeout" in message.lower() or "canceling statement" in message.lower() else "SQL_EXECUTION_ERROR"
            raise ToolError(code, message) from exc
        elapsed = int((time.perf_counter() - started) * 1000)
        return QueryResult(
            rows=rows,
            columns=columns,
            row_count=len(rows),
            truncated=truncated,
            elapsed_ms=elapsed,
            sql_hash=digest,
        )

    def run_sql(self, sql_text: str, purpose: str = "") -> dict[str, Any]:
        if not isinstance(purpose, str) or not (1 <= len(purpose.strip()) <= 200):
            raise ToolError(
                "TOOL_INVALID_ARGS",
                "purpose must be 1-200 characters.",
            )
        result = self.query(sql_text, enforce_policy=True, row_cap=self.max_rows)
        columns = [{"name": c["name"], "type": c["type"]} for c in result.columns]
        # Policy path rows are dicts from dict_row; model output uses positional arrays.
        rows = [[row.get(c["name"]) for c in columns] for row in result.rows]
        while len(rows) > 1 and len(json.dumps(rows, ensure_ascii=False, default=str).encode()) > self.max_result_bytes:
            rows = rows[:-1]
            result.truncated = True
        rows = [[normalize_value(v) for v in row] for row in rows]
        return {
            "columns": columns,
            "rows": rows,
            "returned_rows": len(rows),
            "row_cap": self.max_rows,
            "truncated": result.truncated,
            "elapsed_ms": result.elapsed_ms,
            "sql_hash": result.sql_hash,
        }
