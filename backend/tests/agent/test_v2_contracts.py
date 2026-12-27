import pytest
from pydantic import ValidationError

from app.analytics_agent.contracts import (
    AGENT_TOOL_ALLOWLIST,
    COMPLETE_ANALYSIS_TOOL,
    GOAL_KEYS,
    REPAIR_ROUTE_ALLOWLIST,
    TOOL_ARG_MODELS,
    V2_TOOL_ARG_MODELS,
    AnalysisComplete,
    EvidenceRequest,
    InsightSet,
    QualityIssue,
    QualityReview,
    RunBudgetState,
    RunPlanState,
    RunRequestState,
    RunState,
    RunVersionsState,
)

DATASET = "retail_vn_online_retail_ii@1.0.0"


def _goal_report(status="ok", finding=True):
    return {
        "status": status,
        "summary": "Qualitative summary.",
        "findings": (
            [
                {
                    "text": "Revenue is 100 VND.",
                    "claims": [{"evidence_id": "ev_0001", "path": "/data/items/0/revenue_vnd"}],
                }
            ]
            if finding
            else []
        ),
        "tables": [],
        "charts": [],
        "limitations": [],
    }


def _analysis_complete():
    return {
        "schema_version": "1.0",
        "goal_status": {key: "ok" for key in GOAL_KEYS},
        "goal_evidence": {key: ["ev_0001"] for key in GOAL_KEYS},
        "used_evidence_ids": ["ev_0001"],
        "unavailable_reasons": {},
        "followup_requests": [],
    }


def _insight_set():
    return {
        "schema_version": "1.0",
        "goal_insights": {key: _goal_report() for key in GOAL_KEYS},
        "executive_summary": [
            {
                "text": "Revenue is 100 VND.",
                "claims": [{"evidence_id": "ev_0001", "path": "/data/items/0/revenue_vnd"}],
            }
        ],
        "methodology_notes": ["Definitions match the dataset."],
        "limitations": [],
        "needs_more_evidence": [],
    }


def _request_state():
    return RunRequestState(
        run_id="run-1",
        user_id="user-1",
        mode="full",
        question="Analyze all six goals.",
        language="en",
        dataset_version=DATASET,
        as_of_date="2022-12-10",
    )


def test_analysis_complete_accepts_six_goals_and_rejects_extra_or_bad_values():
    parsed = AnalysisComplete.model_validate(_analysis_complete())
    assert set(parsed.goal_status.model_dump()) == set(GOAL_KEYS)
    assert parsed.goal_evidence.product_preferences == ["ev_0001"]

    extra = _analysis_complete()
    extra["unexpected"] = True
    with pytest.raises(ValidationError):
        AnalysisComplete.model_validate(extra)

    bad_status = _analysis_complete()
    bad_status["goal_status"]["product_preferences"] = "done"
    with pytest.raises(ValidationError):
        AnalysisComplete.model_validate(bad_status)

    bad_evidence = _analysis_complete()
    bad_evidence["goal_evidence"]["product_preferences"] = ["evidence-1"]
    with pytest.raises(ValidationError):
        AnalysisComplete.model_validate(bad_evidence)


def test_insight_set_contract_requires_all_goals_and_bounds_evidence_requests():
    parsed = InsightSet.model_validate(_insight_set())
    assert set(parsed.goal_insights.model_dump()) == set(GOAL_KEYS)
    assert parsed.goal_insights.product_preferences.status == "ok"

    missing_goal = _insight_set()
    missing_goal["goal_insights"].pop("market_basket")
    with pytest.raises(ValidationError):
        InsightSet.model_validate(missing_goal)

    extra = _insight_set()
    extra["unexpected"] = None
    with pytest.raises(ValidationError):
        InsightSet.model_validate(extra)

    too_many = _insight_set()
    too_many["needs_more_evidence"] = [
        {"goal": "product_preferences", "question": "q", "reason": "r"} for _ in range(6)
    ]
    with pytest.raises(ValidationError):
        InsightSet.model_validate(too_many)

    parsed_request = EvidenceRequest.model_validate(
        {"goal": "purchase_trends", "question": "Compare 2021 and 2022.", "reason": "Missing follow-up."}
    )
    assert parsed_request.goal == "purchase_trends"


def test_quality_review_enforces_routes_for_major_and_critical_issues():
    review = QualityReview.model_validate(
        {
            "schema_version": "1.0",
            "verdict": "pass",
            "score": 92,
            "summary": "Looks good.",
            "issues": [],
        }
    )
    assert review.verdict == "pass"
    assert set(REPAIR_ROUTE_ALLOWLIST) == {"report_generator", "insight_generator", "data_analyst"}

    minor_issue = QualityIssue.model_validate(
        {
            "id": "q_001",
            "severity": "minor",
            "code": "STYLE",
            "goal": "product_preferences",
            "path": "report.goals.product_preferences.findings[0].text",
            "message": "Minor wording issue.",
        }
    )
    assert minor_issue.suggested_route is None

    with pytest.raises(ValidationError):
        QualityIssue.model_validate(
            {
                "id": "q_002",
                "severity": "major",
                "code": "UNSUPPORTED_CAUSAL_CLAIM",
                "goal": "purchase_trends",
                "path": "report.goals.purchase_trends",
                "message": "Missing route.",
            }
        )

    valid_major = QualityIssue.model_validate(
        {
            "id": "q_002",
            "severity": "major",
            "code": "UNSUPPORTED_CAUSAL_CLAIM",
            "goal": "purchase_trends",
            "path": "report.goals.purchase_trends",
            "message": "Repair report wording.",
            "suggested_route": "report_generator",
        }
    )
    assert valid_major.suggested_route == "report_generator"

    with pytest.raises(ValidationError):
        QualityIssue.model_validate(
            {
                "id": "q_003",
                "severity": "major",
                "code": "UNSUPPORTED_CAUSAL_CLAIM",
                "goal": "purchase_trends",
                "path": "report.goals.purchase_trends",
                "message": "Invalid route.",
                "suggested_route": "finalize",
            }
        )

    with pytest.raises(ValidationError):
        QualityReview.model_validate(
            {
                "schema_version": "1.0",
                "verdict": "pass",
                "score": 101,
                "summary": "Bad score.",
                "issues": [],
            }
        )


def test_run_state_accepts_defaults_and_rejects_unknown_stage():
    state = RunState(
        request=_request_state(),
        versions=RunVersionsState(),
        budget=RunBudgetState(),
        plan=RunPlanState(),
    )
    assert state.current_node == "input_guard"
    assert state.route_history == []
    assert state.versions.graph_version == "graph-v2"
    assert state.budget.model_turns == 0

    with pytest.raises(ValidationError):
        RunState(
            request=_request_state(),
            versions=RunVersionsState(),
            budget=RunBudgetState(),
            plan=RunPlanState(),
            current_node="not_a_real_node",
        )


def test_agent_tool_allowlist_keeps_v1_tools_unchanged():
    analyst = set(AGENT_TOOL_ALLOWLIST["data_analyst"])
    assert COMPLETE_ANALYSIS_TOOL == "complete_analysis"
    assert COMPLETE_ANALYSIS_TOOL in analyst
    assert {
        "get_dataset_semantics",
        "run_sql",
        "product_preferences",
        "seasonal_profile",
        "customer_segments",
        "purchase_trends",
        "detect_anomalies",
        "market_basket",
    } <= analyst
    for agent in ("insight_generator", "report_generator", "quality_checker"):
        assert set(AGENT_TOOL_ALLOWLIST[agent]) == set()

    assert COMPLETE_ANALYSIS_TOOL not in TOOL_ARG_MODELS
    assert V2_TOOL_ARG_MODELS[COMPLETE_ANALYSIS_TOOL] is AnalysisComplete
    assert all(name in V2_TOOL_ARG_MODELS for name in TOOL_ARG_MODELS)
