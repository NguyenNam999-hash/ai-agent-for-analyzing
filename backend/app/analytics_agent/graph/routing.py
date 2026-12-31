"""Deterministic conditional routers for the v2 LangGraph."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..contracts import GOAL_KEYS, REPAIR_ROUTE_ALLOWLIST
from ..guardrails._util import field
from ..guardrails.graph import DEFAULT_GRAPH_LIMITS, ROUTE_ALLOWLIST

MAX_REPAIRS = DEFAULT_GRAPH_LIMITS["max_repairs"]
MAX_FOLLOWUPS = DEFAULT_GRAPH_LIMITS["max_followups"]


def _limit_int(limits: Mapping[str, Any] | None, key: str, default: int) -> int:
    if isinstance(limits, Mapping) and limits.get(key) is not None:
        try:
            return int(limits[key])
        except (TypeError, ValueError):
            return default
    return default


def _budget(state: Any) -> Any:
    return field(state, "budget", {}) or {}


def _repair_count(state: Any) -> int:
    try:
        return int(field(_budget(state), "repair_count", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _followup_count(state: Any) -> int:
    try:
        return int(field(_budget(state), "followup_count", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _has_error(state: Any) -> bool:
    return bool(field(state, "error_code", None))


def route_after_input_guard(state: Any) -> str:
    if _has_error(state):
        return "fail"
    plan = field(state, "plan", {}) or {}
    flags = set(field(plan, "policy_flags", []) or [])
    if flags & {
        "write_intent",
        "exfiltration_intent",
        "pii_intent",
        "app_user_data_intent",
        "off_topic_intent",
    }:
        return "policy_refusal"
    return "data_analyst"


def route_after_policy_refusal(state: Any) -> str:
    if _has_error(state):
        return "fail"
    return "renderer"


def route_after_data_analyst(state: Any) -> str:
    if _has_error(state):
        return "fail"
    if field(state, "analysis", None):
        return "evidence_gate"
    return "data_analyst"


def _missing_evidence(state: Any, analysis: Any) -> list[str]:
    request = field(state, "request", {}) or {}
    mode = field(request, "mode", "full")
    goal_status = field(analysis, "goal_status", {}) or {}
    goal_evidence = field(analysis, "goal_evidence", {}) or {}
    unavailable = field(analysis, "unavailable_reasons", {}) or {}
    missing: list[str] = []
    for key in GOAL_KEYS:
        status = field(goal_status, key, None)
        evidence_ids = field(goal_evidence, key, []) or []
        if status in ("ok", "partial"):
            if not evidence_ids:
                missing.append(key)
        elif status in ("insufficient_data", "not_supported"):
            if not field(unavailable, key, None) and not evidence_ids:
                missing.append(key)
        elif mode == "full":
            missing.append(key)
    return missing


def route_after_evidence_gate(state: Any) -> str:
    if _has_error(state):
        return "fail"
    analysis = field(state, "analysis", None)
    if not analysis:
        return "data_analyst"
    if _missing_evidence(state, analysis):
        return "data_analyst"
    return "insight_generator"


def route_after_insight(state: Any, *, limits: Mapping[str, Any] | None = None) -> str:
    if _has_error(state):
        return "fail"
    insights = field(state, "insights", None)
    if not insights:
        return "insight_generator"
    needs = field(insights, "needs_more_evidence", []) or []
    if needs:
        if _followup_count(state) <= _limit_int(limits, "max_followups", MAX_FOLLOWUPS):
            return "data_analyst"
        return "fail"
    return "report_generator"


def route_after_report(state: Any) -> str:
    if _has_error(state):
        return "fail"
    if field(state, "draft_report", None):
        return "quality_checker"
    return "report_generator"


def quality_repair_route(review: Any) -> str:
    if not review:
        return "report_generator"
    issues = field(review, "issues", []) or []
    for issue in issues:
        route = field(issue, "suggested_route", None)
        if isinstance(route, str) and route in REPAIR_ROUTE_ALLOWLIST:
            return route
    return "report_generator"


def route_after_quality(state: Any, *, limits: Mapping[str, Any] | None = None) -> str:
    if _has_error(state):
        return "fail"
    review = field(state, "quality_review", None)
    if not review:
        return "quality_checker"
    verdict = field(review, "verdict", None)
    if verdict == "pass":
        return "deterministic_validator"
    if verdict in ("revise", "block"):
        if _repair_count(state) > _limit_int(limits, "max_repairs", MAX_REPAIRS):
            return "fail"
        return quality_repair_route(review)
    return "fail"


def repair_route_for_violations(violations: list[Any] | None) -> str:
    codes = [str(field(item, "code", "") or "") for item in (violations or [])]
    if any(code.startswith("INSIGHT_") for code in codes):
        return "insight_generator"
    if any(code in {"REPORT_EVIDENCE_INVALID", "GUARDRAIL_EVIDENCE_INVALID"} for code in codes):
        return "data_analyst"
    return "report_generator"


def route_after_validator(state: Any, *, limits: Mapping[str, Any] | None = None) -> str:
    if _has_error(state):
        return "fail"
    approved = bool(field(state, "validator_approved", False))
    if approved and field(state, "draft_report", None):
        return "renderer"
    violations = field(state, "validation_violations", []) or []
    if _repair_count(state) > _limit_int(limits, "max_repairs", MAX_REPAIRS):
        return "fail"
    if violations:
        return repair_route_for_violations(violations)
    if not field(state, "draft_report", None):
        return "report_generator"
    return "fail"


def route_after_renderer(state: Any) -> str:
    if _has_error(state):
        return "fail"
    return "finalize"


ROUTERS = {
    "input_guard": route_after_input_guard,
    "policy_refusal": route_after_policy_refusal,
    "data_analyst": route_after_data_analyst,
    "evidence_gate": route_after_evidence_gate,
    "insight_generator": route_after_insight,
    "report_generator": route_after_report,
    "quality_checker": route_after_quality,
    "deterministic_validator": route_after_validator,
    "renderer": route_after_renderer,
}


def routers_with_limits(limits: Mapping[str, Any] | None) -> dict[str, Any]:
    if not isinstance(limits, Mapping) or not limits:
        return dict(ROUTERS)
    return {
        **ROUTERS,
        "insight_generator": lambda state: route_after_insight(state, limits=limits),
        "quality_checker": lambda state: route_after_quality(state, limits=limits),
        "deterministic_validator": lambda state: route_after_validator(state, limits=limits),
    }


__all__ = [
    "ROUTERS",
    "ROUTE_ALLOWLIST",
    "MAX_FOLLOWUPS",
    "MAX_REPAIRS",
    "quality_repair_route",
    "repair_route_for_violations",
    "route_after_data_analyst",
    "route_after_evidence_gate",
    "route_after_input_guard",
    "route_after_insight",
    "route_after_policy_refusal",
    "route_after_quality",
    "route_after_renderer",
    "route_after_report",
    "route_after_validator",
    "routers_with_limits",
]
