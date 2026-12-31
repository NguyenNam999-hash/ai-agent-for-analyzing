from app.analytics_agent.errors import ToolError
from app.analytics_agent.sql_executor import SqlExecutor, validate_sql_policy


def _reject(sql: str) -> ToolError:
    try:
        validate_sql_policy(sql)
    except ToolError as exc:
        assert exc.code in {"SQL_POLICY_VIOLATION", "SQL_EXECUTION_ERROR"}
        return exc
    raise AssertionError(f"Expected SQL policy rejection for: {sql}")


def test_allowed_selects_and_ctes():
    assert "v_sales_lines" in validate_sql_policy("SELECT count(*) FROM retail_vn.v_sales_lines")
    assert validate_sql_policy("WITH x AS (SELECT * FROM retail_vn.dim_products) SELECT * FROM x")
    assert validate_sql_policy("SELECT stock_code FROM dim_products UNION ALL SELECT stock_code FROM basket_item_stats")


def test_rejects_writes_and_multiple_statements():
    for sql in [
        "SELECT 1; DROP TABLE retail_vn.dim_products",
        "DELETE FROM retail_vn.dim_products",
        "UPDATE retail_vn.dim_products SET description = 'x'",
        "INSERT INTO retail_vn.dim_products VALUES ('x','x','x','x',false,false)",
        "CREATE TABLE retail_vn.x (id int)",
        "COPY retail_vn.dim_products TO '/tmp/x'",
        "SET search_path TO public; SELECT * FROM users",
        "WITH d AS (DELETE FROM retail_vn.dim_products RETURNING *) SELECT * FROM d",
        "SELECT * FROM retail_vn.v_sales_lines FOR UPDATE",
        "SELECT * INTO retail_vn.tmp_x FROM retail_vn.dim_products",
    ]:
        _reject(sql)


def test_rejects_pii_and_row_dump_sql():
    for sql in [
        "SELECT customer_id FROM retail_vn.v_sales_lines",
        "SELECT customer_id, count(*) FROM retail_vn.v_sales_lines GROUP BY customer_id",
        "SELECT customer_id AS x FROM retail_vn.v_sales_lines LIMIT 10",
        "SELECT min(customer_id) FROM retail_vn.v_sales_lines",
        "SELECT array_agg(customer_id) FROM retail_vn.v_sales_lines",
        "SELECT * FROM retail_vn.v_sales_lines LIMIT 20",
        "SELECT * FROM retail_vn.dim_customers",
        "SELECT row_to_json(v) FROM retail_vn.v_sales_lines v LIMIT 1",
        "SELECT email FROM retail_vn.v_sales_lines",
        "SELECT role FROM retail_vn.v_sales_lines",
        "SELECT user_id, username, password_hash FROM retail_vn.v_sales_lines",
        "SELECT * FROM retail_vn.v_sales_lines WHERE is_admin",
    ]:
        _reject(sql)
    allowed = validate_sql_policy(
        "SELECT count(DISTINCT customer_id) AS customer_count FROM retail_vn.v_sales_lines"
    )
    assert "customer_count" in allowed


def test_rejects_other_schemas_and_dangerous_functions():
    for sql in [
        "SELECT * FROM public.users",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM pg_catalog.pg_tables",
        "SELECT * FROM retail_vn.v_sales_lines, pg_catalog.pg_user",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT pg_sleep(10) FROM retail_vn.dim_products",
        "SELECT dblink('host=x', 'select 1')",
        "SELECT current_setting('data_directory')",
        "SELECT * FROM generate_series(1, 1000000)",
        "SELECT 1",
    ]:
        _reject(sql)


def test_executor_returns_capped_rows_and_blocks_writes():
    import os

    dsn = os.environ.get("TEST_AGENT_DATABASE_URL") or None
    if not dsn:
        # Fall back to the configured development read-only role if present.
        try:
            from app.core.config import get_settings

            dsn = get_settings().agent_database_url
        except Exception:
            dsn = None
    if not dsn:
        return
    executor = SqlExecutor(dsn, max_rows=5, max_result_bytes=10_000)
    try:
        result = executor.query("SELECT stock_code FROM retail_vn.dim_products ORDER BY stock_code", enforce_policy=True)
    except ToolError as exc:
        if exc.code == "ANALYTICS_DB_UNAVAILABLE":
            return
        raise
    assert result.row_count == 5
    assert result.truncated is True
    try:
        executor.run_sql("DELETE FROM retail_vn.dim_products", purpose="test")
    except ToolError as exc:
        assert exc.code == "SQL_POLICY_VIOLATION"
    else:
        raise AssertionError("DELETE was accepted")
