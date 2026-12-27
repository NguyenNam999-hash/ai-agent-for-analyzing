from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import inspect, select

from app.core.permissions import Role
from app.core.config import get_settings
from app.db.models import AnalyticsEvidence, AnalyticsRun, User
from app.db.models.analytics import AnalyticsRunEvent
from app.db.session import SessionLocal
from app.services import analytics_service


def _run(**overrides):
    values = {
        "id": uuid.uuid4(),
        "created_by": uuid.uuid4(),
        "mode": "question",
        "question": "Which category leads revenue?",
        "language": "en",
        "status": "running",
        "dataset_version": "retail_vn_online_retail_ii@1.0.0",
        "model_provider": "opencode-go",
        "model_id": "deepseek-v4.1-flash",
        "model_variant": "low",
        "prompt_version": "prompt-v1",
        "tools_version": "tools-v1",
        "report_schema_version": "1.0",
    }
    values.update(overrides)
    return AnalyticsRun(**values)


def _user():
    return User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        username=f"u{uuid.uuid4().hex[:12]}",
        password_hash="hash",
        role=Role.MANAGER,
    )


def test_v2_model_columns_and_event_indexes():
    run_columns = {column.name: column for column in AnalyticsRun.__table__.columns}
    for name in (
        "graph_version",
        "agents_version",
        "guardrails_version",
        "current_agent",
        "model_call_count",
        "repair_count",
        "followup_count",
        "quality_verdict",
        "langfuse_trace_id",
    ):
        assert name in run_columns
    assert run_columns["graph_version"].nullable is True
    assert run_columns["current_agent"].nullable is True
    assert run_columns["quality_verdict"].nullable is True
    assert run_columns["langfuse_trace_id"].nullable is True
    assert run_columns["model_call_count"].nullable is False
    assert run_columns["repair_count"].nullable is False
    assert run_columns["followup_count"].nullable is False

    evidence_columns = {column.name: column for column in AnalyticsEvidence.__table__.columns}
    assert evidence_columns["agent_name"].nullable is True
    assert evidence_columns["node_name"].nullable is True

    event_columns = {column.name: column for column in AnalyticsRunEvent.__table__.columns}
    assert {
        "id",
        "run_id",
        "seq",
        "event_type",
        "node_name",
        "agent_name",
        "code",
        "decision",
        "severity",
        "payload",
        "elapsed_ms",
        "created_at",
    } <= set(event_columns)
    index_map = {index.name: tuple(column.name for column in index.columns) for index in AnalyticsRunEvent.__table__.indexes}
    assert index_map["ix_analytics_run_events_run_seq"] == ("run_id", "seq")
    assert index_map["ix_analytics_run_events_event_type_created_at"] == ("event_type", "created_at")


def test_repository_events_are_sequenced_append_only_and_sanitized():
    from app.analytics_agent.repository import (
        append_run_event,
        list_run_events,
        serialize_run_event,
    )

    with SessionLocal() as db:
        user = _user()
        db.add(user)
        db.flush()
        run = _run(created_by=user.id, status="cancelled")
        db.add(run)
        db.commit()
        first = append_run_event(
            db,
            run.id,
            {
                "event_type": "node_started",
                "node_name": "data_analyst",
                "agent_name": "data_analyst",
                "payload": {"step": 1},
            },
        )
        second = append_run_event(
            db,
            run.id,
            {
                "event_type": "guardrail_decision",
                "node_name": "data_analyst",
                "agent_name": "data_analyst",
                "code": "SQL_POLICY_VIOLATION",
                "decision": "repair",
                "severity": "error",
                "elapsed_ms": 4,
                "payload": {
                    "boundary": "tool_pre",
                    "prompt": "hidden prompt text",
                    "reasoning_content": "secret chain of thought",
                    "dsn": "postgresql://user:password@localhost:5432/app",
                    "note": "Authorization: Bearer sk-abcdefghijklmnop",
                },
            },
        )
        db.commit()
        assert first.seq == 1
        assert second.seq == 2
        assert second.payload.get("prompt") is None
        assert second.payload.get("reasoning_content") is None
        assert "postgresql://" not in str(second.payload)
        assert "sk-abcdefghijklmnop" not in str(second.payload)
        assert "secret chain of thought" not in str(second.payload)

        rows, total = list_run_events(db, run.id, limit=1, offset=0)
        assert total == 2
        assert len(rows) == 1
        assert rows[0].seq == 2
        for index in range(3, 6):
            append_run_event(
                db,
                run.id,
                {
                    "event_type": "node_completed",
                    "node_name": "data_analyst",
                    "agent_name": "data_analyst",
                    "payload": {"step": index},
                },
            )
        db.commit()
        recent, total = list_run_events(db, run.id, limit=2, offset=0)
        assert total == 5
        assert [row.seq for row in recent] == [4, 5]
        serialized = serialize_run_event(second)
        assert serialized["seq"] == 2
        assert serialized["event_type"] == "guardrail_decision"
        assert serialized["created_at"].endswith("Z")
        assert "prompt" not in serialized["payload"]
        assert "reasoning_content" not in serialized["payload"]


def test_create_run_sets_v2_versions_and_new_defaults(monkeypatch):
    settings = get_settings().model_copy(
        update={
            "agent_enabled": True,
            "llm_api_key": "test-key",
            "agent_database_url": "postgresql://retail_agent_ro:test@localhost:5432/app_db",
            "agent_max_active_runs_per_user": 5,
            "agent_orchestrator": "langgraph_multi_agent",
            "agent_graph_version": "graph-v2",
            "agent_agents_version": "agents-v2",
            "agent_guardrails_version": "guardrails-v2",
            "agent_prompt_version": "prompt-v2",
        }
    )
    monkeypatch.setattr(analytics_service, "get_settings", lambda: settings)
    monkeypatch.setattr(
        analytics_service,
        "check_dataset_ready",
        lambda settings=None: {"dataset_version": "retail_vn_online_retail_ii@1.0.0"},
    )
    with SessionLocal() as db:
        user = _user()
        db.add(user)
        db.commit()
        run = analytics_service.create_run(
            db,
            user,
            mode="question",
            question="Which category leads revenue?",
            language="en",
        )
        assert run.graph_version == "graph-v2"
        assert run.agents_version == "agents-v2"
        assert run.guardrails_version == "guardrails-v2"
        assert run.prompt_version == "prompt-v2"
        assert run.current_agent is None
        assert run.model_call_count == 0
        assert run.repair_count == 0
        assert run.followup_count == 0
        assert run.quality_verdict is None
        assert run.langfuse_trace_id is None


def test_evidence_persists_provenance_and_serializes_it(monkeypatch):
    with SessionLocal() as db:
        user = _user()
        db.add(user)
        db.flush()
        run = _run(created_by=user.id, status="running")
        db.add(run)
        db.commit()
        run_id = str(run.id)
        analytics_service._persist_evidence(
            run_id,
            {
                "id": "ev_0001",
                "seq": 1,
                "tool_name": "product_preferences",
                "arguments": {},
                "status": "ok",
                "payload": {"ok": True, "evidence_id": "ev_0001", "data": {}},
                "row_count": 1,
                "truncated": False,
                "elapsed_ms": 2,
                "agent_name": "data_analyst",
                "node_name": "data_analyst",
            },
        )
        row = analytics_service.get_evidence(db, run.id, "ev_0001")
        assert row.agent_name == "data_analyst"
        assert row.node_name == "data_analyst"
        meta = analytics_service.serialize_evidence_meta(row)
        detail = analytics_service.serialize_evidence_detail(row)
        assert meta["agent_name"] == "data_analyst"
        assert meta["node_name"] == "data_analyst"
        assert detail["agent_name"] == "data_analyst"
        assert detail["node_name"] == "data_analyst"


def test_v2_fields_round_trip_and_v1_rows_keep_null_defaults():
    with SessionLocal() as db:
        user = _user()
        db.add(user)
        db.flush()
        v1 = _run(created_by=user.id, status="completed")
        db.add(v1)
        db.commit()
        assert v1.current_agent is None
        assert v1.model_call_count == 0
        assert v1.repair_count == 0
        assert v1.followup_count == 0
        assert v1.quality_verdict is None
        assert v1.langfuse_trace_id is None

        v2 = _run(
            created_by=user.id,
            status="completed",
            graph_version="graph-v2",
            agents_version="agents-v2",
            guardrails_version="guardrails-v2",
            current_agent="finalize",
            model_call_count=7,
            repair_count=1,
            followup_count=2,
            quality_verdict="pass",
            langfuse_trace_id="trace-123",
        )
        db.add(v2)
        db.commit()
        loaded = db.scalar(select(AnalyticsRun).where(AnalyticsRun.id == v2.id))
        assert loaded is not None
        assert loaded.graph_version == "graph-v2"
        assert loaded.current_agent == "finalize"
        assert loaded.model_call_count == 7
        assert loaded.quality_verdict == "pass"
        assert loaded.langfuse_trace_id == "trace-123"


def test_migration_upgrade_downgrade_preserves_v1_rows(tmp_path):
    backend_dir = Path(__file__).resolve().parents[2]
    db_path = tmp_path / "migration.db"
    env = os.environ.copy()
    env.update(
        {
            "APP_ENV": "test",
            "SECRET_KEY": "test-only-secret-key-0123456789abcdefghijklmnopqrstuvwxyz",
            "DATABASE_URL": f"sqlite+pysqlite:///{db_path}",
            "FRONTEND_ORIGINS": "http://localhost:5173",
        }
    )

    def alembic(*args: str) -> None:
        result = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=backend_dir,
            env=env,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stdout + result.stderr

    alembic("upgrade", "0002_analytics_agent")
    user_uuid = uuid.uuid4()
    run_uuid = uuid.uuid4()
    con = sqlite3.connect(db_path)
    con.execute(
        "INSERT INTO users (id, email, username, password_hash, role, is_active, token_version, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (user_uuid.hex, "legacy@example.com", "legacy", "hash", "manager", 1, 0),
    )
    # SQLAlchemy Uuid on SQLite stores 32-char hex.
    con.execute(
        "INSERT INTO analytics_runs (id, created_by, mode, question, language, status, dataset_version, "
        "model_provider, model_id, model_variant, prompt_version, tools_version, report_schema_version, "
        "step_count, tool_call_count, input_tokens, cached_input_tokens, output_tokens, cost_usd, "
        "error_code, error_message, report_json, rendered_json, report_markdown, created_at, started_at, finished_at) "
        "VALUES (?, ?, 'question', 'Old report', 'en', 'completed', 'retail_vn_online_retail_ii@1.0.0', "
        "'opencode-go', 'deepseek-v4.1-flash', 'low', 'prompt-v1', 'tools-v1', '1.0', 1, 0, 10, 0, 5, 0, "
        "NULL, NULL, NULL, NULL, '# Old report', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (run_uuid.hex, user_uuid.hex),
    )
    con.commit()
    con.close()

    alembic("upgrade", "head")
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    columns = {row["name"] for row in con.execute("PRAGMA table_info(analytics_runs)")}
    assert {
        "graph_version",
        "agents_version",
        "guardrails_version",
        "current_agent",
        "model_call_count",
        "repair_count",
        "followup_count",
        "quality_verdict",
        "langfuse_trace_id",
    } <= columns
    evidence_columns = {row["name"] for row in con.execute("PRAGMA table_info(analytics_evidence)")}
    assert {"agent_name", "node_name"} <= evidence_columns
    tables = {row["name"] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "analytics_run_events" in tables
    indexes = {row["name"] for row in con.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert {"ix_analytics_run_events_run_seq", "ix_analytics_run_events_event_type_created_at"} <= indexes
    legacy = con.execute(
        "SELECT question, status, graph_version, model_call_count FROM analytics_runs WHERE id=?",
        (run_uuid.hex,),
    ).fetchone()
    assert dict(legacy) == {
        "question": "Old report",
        "status": "completed",
        "graph_version": None,
        "model_call_count": 0,
    }
    con.close()

    alembic("downgrade", "0002_analytics_agent")
    con = sqlite3.connect(db_path)
    columns = {row[1] for row in con.execute("PRAGMA table_info(analytics_runs)")}
    assert "graph_version" not in columns
    tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "analytics_run_events" not in tables
    legacy = con.execute("SELECT question, status FROM analytics_runs WHERE id=?", (run_uuid.hex,)).fetchone()
    assert legacy == ("Old report", "completed")
    con.close()
