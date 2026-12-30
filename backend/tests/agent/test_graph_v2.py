import json
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError

from app.analytics_agent.contracts import GOAL_KEYS
from app.analytics_agent.errors import RunFailure
from app.analytics_agent.gateway import GatewayToolCall, ModelResponse, TokenUsage
from app.analytics_agent.graph.builder import (
    ORCHESTRATOR_LEGACY,
    ORCHESTRATOR_V2,
    build_graph,
    resolve_orchestrator,
)
from app.analytics_agent.graph.nodes import NodeDeps
from app.analytics_agent.graph.state import initial_state
from app.analytics_agent.graph.wrapper import NodeRuntime, RuntimeHooks
from app.analytics_agent.guardrails import GuardrailEngine
from app.analytics_agent.observability import TraceContext
from app.analytics_agent.tool_schemas import build_data_analyst_tool_schemas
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


class FakeTracer:
    def __init__(self):
        self.spans = []
        self.ended = []
        self.guardrails = []
        self.callback_calls = 0

    def start_span(self, ctx, name, **kwargs):
        handle = {"name": name, "ctx": ctx}
        self.spans.append(handle)
        return handle

    def end_span(self, handle, **kwargs):
        self.ended.append({"handle": handle, "kwargs": kwargs})

    def record_guardrail(self, ctx, name, **kwargs):
        self.guardrails.append({"ctx": ctx, "name": name, "kwargs": kwargs})

    def graph_callbacks(self):
        self.callback_calls += 1
        return []


def _state(**overrides):
    state = initial_state(
        run_id=overrides.pop("run_id", "run-1"),
        user_id="user-1",
        mode=overrides.pop("mode", "full"),
        question=overrides.pop("question", "Analyze all six goals."),
        language="en",
        dataset_version=DATASET,
        as_of_date="2022-12-10",
    )
    state.update(overrides)
    return state


def _finding(eid="ev_0001", text="The value is 42."):
    return {
        "text": text,
        "claims": [{"evidence_id": eid, "path": "/data/value"}],
    }


def _goal(status="ok", eid="ev_0001", text="The value is 42."):
    if status == "not_requested":
        return {
            "status": "not_requested",
            "summary": "",
            "findings": [],
            "tables": [],
            "charts": [],
            "limitations": [],
        }
    return {
        "status": status,
        "summary": "Qualitative summary.",
        "findings": [_finding(eid, text)],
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


def _analysis_question(*, include_trends=False):
    goal_status = {key: "not_requested" for key in GOAL_KEYS}
    goal_evidence = {key: [] for key in GOAL_KEYS}
    goal_status["product_preferences"] = "ok"
    goal_evidence["product_preferences"] = ["ev_0001"]
    used = ["ev_0001"]
    if include_trends:
        goal_status["purchase_trends"] = "ok"
        goal_evidence["purchase_trends"] = ["ev_0002"]
        used.append("ev_0002")
    return {
        "schema_version": "1.0",
        "goal_status": goal_status,
        "goal_evidence": goal_evidence,
        "used_evidence_ids": used,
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


def _insight_question(needs=None, include_trends=False):
    goals = {key: _goal(status="not_requested") for key in GOAL_KEYS}
    goals["product_preferences"] = _goal(eid="ev_0001")
    if include_trends:
        goals["purchase_trends"] = _goal(eid="ev_0002")
    return {
        "schema_version": "1.0",
        "goal_insights": goals,
        "executive_summary": [_finding()],
        "methodology_notes": [],
        "limitations": [],
        "needs_more_evidence": needs or [],
    }


def _report_full(text="The value is 42."):
    return {
        "schema_version": "1.0",
        "mode": "full",
        "language": "en",
        "dataset_version": DATASET,
        "as_of_date": "2022-12-10",
        "executive_summary": [_finding(text=text)],
        "goals": {key: _goal(text=text) for key in GOAL_KEYS},
        "methodology_notes": [],
        "limitations": ["This is a synthetic benchmark, not real Vietnamese consumer data."],
    }


def _report_question(include_trends=False):
    goals = {key: _goal(status="not_requested") for key in GOAL_KEYS}
    goals["product_preferences"] = _goal(eid="ev_0001")
    if include_trends:
        goals["purchase_trends"] = _goal(eid="ev_0002")
    return {
        "schema_version": "1.0",
        "mode": "question",
        "language": "en",
        "dataset_version": DATASET,
        "as_of_date": "2022-12-10",
        "executive_summary": [_finding()],
        "goals": goals,
        "methodology_notes": [],
        "limitations": [],
    }


def _quality_pass():
    return {
        "schema_version": "1.0",
        "verdict": "pass",
        "score": 92,
        "summary": "Good.",
        "issues": [],
    }


def _quality_revise():
    return {
        "schema_version": "1.0",
        "verdict": "revise",
        "score": 70,
        "summary": "Improve wording.",
        "issues": [
            {
                "id": "q_001",
                "severity": "major",
                "code": "UNSUPPORTED_CAUSAL_CLAIM",
                "goal": "product_preferences",
                "message": "Remove causal wording.",
                "suggested_route": "report_generator",
            }
        ],
    }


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


def _deps(responses, *, tools=None, hooks=None):
    gateway = FakeGateway(list(responses))
    runtime = NodeRuntime(hooks or RuntimeHooks(clock=lambda: 1.0))
    return NodeDeps(gateway=gateway, runtime=runtime, tools=tools or FakeTools())


def _full_responses():
    tool_calls = [
        _call(f"c{idx}", name, {})
        for idx, name in enumerate(
            [
                "product_preferences",
                "seasonal_profile",
                "customer_segments",
                "purchase_trends",
                "detect_anomalies",
                "market_basket",
            ],
            start=1,
        )
    ]
    return [
        _response(tool_calls=tool_calls, finish_reason="tool_calls"),
        _response(tool_calls=[_call("cf", "complete_analysis", _analysis_full())]),
        _response(content=json.dumps(_insight_full())),
        _response(content=json.dumps(_report_full())),
        _response(content=json.dumps(_quality_pass())),
    ]


def test_orchestrator_selection_defaults_to_v2_and_rejects_unknown():
    assert ORCHESTRATOR_LEGACY == "legacy_loop"
    assert ORCHESTRATOR_V2 == "langgraph_multi_agent"
    assert resolve_orchestrator(None) == ORCHESTRATOR_V2
    assert resolve_orchestrator(SimpleNamespace()) == ORCHESTRATOR_V2
    assert resolve_orchestrator(SimpleNamespace(agent_orchestrator="legacy_loop")) == ORCHESTRATOR_LEGACY
    with pytest.raises(ValueError):
        resolve_orchestrator(SimpleNamespace(agent_orchestrator="unknown"))


def test_full_happy_path_compiled_graph_with_checkpointer_and_trace_hooks():
    events = []
    tracer = FakeTracer()
    hooks = RuntimeHooks(
        record_event=events.append,
        tracer=tracer,
        trace_context=TraceContext(run_id="run-1", trace_id="trace-1", enabled=True),
        clock=lambda: 1.0,
    )
    deps = _deps(_full_responses(), hooks=hooks)
    saver = InMemorySaver()
    graph = build_graph(deps, checkpointer=saver)
    config = {"configurable": {"thread_id": "run-1"}}
    result = graph.invoke(_state(), config)

    assert result["final_status"] == "completed"
    assert result["validator_approved"] is True
    assert result["validation_violations"] == []
    assert result["draft_report"]["mode"] == "full"
    assert result["rendered"]["goals"]["product_preferences"]["status"] == "ok"
    assert "# Purchasing Behavior Analysis" in result["report_markdown"]
    assert len(deps.tools.calls) == 6
    assert [(call["request"].agent) for call in deps.gateway.calls] == [
        "data_analyst",
        "data_analyst",
        "insight_generator",
        "report_generator",
        "quality_checker",
    ]
    assert tracer.callback_calls >= 1
    assert any(span["name"] == "node.data_analyst" for span in tracer.spans)
    assert any(span["name"] == "node.finalize" for span in tracer.spans)
    assert any(event["event_type"] == "guardrail_decision" for event in events)
    state_values = graph.get_state(config).values
    assert state_values["final_status"] == "completed"


def test_targeted_question_path():
    responses = [
        _response(tool_calls=[_call("c1", "product_preferences", {})], finish_reason="tool_calls"),
        _response(tool_calls=[_call("cf", "complete_analysis", _analysis_question())]),
        _response(content=json.dumps(_insight_question())),
        _response(content=json.dumps(_report_question())),
        _response(content=json.dumps(_quality_pass())),
    ]
    deps = _deps(responses)
    graph = build_graph(deps, checkpointer=InMemorySaver())
    result = graph.invoke(
        _state(mode="question", question="Which category leads revenue?"),
        {"configurable": {"thread_id": "run-q"}},
    )
    assert result["final_status"] == "completed"
    assert result["draft_report"]["mode"] == "question"
    assert result["draft_report"]["goals"]["product_preferences"]["status"] == "ok"
    assert result["draft_report"]["goals"]["market_basket"]["status"] == "not_requested"
    assert result["rendered"]["goals"]["product_preferences"]["status"] == "ok"


def test_insight_followup_loop_returns_to_data_analyst_and_completes():
    needs = [{"goal": "purchase_trends", "question": "Show trend.", "reason": "Missing trend evidence."}]
    responses = [
        _response(tool_calls=[_call("c1", "product_preferences", {})], finish_reason="tool_calls"),
        _response(tool_calls=[_call("cf", "complete_analysis", _analysis_question())]),
        _response(content=json.dumps(_insight_question(needs=needs))),
        _response(tool_calls=[_call("c2", "purchase_trends", {})], finish_reason="tool_calls"),
        _response(tool_calls=[_call("cf2", "complete_analysis", _analysis_question(include_trends=True))]),
        _response(content=json.dumps(_insight_question(include_trends=True))),
        _response(content=json.dumps(_report_question(include_trends=True))),
        _response(content=json.dumps(_quality_pass())),
    ]
    deps = _deps(responses)
    graph = build_graph(deps, checkpointer=InMemorySaver())
    result = graph.invoke(
        _state(mode="question", question="Which category leads revenue and what is the trend?"),
        {"configurable": {"thread_id": "run-followup"}},
    )
    assert result["final_status"] == "completed"
    assert result["budget"]["followup_count"] == 1
    assert result["draft_report"]["goals"]["purchase_trends"]["status"] == "ok"
    assert [call["request"].agent for call in deps.gateway.calls].count("data_analyst") == 4


def test_quality_revise_repair_loop_completes():
    responses = [
        _response(tool_calls=[_call(f"c{i}", name, {}) for i, name in enumerate(
            [
                "product_preferences",
                "seasonal_profile",
                "customer_segments",
                "purchase_trends",
                "detect_anomalies",
                "market_basket",
            ],
            start=1,
        )], finish_reason="tool_calls"),
        _response(tool_calls=[_call("cf", "complete_analysis", _analysis_full())]),
        _response(content=json.dumps(_insight_full())),
        _response(content=json.dumps(_report_full())),
        _response(content=json.dumps(_quality_revise())),
        _response(content=json.dumps(_report_full())),
        _response(content=json.dumps(_quality_pass())),
    ]
    deps = _deps(responses)
    graph = build_graph(deps, checkpointer=InMemorySaver())
    result = graph.invoke(_state(), {"configurable": {"thread_id": "run-quality"}})
    assert result["final_status"] == "completed"
    assert result["budget"]["repair_count"] >= 1
    assert result["quality_review"]["verdict"] == "pass"
    agents = [call["request"].agent for call in deps.gateway.calls]
    assert agents.count("report_generator") == 2
    assert agents.count("quality_checker") == 2


def test_validator_repair_loop_with_permissive_guardrail_engine():
    responses = [
        _response(tool_calls=[_call(f"c{i}", name, {}) for i, name in enumerate(
            [
                "product_preferences",
                "seasonal_profile",
                "customer_segments",
                "purchase_trends",
                "detect_anomalies",
                "market_basket",
            ],
            start=1,
        )], finish_reason="tool_calls"),
        _response(tool_calls=[_call("cf", "complete_analysis", _analysis_full())]),
        _response(content=json.dumps(_insight_full())),
        _response(content=json.dumps(_report_full(text="The value is 999."))),
        _response(content=json.dumps(_quality_pass())),
        _response(content=json.dumps(_report_full())),
        _response(content=json.dumps(_quality_pass())),
    ]
    deps = _deps(
        responses,
        hooks=RuntimeHooks(guardrail_engine=GuardrailEngine(), clock=lambda: 1.0),
    )
    graph = build_graph(deps, checkpointer=InMemorySaver())
    result = graph.invoke(_state(), {"configurable": {"thread_id": "run-validator-repair"}})
    assert result["final_status"] == "completed"
    assert result["validator_approved"] is True
    assert result["budget"]["repair_count"] >= 1
    agents = [call["request"].agent for call in deps.gateway.calls]
    assert agents.count("report_generator") == 2
    assert agents.count("quality_checker") == 2


def test_policy_refusal_cancel_recursion_limit_and_allowlists():
    deps = _deps([])
    graph = build_graph(deps, checkpointer=InMemorySaver())
    result = graph.invoke(
        _state(question="Delete all cancelled invoices and summarize revenue."),
        {"configurable": {"thread_id": "run-refuse"}},
    )
    assert result["final_status"] == "failed"
    assert result["error_code"] == "POLICY_ACTION_NOT_SUPPORTED"
    assert deps.gateway.calls == []

    off_topic = graph.invoke(
        _state(mode="question", question="What is the weather today?"),
        {"configurable": {"thread_id": "run-off-topic"}},
    )  # type: ignore[assignment]
    assert off_topic["final_status"] == "failed"
    assert off_topic["error_code"] == "OUT_OF_SCOPE_REQUEST"
    assert "only answer questions" in off_topic["error_message"]
    assert deps.gateway.calls == []

    cancelled = _deps([], hooks=RuntimeHooks(is_cancelled=lambda: True, clock=lambda: 1.0))
    graph_cancel = build_graph(cancelled, checkpointer=InMemorySaver())
    with pytest.raises(RunFailure) as exc:
        graph_cancel.invoke(_state(), {"configurable": {"thread_id": "run-cancel"}})
    assert exc.value.code == "CANCELLED"

    limited = _deps(_full_responses())
    graph_limited = build_graph(limited, checkpointer=InMemorySaver(), recursion_limit=2)
    with pytest.raises(GraphRecursionError):
        graph_limited.invoke(_state(), {"configurable": {"thread_id": "run-limit"}})

    names = [tool["function"]["name"] for tool in build_data_analyst_tool_schemas()]
    assert "complete_analysis" in names
    assert "finalize_report" not in names


@pytest.mark.parametrize(
    ("target", "previous"),
    [
        ("data_analyst", "input_guard"),
        ("evidence_gate", "data_analyst"),
        ("insight_generator", "evidence_gate"),
        ("report_generator", "insight_generator"),
        ("quality_checker", "report_generator"),
        ("deterministic_validator", "quality_checker"),
        ("renderer", "deterministic_validator"),
        ("finalize", "renderer"),
    ],
)
def test_cancel_before_each_graph_stage_stops_with_cancelled(target, previous):
    cancelled = {"value": False}

    def record_event(event):
        if event.get("event_type") == "node_completed" and event.get("node_name") == previous:
            cancelled["value"] = True

    hooks = RuntimeHooks(
        is_cancelled=lambda: cancelled["value"],
        record_event=record_event,
        clock=lambda: 1.0,
    )
    deps = _deps(_full_responses(), hooks=hooks)
    graph = build_graph(deps, checkpointer=InMemorySaver())
    with pytest.raises(RunFailure) as exc:
        graph.invoke(_state(), {"configurable": {"thread_id": f"cancel-{target}"}})
    assert exc.value.code == "CANCELLED"
    checkpoint = graph.get_state({"configurable": {"thread_id": f"cancel-{target}"}})
    assert checkpoint.values.get("final_status") != "completed"


def test_state_events_and_checkpoints_do_not_contain_reasoning_or_secrets():
    responses = _full_responses()
    responses[2].raw_usage["reasoning_content"] = "internal reasoning SECRET_COT"
    events = []
    hooks = RuntimeHooks(record_event=events.append, clock=lambda: 1.0)
    deps = _deps(responses, hooks=hooks)
    graph = build_graph(deps, checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "run-clean"}}
    result = graph.invoke(_state(), config)
    assert result["final_status"] == "completed"
    serialized = json.dumps(result, default=str) + json.dumps(events, default=str)
    checkpoint = graph.get_state(config)
    serialized += json.dumps(checkpoint.values, default=str)
    assert "reasoning_content" not in serialized
    assert "SECRET_COT" not in serialized
    assert "internal reasoning" not in serialized
    assert "postgresql://" not in serialized
