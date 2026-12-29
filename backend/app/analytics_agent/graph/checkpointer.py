"""LangGraph checkpointer adapter, schema setup and checkpoint retention."""

from __future__ import annotations

import re
import threading
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

CHECKPOINTER_ERROR = "CHECKPOINTER_ERROR"
_SCHEMA_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_SETUP_ADVISORY_LOCK_KEY = 727401337
_SETUP_LOCK = threading.Lock()


class CheckpointerError(Exception):
    def __init__(self, code: str = CHECKPOINTER_ERROR, message: str = "Checkpointer operation failed.") -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _validate_schema(schema: str) -> str:
    if not isinstance(schema, str) or not _SCHEMA_RE.match(schema):
        raise CheckpointerError(CHECKPOINTER_ERROR, "Invalid checkpointer schema name.")
    return schema


def _normalize_dsn(dsn: str) -> str:
    if not isinstance(dsn, str) or not dsn.strip():
        raise CheckpointerError(CHECKPOINTER_ERROR, "Checkpointer database DSN is not configured.")
    value = dsn.strip()
    if value.startswith("postgresql+psycopg://"):
        return value.replace("postgresql+psycopg://", "postgresql://", 1)
    if not value.startswith(("postgresql://", "postgres://")):
        raise CheckpointerError(CHECKPOINTER_ERROR, "Checkpointer requires a PostgreSQL DSN.")
    return value


def _setting(settings: Any, name: str, default: Any = None) -> Any:
    if settings is None:
        return default
    if isinstance(settings, Mapping):
        return settings.get(name, default)
    return getattr(settings, name, default)


def _acquire_setup_lock(conn: Any) -> bool:
    cur = conn.execute("SELECT pg_advisory_lock(%s)", (_SETUP_ADVISORY_LOCK_KEY,))
    try:
        cur.fetchone()
    except Exception:
        pass
    return True


def _release_setup_lock(conn: Any, locked: bool) -> None:
    if not locked:
        return
    try:
        cur = conn.execute("SELECT pg_advisory_unlock(%s)", (_SETUP_ADVISORY_LOCK_KEY,))
        cur.fetchone()
    except Exception:
        pass


def _ensure_schema_on_connection(conn: Any, schema: str) -> None:
    conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')


def ensure_agent_runtime_schema(
    dsn: str | None = None,
    *,
    schema: str = "agent_runtime",
    connection: Any | None = None,
) -> None:
    schema = _validate_schema(schema)
    with _SETUP_LOCK:
        return _ensure_agent_runtime_schema_locked(dsn, schema=schema, connection=connection)


def _ensure_agent_runtime_schema_locked(
    dsn: str | None,
    *,
    schema: str,
    connection: Any | None,
) -> None:
    created = None
    locked = False
    try:
        if connection is not None:
            conn = connection
        else:
            if dsn is None:
                raise CheckpointerError(CHECKPOINTER_ERROR, "Checkpointer database DSN is not configured.")
            import psycopg

            conn = psycopg.connect(
                _normalize_dsn(dsn),
                autocommit=True,
                connect_timeout=3,
            )
            created = conn
        locked = _acquire_setup_lock(conn)
        _ensure_schema_on_connection(conn, schema)
    except CheckpointerError:
        raise
    except Exception as exc:
        raise CheckpointerError(CHECKPOINTER_ERROR, "Could not ensure agent_runtime schema.") from exc
    finally:
        if locked:
            _release_setup_lock(conn, locked)
        if created is not None:
            try:
                created.close()
            except Exception:
                pass


def build_checkpointer(
    settings: Any,
    *,
    schema: str = "agent_runtime",
    dsn: str | None = None,
    connection: Any | None = None,
) -> Any:
    mode = _setting(settings, "agent_checkpointer", "postgres") or "postgres"
    if mode == "memory":
        from langgraph.checkpoint.memory import InMemorySaver

        return InMemorySaver()
    if mode != "postgres":
        raise CheckpointerError(CHECKPOINTER_ERROR, "Unsupported checkpointer mode.")
    schema = _validate_schema(schema)
    raw_dsn = dsn or _setting(settings, "database_url", None)
    with _SETUP_LOCK:
        return _build_postgres_checkpointer_locked(
            raw_dsn,
            schema=schema,
            connection=connection,
        )


def _build_postgres_checkpointer_locked(
    raw_dsn: str | None,
    *,
    schema: str,
    connection: Any | None,
) -> Any:
    created = None
    locked = False
    try:
        if connection is not None:
            conn = connection
        else:
            if raw_dsn is None:
                raise CheckpointerError(CHECKPOINTER_ERROR, "Checkpointer database DSN is not configured.")
            normalized = _normalize_dsn(raw_dsn)
            import psycopg

            conn = psycopg.connect(
                normalized,
                autocommit=True,
                connect_timeout=3,
            )
            created = conn
        locked = _acquire_setup_lock(conn)
        _ensure_schema_on_connection(conn, schema)
        conn.execute(f'SET search_path TO "{schema}", public')
        from langgraph.checkpoint.postgres import PostgresSaver

        saver = PostgresSaver(conn)
        saver.setup()
        _release_setup_lock(conn, locked)
        locked = False
        return saver
    except CheckpointerError:
        if created is not None:
            try:
                created.close()
            except Exception:
                pass
        raise
    except Exception as exc:
        if created is not None:
            try:
                created.close()
            except Exception:
                pass
        raise CheckpointerError(CHECKPOINTER_ERROR, "Could not initialize checkpointer.") from exc
    finally:
        if locked:
            _release_setup_lock(conn, locked)

def prune_checkpoints(
    days: int | float,
    *,
    dsn: str | None = None,
    schema: str = "agent_runtime",
    connection: Any | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
) -> int:
    schema = _validate_schema(schema)
    try:
        days_value = float(days)
    except (TypeError, ValueError) as exc:
        raise CheckpointerError(CHECKPOINTER_ERROR, "Retention days must be a number.") from exc
    if days_value < 0:
        raise CheckpointerError(CHECKPOINTER_ERROR, "Retention days must be non-negative.")
    current = now or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    cutoff = current - timedelta(days=days_value)
    created = None
    try:
        if connection is not None:
            conn = connection
        else:
            if dsn is None:
                raise CheckpointerError(CHECKPOINTER_ERROR, "Checkpointer database DSN is not configured.")
            import psycopg

            conn = psycopg.connect(
                _normalize_dsn(dsn),
                autocommit=True,
                connect_timeout=3,
            )
            created = conn
        rows = conn.execute(
            f'SELECT DISTINCT thread_id FROM "{schema}".checkpoints '
            "GROUP BY thread_id "
            "HAVING max((checkpoint->>'ts')::timestamptz) < %s",
            (cutoff,),
        ).fetchall()
        thread_ids = [row[0] for row in rows]
        if dry_run:
            return len(thread_ids)
        if thread_ids:
            for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                conn.execute(
                    f'DELETE FROM "{schema}".{table} WHERE thread_id = ANY(%s)',
                    (thread_ids,),
                )
            if not getattr(conn, "autocommit", False):
                conn.commit()
        return len(thread_ids)
    except CheckpointerError:
        raise
    except Exception as exc:
        raise CheckpointerError(CHECKPOINTER_ERROR, "Could not prune checkpoints.") from exc
    finally:
        if created is not None:
            try:
                created.close()
            except Exception:
                pass
