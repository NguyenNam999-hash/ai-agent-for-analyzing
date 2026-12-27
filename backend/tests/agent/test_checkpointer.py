import operator
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated, TypedDict

import pytest

from app.analytics_agent.graph import (
    CheckpointerError,
    build_checkpointer,
    ensure_agent_runtime_schema,
    prune_checkpoints,
)


def _postgres_dsn():
    for key in ("TEST_CHECKPOINTER_DATABASE_URL",):
        value = os.environ.get(key)
        if value and value.startswith("postgresql"):
            return value
    test_db = os.environ.get("TEST_DATABASE_URL")
    if test_db and test_db.startswith("postgresql"):
        return test_db.replace("postgresql+psycopg://", "postgresql://")
    env_file = Path(__file__).resolve().parents[2] / ".env"
    if not env_file.exists():
        return None
    for line in env_file.read_text().splitlines():
        if line.strip().startswith("DATABASE_URL="):
            value = line.split("=", 1)[1].strip().strip('"').strip("'")
            if value.startswith("postgresql"):
                return value.replace("postgresql+psycopg://", "postgresql://")
    return None


class _State(TypedDict, total=False):
    x: int
    events: Annotated[list[str], operator.add]


def _build_graph(checkpointer):
    from langgraph.graph import END, START, StateGraph

    def inc(state: _State) -> dict:
        return {"x": state.get("x", 0) + 1, "events": ["inc"]}

    builder = StateGraph(_State)
    builder.add_node("inc", inc)
    builder.add_edge(START, "inc")
    builder.add_edge("inc", END)
    return builder.compile(checkpointer=checkpointer)


def test_build_memory_checkpointer():
    from langgraph.checkpoint.memory import InMemorySaver

    settings = SimpleNamespace(agent_checkpointer="memory")
    saver = build_checkpointer(settings)
    assert isinstance(saver, InMemorySaver)
    graph = _build_graph(saver)
    config = {"configurable": {"thread_id": "memory-thread"}}
    assert graph.invoke({"x": 0, "events": []}, config)["x"] == 1
    assert graph.get_state(config).values["x"] == 1


def test_schema_and_mode_errors_are_sanitized():
    with pytest.raises(CheckpointerError) as exc:
        ensure_agent_runtime_schema(
            "postgresql://user:secret@127.0.0.1:9/db",
            schema="bad; DROP SCHEMA public",
        )
    assert exc.value.code == "CHECKPOINTER_ERROR"
    assert "secret" not in str(exc.value).lower()
    assert "postgresql://" not in str(exc.value)

    with pytest.raises(CheckpointerError) as exc:
        build_checkpointer(SimpleNamespace(agent_checkpointer="weird"))
    assert exc.value.code == "CHECKPOINTER_ERROR"

    with pytest.raises(CheckpointerError) as exc:
        build_checkpointer(
            SimpleNamespace(
                agent_checkpointer="postgres",
                database_url="postgresql://user:secret@127.0.0.1:9/db",
            ),
            schema="phase2_never_exists",
        )
    assert exc.value.code == "CHECKPOINTER_ERROR"
    assert "secret" not in str(exc.value).lower()
    assert "postgresql://" not in str(exc.value)

    with pytest.raises(CheckpointerError) as exc:
        prune_checkpoints(
            -1,
            dsn="postgresql://user:secret@127.0.0.1:9/db",
            schema="phase2_never_exists",
        )
    assert exc.value.code == "CHECKPOINTER_ERROR"

    with pytest.raises(CheckpointerError) as exc:
        prune_checkpoints(
            1,
            dsn="postgresql://user:secret@127.0.0.1:9/db",
            schema="phase2_never_exists",
        )
    assert exc.value.code == "CHECKPOINTER_ERROR"
    assert "secret" not in str(exc.value).lower()
    assert "postgresql://" not in str(exc.value)


def test_postgres_checkpointer_persistence_and_retention():
    dsn = _postgres_dsn()
    if not dsn:
        pytest.skip("No Postgres DATABASE_URL configured for checkpointer spike test")
    import psycopg

    schema = "phase2_test_" + uuid.uuid4().hex[:10]
    admin = None
    saver = None
    try:
        try:
            admin = psycopg.connect(dsn, autocommit=True, connect_timeout=2)
        except Exception:
            pytest.skip("Postgres unavailable for checkpointer test")
        ensure_agent_runtime_schema(dsn, schema=schema)
        settings = SimpleNamespace(agent_checkpointer="postgres", database_url=dsn)
        saver = build_checkpointer(settings, schema=schema)
        graph = _build_graph(saver)
        config = {"configurable": {"thread_id": "phase2-thread"}}
        result = graph.invoke({"x": 1, "events": []}, config)
        assert result["x"] == 2
        state = graph.get_state(config)
        assert state.values["x"] == 2

        tables = {
            row[0]
            for row in admin.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema=%s",
                (schema,),
            ).fetchall()
        }
        assert {"checkpoints", "checkpoint_blobs", "checkpoint_writes"} <= tables

        # Fresh checkpoints are kept by normal retention.
        assert prune_checkpoints(30, dsn=dsn, schema=schema) == 0
        count = admin.execute(f'SELECT count(*) FROM "{schema}".checkpoints').fetchone()[0]
        assert count >= 1

        # With a future "now", all threads are old and removed.
        removed = prune_checkpoints(
            0,
            dsn=dsn,
            schema=schema,
            now=datetime.now(UTC) + timedelta(days=1),
        )
        assert removed == 1
        for table in ("checkpoints", "checkpoint_writes", "checkpoint_blobs"):
            remaining = admin.execute(f'SELECT count(*) FROM "{schema}".{table}').fetchone()[0]
            assert remaining == 0
    finally:
        if saver is not None:
            try:
                saver.conn.close()
            except Exception:
                pass
        if admin is not None:
            admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            admin.close()
