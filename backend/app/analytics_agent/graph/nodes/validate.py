"""Deterministic evidence gate and report validator nodes."""

from __future__ import annotations

from typing import Any

from ...validator import validate_report_v2
from ..wrapper import wrap_node
from . import NodeDeps, copy_budget, guardrail_context


def make_evidence_gate_node(deps: NodeDeps):
    def _node(state: dict[str, Any]) -> dict[str, Any]:
        return {}

    return wrap_node("evidence_gate", _node, runtime=deps.runtime)


def make_validator_node(deps: NodeDeps):
    def _node(state: dict[str, Any]) -> dict[str, Any]:
        budget = copy_budget(state)
        request = state.get("request") or {}
        raw_report = state.get("draft_report")
        if not raw_report:
            budget["repair_count"] = int(budget.get("repair_count", 0) or 0) + 1
            return {
                "validator_approved": False,
                "validation_violations": [
                    {"path": "report", "code": "REPORT_GOAL_MISSING", "message": "No draft report."}
                ],
                "budget": budget,
            }
        plan = state.get("plan") or {}
        requested_period = plan.get("requested_period") if isinstance(plan, dict) else None
        document, violations = validate_report_v2(
            raw_report,
            run_mode=request.get("mode", "full"),
            language=request.get("language", "en"),
            dataset_version=request.get("dataset_version", deps.dataset_version),
            as_of_date=request.get("as_of_date", deps.as_of_date),
            evidence_by_id=dict(deps.evidence_by_id),
            secret_values=deps.secret_values,
            requested_period=requested_period if isinstance(requested_period, dict) else None,
        )
        if violations:
            budget["repair_count"] = int(budget.get("repair_count", 0) or 0) + 1
            return {
                "draft_report": raw_report,
                "validator_approved": False,
                "validation_violations": [item.to_dict() for item in violations],
                "budget": budget,
            }
        assert document is not None
        return {
            "draft_report": document.model_dump(mode="json"),
            "validator_approved": True,
            "validation_violations": [],
            "budget": budget,
        }

    return wrap_node("deterministic_validator", _node, runtime=deps.runtime)
