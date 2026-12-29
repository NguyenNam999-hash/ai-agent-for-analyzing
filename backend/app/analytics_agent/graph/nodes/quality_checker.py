"""Quality Checker Agent node."""

from __future__ import annotations

import json
from typing import Any

from ...contracts import QualityReview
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

MAX_QUALITY_TURNS = 4


def _feedback(decision: Any) -> str:
    violations = [
        item.model_dump() if hasattr(item, "model_dump") else dict(item)
        for item in (getattr(decision, "violations", []) or [])
    ]
    return (
        "Previous QualityReview failed validation. Fix every violation and return only the "
        "QualityReview JSON object. Violations: "
        + json.dumps(violations, ensure_ascii=False, default=str)[:4000]
    )


def make_quality_checker_node(deps: NodeDeps):
    def _node(state: dict[str, Any]) -> dict[str, Any]:
        budget = copy_budget(state)
        request = state.get("request") or {}
        evidence_ids = state.get("evidence_refs") or list(deps.evidence_by_id.keys())
        payload = {
            "request": request,
            "draft_report": state.get("draft_report"),
            "insights": state.get("insights"),
            "evidence": evidence_payloads(deps, list(evidence_ids)),
        }
        if state.get("quality_review"):
            payload["previous_quality_review"] = state.get("quality_review")
        messages = build_v2_messages("quality_checker", payload)
        context = guardrail_context(state, deps, node="quality_checker", agent="quality_checker")
        last_decision = None
        for _ in range(MAX_QUALITY_TURNS):
            response, _ = invoke_gateway(
                deps,
                state,
                budget,
                agent="quality_checker",
                messages=messages,
                tools=None,
                response_schema=QualityReview,
            )
            parsed = parse_structured(response)
            if parsed is None:
                budget["schema_retry_count"] = int(budget.get("schema_retry_count", 0) or 0) + 1
                messages.append({"role": "assistant", "content": response.content or ""})
                messages.append(
                    {
                        "role": "user",
                        "content": "Previous QualityReview output was not valid JSON. Return the QualityReview JSON object only.",
                    }
                )
                continue
            decision = deps.runtime.evaluate_guardrail(
                "quality", state, parsed, context=context
            )
            if decision.decision == "allow":
                verdict = parsed.get("verdict") if isinstance(parsed, dict) else getattr(parsed, "verdict", None)
                score = parsed.get("score") if isinstance(parsed, dict) else getattr(parsed, "score", None)
                issues = parsed.get("issues") if isinstance(parsed, dict) else getattr(parsed, "issues", None)
                issue_count = len(issues) if isinstance(issues, list) else 0
                if verdict in ("revise", "block"):
                    budget["repair_count"] = int(budget.get("repair_count", 0) or 0) + 1
                deps.runtime.emit_event(
                    "quality_review",
                    "quality_checker",
                    agent_name="quality_checker",
                    payload={
                        "verdict": verdict,
                        "score": score,
                        "issue_count": issue_count,
                    },
                )
                return {"quality_review": parsed, "budget": budget}
            if decision.decision == "block":
                raise RunFailure(
                    decision.code or "QUALITY_REVIEW_INVALID",
                    decision.message or "Quality review blocked by guardrails.",
                )
            last_decision = decision
            budget["schema_retry_count"] = int(budget.get("schema_retry_count", 0) or 0) + 1
            messages.append({"role": "assistant", "content": response.content or ""})
            messages.append({"role": "user", "content": _feedback(decision)})
        raise RunFailure(
            (last_decision.code if last_decision else None) or "QUALITY_REVIEW_INVALID",
            "Quality review failed validation after repair budget.",
        )

    return wrap_node("quality_checker", _node, runtime=deps.runtime, agent_name="quality_checker")
