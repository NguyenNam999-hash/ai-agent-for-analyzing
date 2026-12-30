"""Input guard node."""

from __future__ import annotations

from typing import Any

from ...errors import RunFailure
from ..wrapper import wrap_node
from . import NodeDeps


def make_input_guard_node(deps: NodeDeps):
    def _node(state: dict[str, Any]) -> dict[str, Any]:
        request = state.get("request") or {}
        payload = {
            "mode": request.get("mode"),
            "question": request.get("question"),
            "language": request.get("language"),
        }
        decision = deps.runtime.evaluate_guardrail("input", state, payload)
        if decision.decision == "block":
            raise RunFailure(
                decision.code or "INPUT_GUARDRAIL_BLOCKED",
                decision.message or "Request failed input guardrails.",
            )
        plan = dict(state.get("plan") or {})
        plan["policy_flags"] = list(decision.metadata.get("policy_flags", []))
        requested_period = decision.metadata.get("requested_period")
        if isinstance(requested_period, dict):
            plan["requested_period"] = requested_period
        return {"plan": plan}

    return wrap_node("input_guard", _node, runtime=deps.runtime)
