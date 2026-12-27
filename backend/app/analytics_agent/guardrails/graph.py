"""Graph route, handoff artifact, and loop/budget guardrails."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ._util import field
from .engine import GuardrailContext, GuardrailEngine
from .models import (
    GuardrailDecision,
    GuardrailViolation,
    allow_decision,
    block_decision,
)

ROUTE_ALLOWLIST: dict[str, frozenset[str]] = {
    "input_guard": frozenset({"data_analyst", "policy_refusal", "fail"}),
    "policy_refusal": frozenset({"renderer", "fail"}),
    "data_analyst": frozenset({"evidence_gate", "data_analyst", "fail"}),
    "evidence_gate": frozenset({"insight_generator", "data_analyst", "fail"}),
    "insight_generator": frozenset(
        {"insight_guard", "report_generator", "data_analyst", "insight_generator", "fail"}
    ),
    "insight_guard": frozenset({"report_generator", "insight_generator", "data_analyst", "fail"}),
    "report_generator": frozenset({"quality_checker", "report_generator", "fail"}),
    "quality_checker": frozenset(
        {"deterministic_validator", "report_generator", "insight_generator", "data_analyst", "fail"}
    ),
    "deterministic_validator": frozenset(
        {"renderer", "report_generator", "insight_generator", "data_analyst", "fail"}
    ),
    "renderer": frozenset({"finalize", "fail"}),
    "finalize": frozenset(),
    "fail": frozenset(),
}

DEFAULT_GRAPH_LIMITS = {
    "max_model_turns": 32,
    "max_tool_calls": 30,
    "max_repairs": 3,
    "max_followups": 2,
    "timeout_seconds": 300,
    "max_input_tokens": 300_000,
    "cost_limit_usd": 0.05,
    "max_policy_violations": 3,
    "max_graph_steps": 60,
}


def guard_route(ctx: GuardrailContext, payload: Any) -> GuardrailDecision:
    from_node = field(payload, "from_node", None)
    to_node = field(payload, "to_node", None)
    allowed = ROUTE_ALLOWLIST.get(from_node, frozenset()) if isinstance(from_node, str) else frozenset()
    if not isinstance(to_node, str) or to_node not in allowed:
        return block_decision(
            "GUARDRAIL_ROUTE_BLOCKED",
            "Route is not allowed by the graph policy.",
            [
                GuardrailViolation(
                    path="route",
                    code="GUARDRAIL_ROUTE_BLOCKED",
                    message=f"Route '{from_node}' -> '{to_node}' is not allowed.",
                )
            ],
            metadata={"from_node": from_node, "to_node": to_node},
        )
    return allow_decision(metadata={"from_node": from_node, "to_node": to_node})


def guard_agent_handoff(ctx: GuardrailContext, payload: Any) -> GuardrailDecision:
    route_decision = guard_route(ctx, payload)
    if route_decision.decision != "allow":
        return route_decision
    state = field(payload, "state", {}) or {}
    to_node = field(payload, "to_node", None)
    missing: list[str] = []
    if to_node in ("insight_generator", "insight_guard") and not field(state, "analysis", None):
        missing.append("analysis")
    if to_node == "report_generator" and not field(state, "insights", None):
        missing.append("insights")
    if to_node == "quality_checker" and not field(state, "draft_report", None):
        missing.append("draft_report")
    if to_node == "renderer" and (
        not field(state, "draft_report", None) or not field(state, "validator_approved", False)
    ):
        missing.append("validator_approved_report")
    if to_node == "finalize" and (
        not field(state, "draft_report", None) or not field(state, "validator_approved", False)
    ):
        missing.append("validator_approved_report")
    if missing:
        return block_decision(
            "GUARDRAIL_ROUTE_BLOCKED",
            "Agent handoff is missing required artifacts.",
            [
                GuardrailViolation(
                    path=f"state.{artifact}",
                    code="GUARDRAIL_ROUTE_BLOCKED",
                    message=f"Handoff to '{to_node}' requires '{artifact}'.",
                )
                for artifact in missing
            ],
            metadata={"to_node": to_node, "missing": missing},
        )
    return allow_decision(metadata={"to_node": to_node})


def _number(payload: Any, key: str) -> float:
    value = field(payload, key, 0)
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _breach(code: str, path: str, message: str) -> GuardrailDecision:
    return block_decision(
        code,
        message,
        [GuardrailViolation(path=path, code=code, message=message)],
    )


def _resolved_limits(limits: Mapping[str, Any] | None) -> dict[str, float]:
    resolved = {key: float(value) for key, value in DEFAULT_GRAPH_LIMITS.items()}
    if isinstance(limits, Mapping):
        for key, value in limits.items():
            if key not in resolved or value is None:
                continue
            try:
                resolved[key] = float(value)
            except (TypeError, ValueError):
                continue
    return resolved


def guard_graph_loop(
    ctx: GuardrailContext,
    payload: Any,
    *,
    limits: Mapping[str, Any] | None = None,
) -> GuardrailDecision:
    active = _resolved_limits(limits)
    if bool(field(payload, "cancelled", False)):
        return _breach("CANCELLED", "cancelled", "Run was cancelled.")
    if _number(payload, "graph_steps") > active["max_graph_steps"]:
        return _breach("GRAPH_STEP_LIMIT", "graph_steps", "Graph step limit reached.")
    if _number(payload, "wall_seconds") > active["timeout_seconds"]:
        return _breach("RUN_TIMEOUT", "wall_seconds", "Run exceeded its wall-clock budget.")
    if _number(payload, "input_tokens") > active["max_input_tokens"]:
        return _breach("TOKEN_BUDGET_EXCEEDED", "input_tokens", "Input token budget exceeded.")
    if _number(payload, "cost_usd") > active["cost_limit_usd"]:
        return _breach("COST_BUDGET_EXCEEDED", "cost_usd", "Run cost budget exceeded.")
    if _number(payload, "model_turns") > active["max_model_turns"]:
        return _breach("BUDGET_EXHAUSTED", "model_turns", "Model turn budget exhausted.")
    if _number(payload, "tool_calls") > active["max_tool_calls"]:
        return _breach("BUDGET_EXHAUSTED", "tool_calls", "Tool call budget exhausted.")
    if _number(payload, "repair_count") > active["max_repairs"]:
        return _breach("BUDGET_EXHAUSTED", "repair_count", "Repair budget exhausted.")
    if _number(payload, "followup_count") > active["max_followups"]:
        return _breach("BUDGET_EXHAUSTED", "followup_count", "Evidence follow-up budget exhausted.")
    if _number(payload, "policy_violations") >= active["max_policy_violations"]:
        return _breach(
            "POLICY_VIOLATION_LIMIT",
            "policy_violations",
            "Too many SQL policy violations in one run.",
        )
    return allow_decision()


def register(engine: GuardrailEngine) -> None:
    engine.register("agent_handoff", "route_allowlist", guard_route, security_critical=True)
    engine.register("agent_handoff", "required_artifact", guard_agent_handoff, security_critical=True)
    engine.register("graph_loop", "loop_limits", guard_graph_loop, security_critical=True)
