from __future__ import annotations

import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.analytics_agent.contracts import GOAL_KEYS
from app.analytics_agent.gateway import GatewayError, GatewayToolCall, ModelResponse, TokenUsage
from app.analytics_agent.observability import NoopTracer, TraceContext
from app.analytics_agent.repository import prune_run_events
from app.core.config import get_settings
from app.core.permissions import Role
from app.db.models import AnalyticsEvidence, AnalyticsRun, AnalyticsRunEvent, User
from app.db.session import SessionLocal
from app.services import analytics_service
from tests.agent.fakes.fake_gateway import FakeGateway

DATASET = "retail_vn_online_retail_ii@1.0.0"


def _user():
    return User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        username=f"u{uuid.uuid4().hex[:12]}",
        password_hash="hash",
        role=Role.MANAGER,
    )


def _run(*, created_by, status="running", question="Which category leads revenue?"):
    return AnalyticsRun(
        id=uuid.uuid4(),
        created_by=created_by,
        mode="question",
        question=question,
        language="en",
        status=status,
        dataset_version=DATASET,
        model_provider="opencode-go",
        model_id="deepseek-v4.1-flash",
        model_variant="low",
        prompt_version="prompt-v2.4",
        tools_version="tools-v1",
        report_schema_version="1.0",
    )


def _settings(**overrides):
    settings = get_settings().model_copy(
        update={
            "agent_enabled": True,
            "llm_api_key": "sk-supersecret123456",
            "database_url": "postgresql+psycopg://app_user:supersecretpw@localhost:5432/app_db",
            "agent_database_url": "postgresql://retail_agent_ro:supersecretpw@localhost:5432/app_db",
            "agent_orchestrator": "langgraph_multi_agent",
            "agent_checkpointer": "memory",
            "agent_max_active_runs_per_user": 10,
            "agent_max_runs_per_hour_per_user": 100,
            "agent_max_concurrent_runs": 2,
            "agent_max_steps": 24,
            **overrides,
        }
    )
    return settings


class FakeTools:
    def __init__(self):
        self.calls = []

    def dispatch(self, name, args):
        self.calls.append((name, args))
        return {"value": 42, "label": "answer"}

    def scope(self):
        return {
            "dataset_version": DATASET,
            "as_of_date": "2022-12-10",
            "date_from": "2020-12-01",
            "date_to": "2022-12-09",
            "currency": "VND",
        }


def _response(*, content="", parsed_output=None, tool_calls=None, finish_reason="stop", cost=0.001):
    return ModelResponse(
        content=content,
        parsed_output=parsed_output,
        tool_calls=list(tool_calls or []),
        finish_reason=finish_reason,
        usage=TokenUsage(input_tokens=10, cached_input_tokens=2, output_tokens=5, cost_usd=cost),
    )


def _call(call_id, name, args):
    return GatewayToolCall(id=call_id, name=name, arguments_raw=__import__("json").dumps(args))


def _finding():
    return {"text": "The value is 42.", "claims": [{"evidence_id": "ev_0001", "path": "/data/value"}]}


def _goal(status="ok"):
    if status == "not_requested":
        return {"status": status, "summary": "", "findings": [], "tables": [], "charts": [], "limitations": []}
    return {
        "status": status,
        "summary": "Qualitative summary.",
        "findings": [_finding()],
        "tables": [],
        "charts": [],
        "limitations": [],
    }


def _analysis_full():
    goal_evidence = {key: [f"ev_{index:04d}"] for index, key in enumerate(GOAL_KEYS, start=1)}
    return {
        "schema_version": "1.0",
        "goal_status": {key: "ok" for key in GOAL_KEYS},
        "goal_evidence": goal_evidence,
        "used_evidence_ids": [eid for ids in goal_evidence.values() for eid in ids],
        "unavailable_reasons": {},
        "followup_requests": [],
    }


def _insight_full():
    return {
        "schema_version": "1.0",
        "goal_insights": {key: _goal() for key in GOAL_KEYS},
        "executive_summary": [_finding()],
        "methodology_notes": [],
        "limitations": ["This is a synthetic benchmark, not real Vietnamese consumer data."],
        "needs_more_evidence": [],
    }


def _report_full():
    return {
        "schema_version": "1.0",
        "mode": "full",
        "language": "en",
        "dataset_version": DATASET,
        "as_of_date": "2022-12-10",
        "executive_summary": [_finding()],
        "goals": {key: _goal() for key in GOAL_KEYS},
        "methodology_notes": [],
        "limitations": ["This is a synthetic benchmark, not real Vietnamese consumer data."],
    }


def _full_responses():
    tool_names = [
        "product_preferences",
        "seasonal_profile",
        "customer_segments",
        "purchase_trends",
        "detect_anomalies",
        "market_basket",
    ]
    return [
        _response(
            tool_calls=[_call(f"c{idx}", name, {}) for idx, name in enumerate(tool_names, start=1)],
            finish_reason="tool_calls",
        ),
        _response(tool_calls=[_call("cf", "complete_analysis", _analysis_full())]),
        _response(content=__import__("json").dumps(_insight_full())),
        _response(content=__import__("json").dumps(_report_full())),
        _response(
            content=__import__("json").dumps(
                {
                    "schema_version": "1.0",
                    "verdict": "pass",
                    "score": 92,
                    "summary": "Good.",
                    "issues": [],
                }
            )
        ),
    ]


def _patch_service(monkeypatch, settings, **overrides):
    monkeypatch.setattr(analytics_service, "get_settings", lambda: settings)
    monkeypatch.setattr(
        analytics_service,
        "check_dataset_ready",
        lambda settings=None: {"dataset_version": DATASET},
    )
    for name, value in overrides.items():
        monkeypatch.setattr(analytics_service, name, value, raising=False)


def _create_run(mode="full", question=None, language="en"):
    with SessionLocal() as db:
        user = _user()
        db.add(user)
        db.commit()
        run = analytics_service.create_run(
            db,
            user,
            mode=mode,
            question=question,
            language=language,
        )
        return run.id, user.id


class FakeServiceTracer(NoopTracer):
    def __init__(self, *, trace_id="trace-123", finish_raises=False, flush_raises=False):
        self.trace_id = trace_id
        self.finish_raises = finish_raises
        self.flush_raises = flush_raises
        self.started = 0
        self.finished = 0
        self.flushes = 0
        self.generations = []
        self.tools = []
        self.guardrails = []
        self.scores = []

    def start_run(self, *, run_id, user_id=None, metadata=None, tags=None):
        self.started += 1
        return TraceContext(run_id=run_id, user_id=user_id, trace_id=self.trace_id, enabled=True)

    def finish_run(self, ctx, *, status=None, error_code=None, metadata=None):
        self.finished += 1
        if self.finish_raises:
            raise RuntimeError("trace finish failed")

    def flush(self):
        self.flushes += 1
        if self.flush_raises:
            raise RuntimeError("trace flush failed")

    def record_generation(self, ctx, name, **kwargs):
        self.generations.append({"ctx": ctx, "name": name, "kwargs": kwargs})

    def record_tool(self, ctx, name, **kwargs):
        self.tools.append({"ctx": ctx, "name": name, "kwargs": kwargs})

    def record_guardrail(self, ctx, name, **kwargs):
        self.guardrails.append({"ctx": ctx, "name": name, "kwargs": kwargs})

    def record_score(self, ctx, name, **kwargs):
        self.scores.append({"ctx": ctx, "name": name, "kwargs": kwargs})


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class _FakeConnection:
    def __init__(self, thread_ids):
        self.thread_ids = thread_ids
        self.calls = []
        self.autocommit = True

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        if "SELECT DISTINCT" in sql:
            return _FakeResult([(thread_id,) for thread_id in self.thread_ids])
        return _FakeResult([])


def test_retention_settings_defaults():
    settings = get_settings()
    assert settings.agent_checkpoint_retention_days == 14
    assert settings.agent_event_retention_days == 90


def test_prune_run_events_retention_dry_run_and_terminal_only():
    now = datetime.now(UTC)
    with SessionLocal() as db:
        user = _user()
        db.add(user)
        db.flush()
        terminal = _run(created_by=user.id, status="completed")
        active = _run(created_by=user.id, status="running")
        failed = _run(created_by=user.id, status="failed")
        db.add_all([terminal, active, failed])
        db.flush()
        rows = [
            AnalyticsRunEvent(
                id=uuid.uuid4(),
                run_id=terminal.id,
                seq=1,
                event_type="node_completed",
                payload={},
                created_at=now - timedelta(days=100),
            ),
            AnalyticsRunEvent(
                id=uuid.uuid4(),
                run_id=terminal.id,
                seq=2,
                event_type="node_completed",
                payload={},
                created_at=now - timedelta(days=10),
            ),
            AnalyticsRunEvent(
                id=uuid.uuid4(),
                run_id=active.id,
                seq=1,
                event_type="node_started",
                payload={},
                created_at=now - timedelta(days=120),
            ),
            AnalyticsRunEvent(
                id=uuid.uuid4(),
                run_id=failed.id,
                seq=1,
                event_type="error",
                payload={},
                created_at=now - timedelta(days=95),
            ),
        ]
        db.add_all(rows)
        db.commit()

        dry = prune_run_events(db, older_than_days=90, now=now, dry_run=True)
        db.commit()
        assert dry == 2
        assert db.scalar(select(func.count()).select_from(AnalyticsRunEvent)) == 4

        deleted = prune_run_events(db, older_than_days=90, now=now)
        db.commit()
        assert deleted == 2
        assert db.scalar(select(func.count()).select_from(AnalyticsRunEvent)) == 2
        remaining = {
            (row.run_id, row.seq)
            for row in db.scalars(select(AnalyticsRunEvent)).all()
        }
        assert remaining == {(terminal.id, 2), (active.id, 1)}

        with pytest.raises(ValueError):
            prune_run_events(db, older_than_days=-1, now=now)


def test_prune_checkpoints_dry_run_does_not_delete():
    from app.analytics_agent.graph.checkpointer import prune_checkpoints

    conn = _FakeConnection(["thread-old"])
    removed = prune_checkpoints(30, connection=conn, schema="agent_runtime", dry_run=True)
    assert removed == 1
    assert len(conn.calls) == 1
    assert "SELECT DISTINCT" in conn.calls[0][0]

    conn2 = _FakeConnection(["thread-a", "thread-b"])
    removed2 = prune_checkpoints(30, connection=conn2, schema="agent_runtime", dry_run=False)
    assert removed2 == 2
    assert len(conn2.calls) == 4
    deletes = [sql for sql, _ in conn2.calls[1:]]
    assert any("checkpoint_writes" in sql for sql in deletes)
    assert any("checkpoint_blobs" in sql for sql in deletes)
    assert any('"agent_runtime".checkpoints' in sql for sql in deletes)


def test_mark_run_failure_redacts_secret_and_emits_alert(monkeypatch, caplog):
    settings = _settings()
    monkeypatch.setattr(analytics_service, "get_settings", lambda: settings)
    with SessionLocal() as db:
        user = _user()
        db.add(user)
        db.flush()
        run = _run(created_by=user.id, status="running")
        db.add(run)
        db.commit()
        run_id = str(run.id)

    with caplog.at_level(logging.WARNING, logger="app.analytics"):
        analytics_service._mark_run_failure(
            run_id,
            "MODEL_HTTP_ERROR",
            "provider failed at postgresql://u:supersecretpw@db/app with key sk-supersecret123456",
        )

    with SessionLocal() as db:
        row = db.get(AnalyticsRun, uuid.UUID(run_id))
        assert row is not None
        assert row.status == "failed"
        assert row.error_code == "MODEL_HTTP_ERROR"
        assert "supersecretpw" not in (row.error_message or "")
        assert "postgresql://" not in (row.error_message or "")
        assert "sk-supersecret123456" not in (row.error_message or "")
        assert "[REDACTED" in (row.error_message or "")

    alerts = [record for record in caplog.records if record.getMessage() == "analytics_alert"]
    assert alerts
    assert alerts[-1].alert_code == "MODEL_HTTP_ERROR"
    assert alerts[-1].run_id == run_id
    assert "supersecret" not in str(alerts[-1].__dict__)


def test_recover_stale_runs_marks_active_only_and_emits_alert(caplog):
    with SessionLocal() as db:
        user = _user()
        db.add(user)
        db.flush()
        queued = _run(created_by=user.id, status="queued")
        running = _run(created_by=user.id, status="running")
        completed = _run(created_by=user.id, status="completed")
        completed.report_markdown = "# kept"
        db.add_all([queued, running, completed])
        db.commit()
        queued_id, running_id, completed_id = queued.id, running.id, completed.id

    with caplog.at_level(logging.WARNING, logger="app.analytics"):
        recovered = analytics_service.recover_stale_runs()
    assert recovered == 2

    with SessionLocal() as db:
        for run_id in (queued_id, running_id):
            row = db.get(AnalyticsRun, run_id)
            assert row is not None
            assert row.status == "failed"
            assert row.error_code == "WORKER_RESTARTED"
            assert row.finished_at is not None
        kept = db.get(AnalyticsRun, completed_id)
        assert kept is not None
        assert kept.status == "completed"
        assert kept.report_markdown == "# kept"

    alerts = [record for record in caplog.records if record.getMessage() == "analytics_alert"]
    assert any(getattr(record, "alert_code", None) == "WORKER_RESTARTED" for record in alerts)


def test_legacy_loop_rollback_records_prompt_v1_and_runs_legacy_harness(monkeypatch):
    settings = _settings(agent_orchestrator="legacy_loop")
    _patch_service(monkeypatch, settings)

    captured = {}

    class StubHarness:
        def __init__(self, **kwargs):
            captured["init"] = kwargs

        def run(self, **kwargs):
            captured["run"] = kwargs
            return SimpleNamespace(
                report_json={"schema_version": "1.0", "mode": "question"},
                rendered={"executive_summary": []},
                markdown="# Legacy report",
                step_count=2,
                tool_call_count=1,
                input_tokens=11,
                cached_input_tokens=2,
                output_tokens=3,
                cost_usd=0.001,
            )

    monkeypatch.setattr(analytics_service, "AnalyticsHarness", StubHarness)
    monkeypatch.setattr(analytics_service, "OpenCodeGoClient", lambda: object())
    monkeypatch.setattr(analytics_service, "make_executor", lambda settings: object())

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
        assert run.prompt_version == "prompt-v1"
        assert run.graph_version is None
        assert run.agents_version is None
        assert run.guardrails_version is None
        run_id = run.id

    analytics_service.run_job(str(run_id))
    assert "init" in captured and "run" in captured
    with SessionLocal() as db:
        row = db.get(AnalyticsRun, run_id)
        assert row is not None
        assert row.status == "completed"
        assert row.report_markdown == "# Legacy report"
        assert row.prompt_version == "prompt-v1"
        assert row.graph_version is None
        assert row.agents_version is None
        assert row.guardrails_version is None


def test_langfuse_outage_and_flush_failure_fail_open_with_alert(monkeypatch, caplog):
    settings = _settings()
    _patch_service(monkeypatch, settings)
    tracer = FakeServiceTracer(finish_raises=True, flush_raises=True)
    monkeypatch.setattr(analytics_service, "make_gateway", lambda settings: FakeGateway(_full_responses()), raising=False)
    monkeypatch.setattr(analytics_service, "make_tools", lambda settings, executor: FakeTools(), raising=False)
    monkeypatch.setattr(analytics_service, "make_tracer", lambda settings: tracer, raising=False)
    run_id, _ = _create_run()

    started = time.perf_counter()
    with caplog.at_level(logging.WARNING, logger="app.analytics"):
        analytics_service.run_job(str(run_id))
    elapsed = time.perf_counter() - started
    assert elapsed < 5

    with SessionLocal() as db:
        row = db.get(AnalyticsRun, run_id)
        assert row is not None
        assert row.status == "completed"
        assert row.report_json is not None
        assert row.langfuse_trace_id == "trace-123"
    assert tracer.started == 1 and tracer.finished == 1 and tracer.flushes == 1
    alerts = [record for record in caplog.records if record.getMessage() == "analytics_alert"]
    codes = {getattr(record, "alert_code", None) for record in alerts}
    assert "TRACE_FINISH_FAILED" in codes or "TRACE_FLUSH_FAILED" in codes
    assert "TRACE_FLUSH_FAILED" in codes


def test_cost_and_timeout_budget_failures_emit_alerts(monkeypatch, caplog):
    settings = _settings(agent_run_cost_limit_usd=0.0005)
    _patch_service(monkeypatch, settings)
    tracer = NoopTracer()
    monkeypatch.setattr(analytics_service, "make_gateway", lambda settings: FakeGateway(_full_responses()), raising=False)
    monkeypatch.setattr(analytics_service, "make_tools", lambda settings, executor: FakeTools(), raising=False)
    monkeypatch.setattr(analytics_service, "make_tracer", lambda settings: tracer, raising=False)
    run_id, _ = _create_run()
    with caplog.at_level(logging.WARNING, logger="app.analytics"):
        analytics_service.run_job(str(run_id))
    with SessionLocal() as db:
        row = db.get(AnalyticsRun, run_id)
        assert row is not None
        assert row.status == "failed"
        assert row.error_code == "COST_BUDGET_EXCEEDED"
    alerts = [record for record in caplog.records if record.getMessage() == "analytics_alert"]
    assert any(getattr(record, "alert_code", None) == "COST_BUDGET_EXCEEDED" for record in alerts)

    caplog.clear()
    timeout_settings = _settings(agent_run_timeout_seconds=0)
    monkeypatch.setattr(analytics_service, "get_settings", lambda: timeout_settings)
    run_id2, _ = _create_run()
    with caplog.at_level(logging.WARNING, logger="app.analytics"):
        analytics_service.run_job(str(run_id2))
    with SessionLocal() as db:
        row = db.get(AnalyticsRun, run_id2)
        assert row is not None
        assert row.status == "failed"
        assert row.error_code == "RUN_TIMEOUT"
    alerts = [record for record in caplog.records if record.getMessage() == "analytics_alert"]
    assert any(getattr(record, "alert_code", None) == "RUN_TIMEOUT" for record in alerts)


def test_two_concurrent_runs_complete_without_deadlock_and_isolated(monkeypatch, caplog):
    settings = _settings(agent_max_concurrent_runs=2)
    _patch_service(monkeypatch, settings)
    barrier = threading.Barrier(2)

    def make_gateway(_settings):
        class BarrierGateway(FakeGateway):
            def __init__(self, responses):
                super().__init__(responses)
                self.waited = False

            def complete(self, request, config):
                if not self.waited:
                    self.waited = True
                    barrier.wait(timeout=5)
                return super().complete(request, config)

        return BarrierGateway(_full_responses())

    class ThreadSafeTools(FakeTools):
        def __init__(self):
            super().__init__()
            self._lock = threading.Lock()

        def dispatch(self, name, args):
            with self._lock:
                return super().dispatch(name, args)

    monkeypatch.setattr(analytics_service, "make_gateway", make_gateway, raising=False)
    monkeypatch.setattr(analytics_service, "make_tools", lambda settings, executor: ThreadSafeTools(), raising=False)
    monkeypatch.setattr(analytics_service, "make_tracer", lambda settings: NoopTracer(), raising=False)
    monkeypatch.setattr(analytics_service, "_worker_semaphore", None)

    run_ids = [_create_run()[0] for _ in range(2)]
    threads = [threading.Thread(target=analytics_service.run_job, args=(str(run_id),)) for run_id in run_ids]
    started = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    elapsed = time.perf_counter() - started
    assert all(not thread.is_alive() for thread in threads)
    assert elapsed < 10

    with SessionLocal() as db:
        for run_id in run_ids:
            row = db.get(AnalyticsRun, run_id)
            assert row is not None
            assert row.status == "completed"
            assert row.report_json is not None
            assert row.error_code is None
            evidence = db.scalars(
                select(AnalyticsEvidence).where(AnalyticsEvidence.run_id == run_id)
            ).all()
            assert len(evidence) == 6
            assert all(item.agent_name == "data_analyst" for item in evidence)
            events = db.scalars(
                select(AnalyticsRunEvent).where(AnalyticsRunEvent.run_id == run_id)
            ).all()
            assert events
    monkeypatch.setattr(analytics_service, "_worker_semaphore", None)


def _postgres_dsn():
    for key in ("TEST_CHECKPOINTER_DATABASE_URL",):
        value = __import__("os").environ.get(key)
        if value and value.startswith("postgresql"):
            return value
    test_db = __import__("os").environ.get("TEST_DATABASE_URL")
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


def test_postgres_checkpointer_concurrent_threads_no_deadlock():
    dsn = _postgres_dsn()
    if not dsn:
        pytest.skip("No Postgres DATABASE_URL configured for concurrency drill")
    import psycopg
    from typing import TypedDict

    from langgraph.graph import END, START, StateGraph

    from app.analytics_agent.graph import build_checkpointer, prune_checkpoints

    schema = "phase6_test_" + uuid.uuid4().hex[:10]
    admin = None
    savers = []
    try:
        try:
            admin = psycopg.connect(dsn, autocommit=True, connect_timeout=2)
        except Exception:
            pytest.skip("Postgres unavailable for concurrency drill")
        from app.analytics_agent.graph.checkpointer import ensure_agent_runtime_schema

        ensure_agent_runtime_schema(dsn, schema=schema)
        settings = SimpleNamespace(agent_checkpointer="postgres", database_url=dsn)
        barrier = threading.Barrier(2)

        class State(TypedDict, total=False):
            x: int
            barrier_waited: bool

        def build_graph(saver):
            def step(state):
                if not state.get("barrier_waited"):
                    barrier.wait(timeout=5)
                    return {"x": int(state.get("x", 0)) + 1, "barrier_waited": True}
                return {"x": int(state.get("x", 0)) + 1}

            builder = StateGraph(State)
            builder.add_node("step", step)
            builder.add_edge(START, "step")
            builder.add_edge("step", END)
            return builder.compile(checkpointer=saver)

        def run_one(index):
            saver = build_checkpointer(settings, schema=schema)
            savers.append(saver)
            graph = build_graph(saver)
            config = {"configurable": {"thread_id": f"phase6-thread-{index}"}}
            result = graph.invoke({"x": 0, "barrier_waited": False}, config)
            assert result["x"] == 1
            assert graph.get_state(config).values["x"] == 1
            return result["x"]

        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run_one, [1, 2]))
        elapsed = time.perf_counter() - started
        assert results == [1, 1]
        assert elapsed < 10

        checkpoints = admin.execute(
            f'SELECT count(*) FROM "{schema}".checkpoints'
        ).fetchone()[0]
        assert checkpoints >= 4
        assert prune_checkpoints(30, dsn=dsn, schema=schema) == 0
        removed = prune_checkpoints(
            0,
            dsn=dsn,
            schema=schema,
            now=datetime.now(UTC) + timedelta(days=1),
        )
        assert removed == 2
        remaining = admin.execute(f'SELECT count(*) FROM "{schema}".checkpoints').fetchone()[0]
        assert remaining == 0
    finally:
        for saver in savers:
            conn = getattr(saver, "conn", None)
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        if admin is not None:
            admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            admin.close()


def test_v2_run_emits_generation_tool_guardrail_and_scores_to_tracer(monkeypatch):
    settings = _settings()
    _patch_service(monkeypatch, settings)
    tracer = FakeServiceTracer(trace_id="trace-full")
    monkeypatch.setattr(analytics_service, "make_gateway", lambda settings: FakeGateway(_full_responses()), raising=False)
    monkeypatch.setattr(analytics_service, "make_tools", lambda settings, executor: FakeTools(), raising=False)
    monkeypatch.setattr(analytics_service, "make_tracer", lambda settings: tracer, raising=False)
    run_id, _ = _create_run()
    analytics_service.run_job(str(run_id))

    generation_names = [item["name"] for item in tracer.generations]
    assert generation_names.count("model.data_analyst") == 2
    assert "model.insight_generator" in generation_names
    assert "model.report_generator" in generation_names
    assert "model.quality_checker" in generation_names
    assert all(item["kwargs"]["metadata"]["agent"] for item in tracer.generations)
    assert all(item["kwargs"]["usage"] is not None for item in tracer.generations)

    assert len(tracer.tools) == 6
    assert {item["kwargs"]["tool"] for item in tracer.tools} == {
        "product_preferences",
        "seasonal_profile",
        "customer_segments",
        "purchase_trends",
        "detect_anomalies",
        "market_basket",
    }
    assert tracer.guardrails
    score_names = {item["name"] for item in tracer.scores}
    assert {
        "quality_checker.verdict",
        "quality_checker.score",
        "validator.pass",
        "validator.grounding_violations",
        "run.completed",
        "run.cost_usd",
    } <= score_names


def test_v2_per_agent_usage_is_persisted_and_serialized(monkeypatch):
    settings = _settings()
    _patch_service(monkeypatch, settings)
    monkeypatch.setattr(analytics_service, "make_gateway", lambda settings: FakeGateway(_full_responses()), raising=False)
    monkeypatch.setattr(analytics_service, "make_tools", lambda settings, executor: FakeTools(), raising=False)
    monkeypatch.setattr(analytics_service, "make_tracer", lambda settings: NoopTracer(), raising=False)
    run_id, _ = _create_run()
    analytics_service.run_job(str(run_id))

    with SessionLocal() as db:
        row = db.get(AnalyticsRun, run_id)
        assert row is not None
        per_agent = analytics_service.get_run_usage_per_agent(db, row)
        assert set(per_agent) == {
            "data_analyst",
            "insight_generator",
            "report_generator",
            "quality_checker",
        }
        assert per_agent["data_analyst"]["model_turns"] == 2
        assert per_agent["data_analyst"]["cost_usd"] == pytest.approx(0.002)
        assert sum(item["cost_usd"] for item in per_agent.values()) == pytest.approx(0.005)
        assert all(item["input_tokens"] == 10 * item["model_turns"] for item in per_agent.values())
        detail = analytics_service.serialize_run_detail(
            row,
            analytics_service.get_evidence_count(db, row.id),
            quality=analytics_service.get_run_quality(db, row),
            per_agent=per_agent,
        )
        assert detail["usage"]["per_agent"] == per_agent
        events, _ = analytics_service.list_run_events(db, row.id, limit=200, offset=0)
        assert any(event.event_type == "usage_summary" for event in events)


def test_provider_outage_and_timeout_fail_run_sanitized_with_alert(monkeypatch, caplog):
    settings = _settings()
    _patch_service(monkeypatch, settings)
    tracer = NoopTracer()
    monkeypatch.setattr(
        analytics_service,
        "make_gateway",
        lambda settings: FakeGateway(
            [
                GatewayError(
                    "MODEL_TRANSPORT_ERROR",
                    "connection failed for postgresql://u:supersecretpw@db/app",
                )
            ]
        ),
        raising=False,
    )
    monkeypatch.setattr(analytics_service, "make_tools", lambda settings, executor: FakeTools(), raising=False)
    monkeypatch.setattr(analytics_service, "make_tracer", lambda settings: tracer, raising=False)
    run_id, _ = _create_run()
    with caplog.at_level(logging.WARNING, logger="app.analytics"):
        analytics_service.run_job(str(run_id))
    with SessionLocal() as db:
        row = db.get(AnalyticsRun, run_id)
        assert row is not None
        assert row.status == "failed"
        assert row.error_code == "MODEL_TRANSPORT_ERROR"
        assert row.report_json is None
        assert "postgresql://" not in (row.error_message or "")
        assert "supersecretpw" not in (row.error_message or "")
    alerts = [record for record in caplog.records if record.getMessage() == "analytics_alert"]
    assert any(getattr(record, "alert_code", None) == "MODEL_TRANSPORT_ERROR" for record in alerts)


def test_real_langfuse_tracer_emits_alerts_on_failures(caplog):
    from app.analytics_agent.observability import TraceContext
    from tests.agent.test_langfuse_tracer import FakeClient, _tracer

    failing = _tracer(FakeClient(fail=True), flush_timeout_seconds=0.1)
    with caplog.at_level(logging.WARNING, logger="app.analytics"):
        ctx = failing.start_run(run_id="run-fail-alert")
        assert not ctx.enabled
        ctx2 = TraceContext(run_id="run-fail-finish", trace_id="trace-x", enabled=True)
        failing.finish_run(ctx2, status="failed")
        failing.flush()
    alerts = [record for record in caplog.records if record.getMessage() == "analytics_alert"]
    codes = {getattr(record, "alert_code", None) for record in alerts}
    assert {"TRACE_START_FAILED", "TRACE_FINISH_FAILED", "TRACE_FLUSH_FAILED"} <= codes
