from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

from app.analytics_agent.contracts import GOAL_KEYS
from app.analytics_agent.gateway import GatewayError, GatewayToolCall, ModelResponse, TokenUsage
from app.analytics_agent.observability import NoopTracer, TraceContext
from app.core.config import get_settings
from app.core.permissions import Role
from app.db.models import AnalyticsEvidence, AnalyticsRun, User
from app.db.session import SessionLocal
from app.services import analytics_service
from tests.agent.fakes.fake_gateway import FakeGateway

DATASET = "retail_vn_online_retail_ii@1.0.0"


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


class FakeServiceTracer(NoopTracer):
    def __init__(self, *, trace_id="trace-123", enabled=True):
        self.trace_id = trace_id
        self.enabled = enabled
        self.started = []
        self.finished = []
        self.flushes = 0
        self.spans = []

    def start_run(self, *, run_id, user_id=None, metadata=None, tags=None):
        self.started.append({"run_id": run_id, "user_id": user_id, "metadata": metadata, "tags": tags})
        return TraceContext(
            run_id=run_id,
            user_id=user_id,
            trace_id=self.trace_id if self.enabled else None,
            enabled=self.enabled,
        )

    def finish_run(self, ctx, *, status=None, error_code=None, metadata=None):
        self.finished.append({"ctx": ctx, "status": status, "error_code": error_code, "metadata": metadata})

    def flush(self):
        self.flushes += 1

    def start_span(self, ctx, name, **kwargs):
        handle = {"name": name, "ctx": ctx}
        self.spans.append(handle)
        return handle

    def end_span(self, handle, **kwargs):
        return None

    def record_guardrail(self, ctx, name, **kwargs):
        return None


def _user():
    return User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        username=f"u{uuid.uuid4().hex[:12]}",
        password_hash="hash",
        role=Role.MANAGER,
    )


def _settings(monkeypatch, **overrides):
    base = get_settings()
    values = {
        "agent_enabled": True,
        "llm_api_key": "test-key",
        "agent_database_url": "postgresql://retail_agent_ro:test@localhost:5432/app_db",
        "agent_orchestrator": "langgraph_multi_agent",
        "agent_checkpointer": "memory",
        "agent_graph_version": "graph-v2",
        "agent_agents_version": "agents-v2",
        "agent_guardrails_version": "guardrails-v2",
        "agent_prompt_version": "prompt-v2",
        "agent_max_active_runs_per_user": 10,
        "agent_max_runs_per_hour_per_user": 100,
        "agent_max_concurrent_runs": 4,
        "agent_max_steps": 24,
    }
    values.update(overrides)
    settings = base.model_copy(update=values)
    monkeypatch.setattr(analytics_service, "get_settings", lambda: settings)
    monkeypatch.setattr(
        analytics_service,
        "check_dataset_ready",
        lambda settings=None: {"dataset_version": DATASET},
    )
    return settings


def _create_run(mode="full", question=None):
    with SessionLocal() as db:
        user = _user()
        db.add(user)
        db.commit()
        run = analytics_service.create_run(
            db,
            user,
            mode=mode,
            question=question,
            language="en",
        )
        return run.id, user.id


def _response(*, content="", parsed_output=None, tool_calls=None, finish_reason="stop"):
    return ModelResponse(
        content=content,
        parsed_output=parsed_output,
        tool_calls=list(tool_calls or []),
        finish_reason=finish_reason,
        usage=TokenUsage(input_tokens=10, cached_input_tokens=2, output_tokens=5, cost_usd=0.001),
    )


def _call(call_id, name, args):
    return GatewayToolCall(id=call_id, name=name, arguments_raw=json.dumps(args))


def _finding():
    return {"text": "The value is 42.", "claims": [{"evidence_id": "ev_0001", "path": "/data/value"}]}


def _goal():
    return {
        "status": "ok",
        "summary": "Qualitative summary.",
        "findings": [_finding()],
        "tables": [],
        "charts": [],
        "limitations": [],
    }


def _analysis_full():
    goal_evidence = {
        "product_preferences": ["ev_0001"],
        "seasonal_behavior": ["ev_0002"],
        "customer_segmentation": ["ev_0003"],
        "purchase_trends": ["ev_0004"],
        "anomaly_detection": ["ev_0005"],
        "market_basket": ["ev_0006"],
    }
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
            tool_calls=[_call(f"c{i}", name, {}) for i, name in enumerate(tool_names, start=1)],
            finish_reason="tool_calls",
        ),
        _response(tool_calls=[_call("cf", "complete_analysis", _analysis_full())]),
        _response(content=json.dumps(_insight_full())),
        _response(content=json.dumps(_report_full())),
        _response(
            content=json.dumps(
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


def test_run_job_v2_fake_graph_persists_report_fields_events_evidence_and_trace(monkeypatch):
    _settings(monkeypatch)
    tools = FakeTools()
    gateway = FakeGateway(_full_responses())
    tracer = FakeServiceTracer(trace_id="trace-123", enabled=True)
    monkeypatch.setattr(analytics_service, "make_gateway", lambda settings: gateway, raising=False)
    monkeypatch.setattr(analytics_service, "make_tools", lambda settings, executor: tools, raising=False)
    monkeypatch.setattr(analytics_service, "make_tracer", lambda settings: tracer, raising=False)

    run_id, user_id = _create_run()
    analytics_service.run_job(str(run_id))

    with SessionLocal() as db:
        run = db.get(AnalyticsRun, run_id)
        assert run is not None
        assert run.status == "completed"
        assert run.report_json["mode"] == "full"
        assert run.rendered_json["goals"]["product_preferences"]["status"] == "ok"
        assert "# Purchasing Behavior Analysis" in run.report_markdown
        assert run.graph_version == "graph-v2"
        assert run.agents_version == "agents-v2"
        assert run.guardrails_version == "guardrails-v2"
        assert run.current_agent == "finalize"
        assert run.model_call_count == 5
        assert run.tool_call_count == 7
        assert run.repair_count == 0
        assert run.followup_count == 0
        assert run.input_tokens == 50
        assert run.cached_input_tokens == 10
        assert run.output_tokens == 25
        assert run.quality_verdict == "pass"
        assert run.langfuse_trace_id == "trace-123"
        assert run.error_code is None

        evidence = analytics_service.list_evidence(db, run_id)
        assert len(evidence) == 6
        assert all(row.agent_name == "data_analyst" for row in evidence)
        assert all(row.node_name == "data_analyst" for row in evidence)

        events = analytics_service.list_run_events(db, run_id, limit=200, offset=0)
        rows, total = events
        assert total == len(rows) >= 1
        event_types = {row.event_type for row in rows}
        assert {"node_started", "node_completed", "guardrail_decision", "quality_review"} <= event_types
        assert any(row.node_name == "data_analyst" for row in rows)
        assert any(
            row.event_type == "quality_review" and row.payload.get("verdict") == "pass"
            for row in rows
        )

    assert len(tracer.started) == 1
    assert tracer.started[0]["run_id"] == str(run_id)
    assert tracer.started[0]["user_id"] == str(user_id)
    assert tracer.started[0]["metadata"]["graph_version"] == "graph-v2"
    assert tracer.finished[-1]["status"] == "completed"
    assert tracer.flushes == 1


def test_run_job_v2_failure_marks_failed_and_leaves_trace_null_when_disabled(monkeypatch):
    _settings(monkeypatch)
    gateway = FakeGateway([GatewayError("MODEL_TIMEOUT", "Model timeout")])
    tracer = FakeServiceTracer(trace_id=None, enabled=False)
    monkeypatch.setattr(analytics_service, "make_gateway", lambda settings: gateway, raising=False)
    monkeypatch.setattr(analytics_service, "make_tools", lambda settings, executor: FakeTools(), raising=False)
    monkeypatch.setattr(analytics_service, "make_tracer", lambda settings: tracer, raising=False)

    run_id, _ = _create_run()
    analytics_service.run_job(str(run_id))

    with SessionLocal() as db:
        run = db.get(AnalyticsRun, run_id)
        assert run is not None
        assert run.status == "failed"
        assert run.error_code == "MODEL_TIMEOUT"
        assert run.report_json is None
        assert run.quality_verdict is None
        assert run.langfuse_trace_id is None
    assert tracer.finished[-1]["status"] == "failed"
    assert tracer.finished[-1]["error_code"] == "MODEL_TIMEOUT"
    assert tracer.flushes == 1


def test_v2_default_limits_and_prompt_guidance_align_with_docs():
    from app.analytics_agent.prompts import V2_AGENT_PROMPTS

    settings = get_settings()
    assert settings.agent_max_input_tokens_per_run == 300_000
    assert settings.agent_run_timeout_seconds == 300
    assert settings.agent_max_steps == 32
    assert settings.agent_max_repairs == 3
    assert settings.agent_prompt_version == "prompt-v2.4"
    configs = analytics_service.make_agent_model_configs(settings, "run-test")
    assert {agent: cfg.max_output_tokens for agent, cfg in configs.items()} == {
        "data_analyst": 16_384,
        "insight_generator": 32_768,
        "report_generator": 32_768,
        "quality_checker": 16_384,
    }

    insight_prompt = V2_AGENT_PROMPTS["insight_generator"].lower()
    assert "scalar" in insight_prompt
    assert "at least one finding" in insight_prompt
    assert "300 characters" in insight_prompt

    analyst_prompt = V2_AGENT_PROMPTS["data_analyst"].lower()
    assert "information_schema" in analyst_prompt
    assert "default arguments" in analyst_prompt


def test_run_job_v2_respects_configured_token_limit(monkeypatch):
    _settings(monkeypatch, agent_max_input_tokens_per_run=5)
    monkeypatch.setattr(
        analytics_service,
        "make_gateway",
        lambda settings: FakeGateway(_full_responses()),
        raising=False,
    )
    monkeypatch.setattr(analytics_service, "make_tools", lambda settings, executor: FakeTools(), raising=False)
    monkeypatch.setattr(analytics_service, "make_tracer", lambda settings: FakeServiceTracer(), raising=False)
    run_id, _ = _create_run()
    analytics_service.run_job(str(run_id))
    with SessionLocal() as db:
        run = db.get(AnalyticsRun, run_id)
        assert run is not None
        assert run.status == "failed"
        assert run.error_code == "TOKEN_BUDGET_EXCEEDED"


def test_run_job_v2_cancellation_mid_stage_marks_cancelled(monkeypatch):
    _settings(monkeypatch)
    current = {"run_id": ""}

    def cancel_in_gateway(request, config):
        with SessionLocal() as db:
            run = db.get(AnalyticsRun, uuid.UUID(current["run_id"]))
            assert run is not None
            run.status = "cancelled"
            run.finished_at = datetime.now(UTC)
            db.commit()
        return _response(content="late")

    gateway = FakeGateway([cancel_in_gateway])
    tracer = FakeServiceTracer(trace_id="trace-cancel", enabled=True)
    monkeypatch.setattr(analytics_service, "make_gateway", lambda settings: gateway, raising=False)
    monkeypatch.setattr(analytics_service, "make_tools", lambda settings, executor: FakeTools(), raising=False)
    monkeypatch.setattr(analytics_service, "make_tracer", lambda settings: tracer, raising=False)
    run_id, _ = _create_run()
    current["run_id"] = str(run_id)
    analytics_service.run_job(str(run_id))
    with SessionLocal() as db:
        run = db.get(AnalyticsRun, run_id)
        assert run is not None
        assert run.status == "cancelled"
        assert run.report_json is None
    assert tracer.finished[-1]["status"] == "cancelled"


def test_run_job_v2_recursion_limit_maps_to_graph_step_limit(monkeypatch):
    _settings(monkeypatch, agent_max_graph_steps=1)
    monkeypatch.setattr(
        analytics_service,
        "make_gateway",
        lambda settings: FakeGateway(_full_responses()),
        raising=False,
    )
    monkeypatch.setattr(analytics_service, "make_tools", lambda settings, executor: FakeTools(), raising=False)
    monkeypatch.setattr(analytics_service, "make_tracer", lambda settings: FakeServiceTracer(), raising=False)
    run_id, _ = _create_run()
    analytics_service.run_job(str(run_id))
    with SessionLocal() as db:
        run = db.get(AnalyticsRun, run_id)
        assert run is not None
        assert run.status == "failed"
        assert run.error_code == "GRAPH_STEP_LIMIT"


def test_v2_success_evidence_retains_agent_provenance(monkeypatch):
    _settings(monkeypatch)
    monkeypatch.setattr(analytics_service, "make_gateway", lambda settings: FakeGateway(_full_responses()), raising=False)
    monkeypatch.setattr(analytics_service, "make_tools", lambda settings, executor: FakeTools(), raising=False)
    monkeypatch.setattr(analytics_service, "make_tracer", lambda settings: FakeServiceTracer(), raising=False)
    run_id, _ = _create_run()
    analytics_service.run_job(str(run_id))
    with SessionLocal() as db:
        row = db.query(AnalyticsEvidence).filter(AnalyticsEvidence.run_id == run_id).first()
        assert row is not None
        assert row.agent_name == "data_analyst"
        assert row.node_name == "data_analyst"
