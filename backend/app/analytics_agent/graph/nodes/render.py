"""Deterministic renderer node."""

from __future__ import annotations

from typing import Any

from ...contracts import ReportDocument
from ...errors import RunFailure
from ...renderer import render_report
from ..wrapper import wrap_node
from . import NodeDeps, guardrail_context


def make_renderer_node(deps: NodeDeps):
    def _node(state: dict[str, Any]) -> dict[str, Any]:
        context = guardrail_context(state, deps, node="renderer")
        decision = deps.runtime.evaluate_guardrail("finalize", state, state, context=context)
        if decision.decision == "block":
            raise RunFailure(
                decision.code or "GUARDRAIL_FINALIZE_BLOCKED",
                decision.message or "Finalize requires a validator-approved report.",
            )
        raw_report = state.get("draft_report")
        if not raw_report:
            raise RunFailure("GUARDRAIL_FINALIZE_BLOCKED", "No draft report is available to render.")
        document = ReportDocument.model_validate(raw_report)
        rendered, markdown = render_report(document, deps.evidence_by_id)
        return {
            "draft_report": document.model_dump(mode="json"),
            "rendered": rendered,
            "report_markdown": markdown,
        }

    return wrap_node("renderer", _node, runtime=deps.runtime)
