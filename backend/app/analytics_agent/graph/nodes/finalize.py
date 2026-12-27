"""Finalize node for validator-approved, rendered runs."""

from __future__ import annotations

from typing import Any

from ...errors import RunFailure
from ..wrapper import wrap_node
from . import NodeDeps, guardrail_context


def make_finalize_node(deps: NodeDeps):
    def _node(state: dict[str, Any]) -> dict[str, Any]:
        context = guardrail_context(state, deps, node="finalize")
        decision = deps.runtime.evaluate_guardrail("finalize", state, state, context=context)
        if decision.decision == "block":
            raise RunFailure(
                decision.code or "GUARDRAIL_FINALIZE_BLOCKED",
                decision.message or "Finalize requires a validator-approved report.",
            )
        return {
            "final_status": "completed",
            "error_code": None,
            "error_message": None,
        }

    return wrap_node("finalize", _node, runtime=deps.runtime)
