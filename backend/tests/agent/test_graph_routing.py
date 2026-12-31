import pytest

from app.analytics_agent.contracts import GOAL_KEYS, RunState
from app.analytics_agent.errors import RunFailure
from app.analytics_agent.graph.routing import (
    ROUTERS,
    quality_repair_route,
    repair_route_for_violations,
    route_after_data_analyst,
    route_after_evidence_gate,
    route_after_input_guard,
    route_after_insight,
    route_after_policy_refusal,
    route_after_quality,
    route_after_renderer,
    route_after_report,
    route_after_validator,
)
from app.analytics_agent.graph.state import (
    MAX_GUARDRAIL_EVENTS,
    MAX_ROUTE_HISTORY,
    append_guardrail_events,
    append_route_history,
    initial_state,
    merge_evidence_refs,
    state_to_run_state,
)
from app.analytics_agent.graph.wrapper import NodeRuntime, RuntimeHooks, wrap_node
from app.analytics_agent.guardrails import (
    GuardrailEngine,
    GuardrailContext,
    build_default_engine,
)
from app.analytics_agent.guardrails.graph import ROUTE_ALLOWLIST
from app.analytics_agent.observability import TraceContext

DATASET = "retail_vn_online_retail_ii@1.0.0"


def _state(**overrides):
    state = initial_state(
        run_id="run-1",
        user_id="user-1",
        mode="full",
        question="Analyze purchasing behavior for all six goals.",
        language="en",
        dataset_version=DATASET,
        as_of_date="2022-12-10",
    )
    state.update(overrides)
    return state


def _finding():
    return {
        "text": "Revenue is 100 VND.",
        "claims": [{"evidence_id": "ev_0001", "path": "/data/value"}],
    }


def _goal():
    return {
        "status": "ok",
        "summary": "Qualitative summary.",
        "findings": [_finding()],
        "tables": [],
        "charts": [],
        "limitations": [],
    }


def _analysis(goal_evidence=None, goal_status=None):
    return {
        "schema_version": "1.0",
        "goal_status": goal_status or {key: "ok" for key in GOAL_KEYS},
        "goal_evidence": goal_evidence or {key: ["ev_0001"] for key in GOAL_KEYS},
        "used_evidence_ids": ["ev_0001"],
        "unavailable_reasons": {},
        "followup_requests": [],
    }


def _insight(needs=None):
    return {
        "schema_version": "1.0",
        "goal_insights": {key: _goal() for key in GOAL_KEYS},
        "executive_summary": [_finding()],
        "methodology_notes": [],
        "limitations": ["This is a synthetic benchmark, not real Vietnamese consumer data."],
        "needs_more_evidence": needs or [],
    }


def _report():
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


def _quality(verdict="pass", issues=None):
    return {
        "schema_version": "1.0",
        "verdict": verdict,
        "score": 90,
        "summary": "review",
        "issues": issues or [],
    }


def _budget(**overrides):
    base = {
        "model_turns": 0,
        "tool_calls": 0,
        "repair_count": 0,
        "followup_count": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_usd": 0.0,
        "started_at": 0.0,
        "policy_violations": 0,
    }
    base.update(overrides)
    return base


def test_initial_state_roundtrip_and_reducers():
    state = _state()
    parsed = state_to_run_state(state)
    assert isinstance(parsed, RunState)
    assert parsed.request.run_id == "run-1"
    assert parsed.versions.graph_version == "graph-v2"
    assert parsed.current_node == "input_guard"

    assert merge_evidence_refs(["ev_0001"], ["ev_0001", "ev_0002"]) == [
        "ev_0001",
        "ev_0002",
    ]
    routes = [{"from_node": "input_guard", "to_node": "data_analyst", "reason_code": "ok"}]
    merged_routes = append_route_history(routes, routes)
    assert len(merged_routes) == 2
    for index in range(MAX_ROUTE_HISTORY + 20):
        routes = append_route_history(
            routes,
            [
                {
                    "from_node": "data_analyst",
                    "to_node": "evidence_gate",
                    "reason_code": f"r{index}",
                }
            ],
        )
    assert len(routes) == MAX_ROUTE_HISTORY
    assert routes[-1]["reason_code"] == f"r{MAX_ROUTE_HISTORY + 19}"

    events = [{"event_type": "node_started"} for _ in range(MAX_GUARDRAIL_EVENTS + 5)]
    bounded = append_guardrail_events([], events)
    assert len(bounded) == MAX_GUARDRAIL_EVENTS


def test_route_allowlist_and_core_routes():
    assert set(ROUTERS) == {
        "input_guard",
        "policy_refusal",
        "data_analyst",
        "evidence_gate",
        "insight_generator",
        "report_generator",
        "quality_checker",
        "deterministic_validator",
        "renderer",
    }

    assert route_after_input_guard(_state()) == "data_analyst"
    assert (
        route_after_input_guard(_state(plan={"goals": [], "focus": None, "policy_flags": ["write_intent"]}))
        == "policy_refusal"
    )
    assert (
        route_after_input_guard(
            _state(plan={"goals": [], "focus": None, "policy_flags": ["off_topic_intent"]})
        )
        == "policy_refusal"
    )
    assert (
        route_after_input_guard(
            _state(plan={"goals": [], "focus": None, "policy_flags": ["pii_intent"]})
        )
        == "policy_refusal"
    )
    assert (
        route_after_input_guard(
            _state(plan={"goals": [], "focus": None, "policy_flags": ["app_user_data_intent"]})
        )
        == "policy_refusal"
    )
    assert route_after_input_guard(_state(error_code="X")) == "fail"
    assert route_after_policy_refusal(_state()) == "renderer"
    assert route_after_policy_refusal(_state(error_code="X")) == "fail"

    assert route_after_data_analyst(_state(analysis=_analysis())) == "evidence_gate"
    assert route_after_data_analyst(_state()) == "data_analyst"
    assert route_after_data_analyst(_state(error_code="X")) == "fail"

    assert route_after_evidence_gate(_state(analysis=_analysis())) == "insight_generator"
    missing = _analysis(goal_evidence={key: [] for key in GOAL_KEYS})
    assert route_after_evidence_gate(_state(analysis=missing)) == "data_analyst"
    assert route_after_evidence_gate(_state(analysis=_analysis(), error_code="X")) == "fail"

    assert route_after_insight(_state(insights=_insight())) == "report_generator"
    assert route_after_insight(_state(insights=_insight(needs=[{"goal": "product_preferences", "question": "q", "reason": "r"}]))) == "data_analyst"
    allowed_followup = _state(
        insights=_insight(needs=[{"goal": "product_preferences", "question": "q", "reason": "r"}]),
        budget=_budget(followup_count=2),
    )
    assert route_after_insight(allowed_followup) == "data_analyst"
    exhausted = _state(
        insights=_insight(needs=[{"goal": "product_preferences", "question": "q", "reason": "r"}]),
        budget=_budget(followup_count=3),
    )
    assert route_after_insight(exhausted) == "fail"
    assert route_after_insight(_state()) == "insight_generator"

    assert route_after_report(_state(draft_report=_report())) == "quality_checker"
    assert route_after_report(_state()) == "report_generator"
    assert route_after_report(_state(error_code="X")) == "fail"

    assert route_after_quality(_state(quality_review=_quality("pass"))) == "deterministic_validator"
    revise = _quality(
        "revise",
        [
            {
                "id": "q_001",
                "severity": "major",
                "code": "UNSUPPORTED_CAUSAL_CLAIM",
                "message": "fix",
                "suggested_route": "report_generator",
            }
        ],
    )
    assert route_after_quality(_state(quality_review=revise)) == "report_generator"
    data_route = _quality(
        "revise",
        [
            {
                "id": "q_002",
                "severity": "major",
                "code": "MISSING_EVIDENCE",
                "message": "fix",
                "suggested_route": "data_analyst",
            }
        ],
    )
    assert route_after_quality(_state(quality_review=data_route)) == "data_analyst"
    assert route_after_quality(_state(quality_review=revise, budget=_budget(repair_count=3))) == "report_generator"
    assert route_after_quality(_state(quality_review=revise, budget=_budget(repair_count=4))) == "fail"
    assert route_after_quality(_state(quality_review=None)) == "quality_checker"

    approved = _state(draft_report=_report(), validator_approved=True)
    assert route_after_validator(approved) == "renderer"
    assert (
        route_after_validator(
            _state(
                draft_report=_report(),
                validation_violations=[
                    {"path": "report", "code": "REPORT_UNGROUNDED_NUMBER", "message": "bad"}
                ],
            )
        )
        == "report_generator"
    )
    assert (
        route_after_validator(
            _state(
                draft_report=_report(),
                validation_violations=[
                    {"path": "report", "code": "REPORT_EVIDENCE_INVALID", "message": "bad"}
                ],
            )
        )
        == "data_analyst"
    )
    assert (
        route_after_validator(
            _state(
                draft_report=_report(),
                validation_violations=[
                    {"path": "insight", "code": "INSIGHT_UNGROUNDED_NUMBER", "message": "bad"}
                ],
            )
        )
        == "insight_generator"
    )
    assert (
        route_after_validator(
            _state(
                draft_report=_report(),
                validation_violations=[
                    {"path": "report", "code": "REPORT_SCHEMA_INVALID", "message": "bad"}
                ],
                budget=_budget(repair_count=4),
            )
        )
        == "fail"
    )
    assert route_after_validator(_state(error_code="X")) == "fail"

    assert route_after_renderer(_state()) == "finalize"
    assert route_after_renderer(_state(error_code="X")) == "fail"

    for node, router in ROUTERS.items():
        if node == "input_guard":
            target = route_after_input_guard(_state(analysis=_analysis()))
        elif node == "policy_refusal":
            target = route_after_policy_refusal(_state())
        elif node == "data_analyst":
            target = route_after_data_analyst(_state(analysis=_analysis()))
        elif node == "evidence_gate":
            target = route_after_evidence_gate(_state(analysis=_analysis()))
        elif node == "insight_generator":
            target = route_after_insight(_state(insights=_insight()))
        elif node == "report_generator":
            target = route_after_report(_state(draft_report=_report()))
        elif node == "quality_checker":
            target = route_after_quality(_state(quality_review=_quality("pass")))
        elif node == "deterministic_validator":
            target = route_after_validator(_state(draft_report=_report(), validator_approved=True))
        else:
            target = route_after_renderer(_state())
        assert target in ROUTE_ALLOWLIST[node], (node, target)


def test_repair_and_quality_route_mapping():
    assert repair_route_for_violations([{"code": "INSIGHT_UNGROUNDED_NUMBER"}]) == "insight_generator"
    assert repair_route_for_violations([{"code": "REPORT_EVIDENCE_INVALID"}]) == "data_analyst"
    assert repair_route_for_violations([{"code": "GUARDRAIL_EVIDENCE_INVALID"}]) == "data_analyst"
    assert repair_route_for_violations([{"code": "REPORT_UNGROUNDED_NUMBER"}]) == "report_generator"
    assert repair_route_for_violations([]) == "report_generator"

    review = _quality(
        "revise",
        [
            {
                "id": "q_001",
                "severity": "major",
                "code": "X",
                "message": "x",
                "suggested_route": "insight_generator",
            },
            {
                "id": "q_002",
                "severity": "minor",
                "code": "Y",
                "message": "y",
                "suggested_route": "finalize",
            },
        ],
    )
    assert quality_repair_route(review) == "insight_generator"
    no_route = _quality("revise", [{"id": "q_001", "severity": "minor", "code": "X", "message": "x"}])
    assert quality_repair_route(no_route) == "report_generator"


class FakeTracer:
    def __init__(self):
        self.spans = []
        self.ended = []
        self.guardrails = []

    def start_span(self, ctx, name, **kwargs):
        handle = {"name": name, "ctx": ctx, "kwargs": kwargs}
        self.spans.append(handle)
        return handle

    def end_span(self, handle, **kwargs):
        self.ended.append({"handle": handle, "kwargs": kwargs})

    def record_guardrail(self, ctx, name, **kwargs):
        self.guardrails.append({"ctx": ctx, "name": name, "kwargs": kwargs})


def test_node_wrapper_events_traces_and_current_node():
    events = []
    tracer = FakeTracer()
    ctx = TraceContext(run_id="run-1", trace_id="trace-1", enabled=True)
    runtime = NodeRuntime(
        RuntimeHooks(
            record_event=events.append,
            tracer=tracer,
            trace_context=ctx,
            clock=lambda: 10.0,
        )
    )
    node = wrap_node(
        "data_analyst",
        lambda state: {"analysis": _analysis()},
        runtime=runtime,
        agent_name="data_analyst",
    )
    result = node(_state())
    assert result["current_node"] == "data_analyst"
    assert result["analysis"]["goal_status"]["product_preferences"] == "ok"
    assert [event["event_type"] for event in events] == ["node_started", "node_completed"]
    assert events[0]["node_name"] == "data_analyst"
    assert events[0]["agent_name"] == "data_analyst"
    assert tracer.spans[0]["name"] == "node.data_analyst"
    assert tracer.ended[0]["handle"]["name"] == "node.data_analyst"


def test_node_wrapper_cancel_timeout_and_budget_guards_and_guardrail_hook():
    called = []
    runtime = NodeRuntime(
        RuntimeHooks(is_cancelled=lambda: True, clock=lambda: 0.0)
    )
    node = wrap_node("data_analyst", lambda s: called.append(True) or {}, runtime=runtime)
    with pytest.raises(RunFailure) as exc:
        node(_state())
    assert exc.value.code == "CANCELLED"
    assert called == []

    timeout_runtime = NodeRuntime(RuntimeHooks(clock=lambda: 301.0))
    timeout_node = wrap_node(
        "data_analyst", lambda s: called.append(True) or {}, runtime=timeout_runtime
    )
    with pytest.raises(RunFailure) as exc:
        timeout_node(_state(budget=_budget(started_at=0.0)))
    assert exc.value.code == "RUN_TIMEOUT"
    assert called == []

    budget_runtime = NodeRuntime(RuntimeHooks(clock=lambda: 1.0))
    budget_node = wrap_node(
        "data_analyst", lambda s: called.append(True) or {}, runtime=budget_runtime
    )
    with pytest.raises(RunFailure) as exc:
        budget_node(_state(budget=_budget(model_turns=33)))
    assert exc.value.code == "BUDGET_EXHAUSTED"
    assert called == []

    events = []
    tracer = FakeTracer()
    engine = build_default_engine()
    hook_runtime = NodeRuntime(
        RuntimeHooks(
            record_event=events.append,
            tracer=tracer,
            trace_context=TraceContext(run_id="run-1", trace_id="trace-1", enabled=True),
            guardrail_engine=engine,
            clock=lambda: 0.0,
        )
    )
    decision = hook_runtime.evaluate_guardrail(
        "graph_loop", _state(), {"cancelled": False}
    )
    assert decision.decision == "allow"
    assert any(event["event_type"] == "guardrail_decision" for event in events)
    assert tracer.guardrails[0]["name"] == "guardrail.graph_loop"

    custom_engine = GuardrailEngine()
    custom_engine.register("report", "custom_allow", lambda ctx, payload: decision)
    hook_runtime.hooks.guardrail_engine = custom_engine
    decision2 = hook_runtime.evaluate_guardrail(
        "report",
        _state(),
        {"x": 1},
        context=GuardrailContext(run_id="run-1", node="report_generator", mode="full"),
    )
    assert decision2.decision == "allow"
