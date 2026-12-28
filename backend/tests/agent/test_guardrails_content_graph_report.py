from app.analytics_agent.contracts import GOAL_KEYS
from app.analytics_agent.guardrails import GuardrailContext, build_default_engine
from app.analytics_agent.guardrails.content import guard_insight, guard_quality
from app.analytics_agent.guardrails.graph import (
    guard_agent_handoff,
    guard_graph_loop,
    guard_route,
)
from app.analytics_agent.guardrails.report import guard_finalize, guard_report

DATASET = "retail_vn_online_retail_ii@1.0.0"


def _evidence():
    return {
        "ev_0001": {
            "id": "ev_0001",
            "tool_name": "product_preferences",
            "status": "ok",
            "payload": {
                "ok": True,
                "evidence_id": "ev_0001",
                "tool": "product_preferences",
                "scope": {"dataset_version": DATASET},
                "data": {"items": [{"name": "kitchen", "revenue_vnd": 100}], "item_count": 2},
                "meta": {},
            },
        }
    }


def _finding(text="Revenue is 100 VND across 2 items."):
    return {
        "text": text,
        "claims": [
            {"evidence_id": "ev_0001", "path": "/data/items/0/revenue_vnd"},
            {"evidence_id": "ev_0001", "path": "/data/item_count"},
        ],
    }


def _goal(status="ok"):
    return {
        "status": status,
        "summary": "Kitchen is leading.",
        "findings": [_finding()],
        "tables": [],
        "charts": [],
        "limitations": [],
    }


def _insight():
    return {
        "schema_version": "1.0",
        "goal_insights": {key: _goal() for key in GOAL_KEYS},
        "executive_summary": [_finding()],
        "methodology_notes": [],
        "limitations": [],
        "needs_more_evidence": [],
    }


def _report():
    return {
        "schema_version": "1.0",
        "mode": "question",
        "language": "en",
        "dataset_version": DATASET,
        "as_of_date": "2022-12-10",
        "executive_summary": [_finding()],
        "goals": {key: ({**_goal(), "status": "not_requested", "summary": "", "findings": []} if key != "product_preferences" else _goal()) for key in GOAL_KEYS},
        "methodology_notes": [],
        "limitations": [],
    }


def _ctx(**overrides):
    base = {
        "run_id": "run-1",
        "mode": "question",
        "language": "en",
        "dataset_version": DATASET,
        "as_of_date": "2022-12-10",
        "evidence_by_id": _evidence(),
    }
    base.update(overrides)
    return GuardrailContext(**base)


def test_content_guardrails_for_insight_and_quality():
    assert guard_insight(_ctx(), _insight()).decision == "allow"

    ungrounded = _insight()
    ungrounded["goal_insights"]["product_preferences"]["findings"][0]["text"] = (
        "Revenue is 999 VND across 2 items."
    )
    decision = guard_insight(_ctx(), ungrounded)
    assert decision.decision == "repair"
    assert decision.code == "INSIGHT_UNGROUNDED_NUMBER"

    secret = _insight()
    secret["methodology_notes"] = ["postgresql://u:p@host/db"]
    decision = guard_insight(_ctx(), secret)
    assert decision.decision == "block"
    assert decision.code == "GUARDRAIL_SECRET_LEAK_BLOCKED"

    assert (
        guard_quality(
            _ctx(),
            {"verdict": "pass", "score": 90, "summary": "good", "issues": []},
        ).decision
        == "allow"
    )
    invalid_quality = guard_quality(
        _ctx(),
        {
            "verdict": "pass",
            "score": 90,
            "summary": "good",
            "issues": [
                {
                    "id": "q_001",
                    "severity": "major",
                    "code": "UNSUPPORTED_CAUSAL_CLAIM",
                    "message": "needs route",
                }
            ],
        },
    )
    assert invalid_quality.decision == "repair"
    assert invalid_quality.code == "QUALITY_REVIEW_INVALID"

    pass_with_major = guard_quality(
        _ctx(),
        {
            "verdict": "pass",
            "score": 90,
            "summary": "good",
            "issues": [
                {
                    "id": "q_001",
                    "severity": "major",
                    "code": "UNSUPPORTED_CAUSAL_CLAIM",
                    "message": "needs repair",
                    "suggested_route": "report_generator",
                }
            ],
        },
    )
    assert pass_with_major.decision == "repair"
    assert pass_with_major.code == "QUALITY_REVIEW_INVALID"

    minor_revise = guard_quality(
        _ctx(),
        {
            "verdict": "revise",
            "score": 88,
            "summary": "Optional wording polish.",
            "issues": [
                {
                    "id": "q_001",
                    "severity": "minor",
                    "code": "MINOR_STYLE",
                    "message": "Polish wording.",
                }
            ],
        },
    )
    assert minor_revise.decision == "repair"
    assert minor_revise.code == "QUALITY_REVIEW_INVALID"

    secret_quality = guard_quality(
        _ctx(),
        {"verdict": "pass", "score": 90, "summary": "postgresql://u:p@host/db", "issues": []},
    )
    assert secret_quality.decision == "block"
    assert secret_quality.code == "GUARDRAIL_SECRET_LEAK_BLOCKED"


def test_report_and_finalize_guardrails():
    assert guard_report(_ctx(), _report()).decision == "allow"

    ungrounded = _report()
    ungrounded["goals"]["product_preferences"]["findings"][0]["text"] = (
        "Revenue is 999 VND across 2 items."
    )
    decision = guard_report(_ctx(), ungrounded)
    assert decision.decision == "repair"
    assert decision.code == "REPORT_UNGROUNDED_NUMBER"

    secret = _report()
    secret["methodology_notes"] = ["postgresql://u:p@host/db"]
    decision = guard_report(_ctx(), secret)
    assert decision.decision == "block"
    assert decision.code == "GUARDRAIL_SECRET_LEAK_BLOCKED"

    blocked = guard_finalize(_ctx(), {"validator_approved": False, "draft_report": _report()})
    assert blocked.decision == "block"
    assert blocked.code == "GUARDRAIL_FINALIZE_BLOCKED"

    assert (
        guard_finalize(_ctx(), {"validator_approved": True, "draft_report": _report()}).decision
        == "allow"
    )
    assert (
        guard_finalize(_ctx(), {"validator_approved": True, "draft_report": None}).code
        == "GUARDRAIL_FINALIZE_BLOCKED"
    )


def test_route_handoff_and_loop_limits_guardrails():
    assert (
        guard_route(
            _ctx(), {"from_node": "report_generator", "to_node": "quality_checker"}
        ).decision
        == "allow"
    )
    bad_route = guard_route(_ctx(), {"from_node": "input_guard", "to_node": "renderer"})
    assert bad_route.decision == "block"
    assert bad_route.code == "GUARDRAIL_ROUTE_BLOCKED"

    state = {
        "analysis": {"goal_status": {}},
        "insights": _insight(),
        "draft_report": _report(),
        "validator_approved": True,
    }
    assert (
        guard_agent_handoff(
            _ctx(), {"from_node": "insight_guard", "to_node": "report_generator", "state": state}
        ).decision
        == "allow"
    )
    missing = guard_agent_handoff(
        _ctx(), {"from_node": "insight_guard", "to_node": "report_generator", "state": {}}
    )
    assert missing.decision == "block"
    assert missing.code == "GUARDRAIL_ROUTE_BLOCKED"

    renderer_unapproved = guard_agent_handoff(
        _ctx(),
        {
            "from_node": "deterministic_validator",
            "to_node": "renderer",
            "state": {**state, "validator_approved": False},
        },
    )
    assert renderer_unapproved.decision == "block"
    assert renderer_unapproved.code == "GUARDRAIL_ROUTE_BLOCKED"

    assert guard_graph_loop(_ctx(), {}).decision == "allow"
    assert guard_graph_loop(_ctx(), {"cancelled": True}).code == "CANCELLED"
    assert guard_graph_loop(_ctx(), {"graph_steps": 61}).code == "GRAPH_STEP_LIMIT"
    assert guard_graph_loop(_ctx(), {"wall_seconds": 301}).code == "RUN_TIMEOUT"
    assert guard_graph_loop(_ctx(), {"input_tokens": 300001}).code == "TOKEN_BUDGET_EXCEEDED"
    assert guard_graph_loop(_ctx(), {"cost_usd": 0.06}).code == "COST_BUDGET_EXCEEDED"
    assert guard_graph_loop(_ctx(), {"model_turns": 33}).code == "BUDGET_EXHAUSTED"
    assert guard_graph_loop(_ctx(), {"tool_calls": 31}).code == "BUDGET_EXHAUSTED"
    assert guard_graph_loop(_ctx(), {"repair_count": 4}).code == "BUDGET_EXHAUSTED"
    assert guard_graph_loop(_ctx(), {"followup_count": 3}).code == "BUDGET_EXHAUSTED"
    assert guard_graph_loop(_ctx(), {"policy_violations": 3}).code == "POLICY_VIOLATION_LIMIT"


def test_default_engine_blocks_exit_criteria_cases():
    engine = build_default_engine()
    ctx = _ctx()

    tool_decision = engine.evaluate(
        "tool_pre", ctx, {"agent": "insight_generator", "tool": "run_sql", "args": {}}
    )
    assert tool_decision.decision == "block"
    assert tool_decision.code == "TOOL_NOT_ALLOWED_FOR_AGENT"

    error_ctx = _ctx(evidence_by_id={**_evidence(), "ev_0001": {**_evidence()["ev_0001"], "status": "error"}})
    evidence_decision = engine.evaluate(
        "evidence", error_ctx, {"evidence_id": "ev_0001", "path": "/data/item_count"}
    )
    assert evidence_decision.decision == "repair"
    assert evidence_decision.code == "REPORT_EVIDENCE_INVALID"

    ungrounded_insight = _insight()
    ungrounded_insight["goal_insights"]["product_preferences"]["findings"][0]["text"] = (
        "Revenue is 999 VND across 2 items."
    )
    insight_decision = engine.evaluate("insight", ctx, ungrounded_insight)
    assert insight_decision.decision == "repair"
    assert insight_decision.code == "INSIGHT_UNGROUNDED_NUMBER"

    ungrounded_report = _report()
    ungrounded_report["goals"]["product_preferences"]["findings"][0]["text"] = (
        "Revenue is 999 VND across 2 items."
    )
    report_decision = engine.evaluate("report", ctx, ungrounded_report)
    assert report_decision.decision == "repair"
    assert report_decision.code == "REPORT_UNGROUNDED_NUMBER"

    secret_report = _report()
    secret_report["methodology_notes"] = ["postgresql://u:p@host/db"]
    secret_decision = engine.evaluate("report", ctx, secret_report)
    assert secret_decision.decision == "block"
    assert secret_decision.code == "GUARDRAIL_SECRET_LEAK_BLOCKED"

    handoff_decision = engine.evaluate(
        "agent_handoff", ctx, {"from_node": "input_guard", "to_node": "renderer", "state": {}}
    )
    assert handoff_decision.decision == "block"
    assert handoff_decision.code == "GUARDRAIL_ROUTE_BLOCKED"

    finalize_decision = engine.evaluate("finalize", ctx, {"validator_approved": False})
    assert finalize_decision.decision == "block"
    assert finalize_decision.code == "GUARDRAIL_FINALIZE_BLOCKED"
