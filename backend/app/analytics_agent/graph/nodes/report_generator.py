"""Report Generator Agent node."""

from __future__ import annotations

import json
from typing import Any

from ...contracts import ReportDocument
from ...errors import RunFailure
from ...prompts import build_v2_messages
from ..wrapper import wrap_node
from . import (
    NodeDeps,
    copy_budget,
    evidence_payloads,
    guardrail_context,
    invoke_gateway,
    parse_structured,
)

MAX_REPORT_TURNS = 4


def _feedback(decision: Any) -> str:
    violations = [
        item.model_dump() if hasattr(item, "model_dump") else dict(item)
        for item in (getattr(decision, "violations", []) or [])
    ]
    return (
        "Previous ReportDocument failed validation. Fix every violation using existing evidence "
        "and return only the ReportDocument JSON object. Violations: "
        + json.dumps(violations, ensure_ascii=False, default=str)[:4000]
    )


def make_report_generator_node(deps: NodeDeps):
    def _node(state: dict[str, Any]) -> dict[str, Any]:
        budget = copy_budget(state)
        request = state.get("request") or {}
        insights = state.get("insights") or {}
        evidence_ids = state.get("evidence_refs") or list(deps.evidence_by_id.keys())
        payload = {
            "request": request,
            "insights": insights,
            "evidence": evidence_payloads(deps, list(evidence_ids)),
        }
        requested_period = (state.get("plan") or {}).get("requested_period")
        if isinstance(requested_period, dict):
            payload["requested_period"] = requested_period
        if state.get("quality_review"):
            payload["quality_review"] = state.get("quality_review")
        if state.get("validation_violations"):
            payload["validation_violations"] = state.get("validation_violations")
        messages = build_v2_messages("report_generator", payload)
        context = guardrail_context(state, deps, node="report_generator", agent="report_generator")
        last_decision = None
        for _ in range(MAX_REPORT_TURNS):
            response, _ = invoke_gateway(
                deps,
                state,
                budget,
                agent="report_generator",
                messages=messages,
                tools=None,
                response_schema=ReportDocument,
            )
            parsed = parse_structured(response)
            if parsed is None:
                budget["schema_retry_count"] = int(budget.get("schema_retry_count", 0) or 0) + 1
                messages.append({"role": "assistant", "content": response.content or ""})
                messages.append(
                    {
                        "role": "user",
                        "content": "Previous ReportDocument output was not valid JSON. Return the ReportDocument JSON object only.",
                    }
                )
                continue
            decision = deps.runtime.evaluate_guardrail(
                "report", state, parsed, context=context
            )
            if decision.decision == "allow":
                return {
                    "draft_report": parsed,
                    "validator_approved": False,
                    "validation_violations": [],
                    "budget": budget,
                }
            if decision.decision == "block":
                raise RunFailure(
                    decision.code or "REPORT_VALIDATION_FAILED",
                    decision.message or "Draft report blocked by guardrails.",
                )
            last_decision = decision
            budget["schema_retry_count"] = int(budget.get("schema_retry_count", 0) or 0) + 1
            messages.append({"role": "assistant", "content": response.content or ""})
            messages.append({"role": "user", "content": _feedback(decision)})
        raise RunFailure(
            (last_decision.code if last_decision else None) or "REPORT_VALIDATION_FAILED",
            "Report generation failed validation after repair budget.",
        )

    return wrap_node("report_generator", _node, runtime=deps.runtime, agent_name="report_generator")
