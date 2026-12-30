"""Report validation/content and finalize guardrails."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..validator import Violation, validate_report_v2
from ._util import field
from .engine import GuardrailContext, GuardrailEngine
from .models import (
    GuardrailDecision,
    GuardrailViolation,
    allow_decision,
    block_decision,
    repair_decision,
)


def _as_guardrail_violations(violations: list[Violation]) -> list[GuardrailViolation]:
    return [
        GuardrailViolation(
            path=item.path,
            code=item.code,
            message=item.message,
            hint=item.hint,
        )
        for item in violations
    ]


def guard_report(ctx: GuardrailContext, payload: Any) -> GuardrailDecision:
    raw = payload
    if isinstance(payload, Mapping) and "schema_version" not in payload and "report" in payload:
        raw = payload["report"]
    mode = ctx.mode or field(raw, "mode", "question")
    language = ctx.language or field(raw, "language", "en")
    dataset_version = ctx.dataset_version or field(raw, "dataset_version", "")
    as_of_date = ctx.as_of_date or field(raw, "as_of_date", "")
    evidence = dict(ctx.evidence_by_id) if ctx.evidence_by_id else {}
    _, violations = validate_report_v2(
        raw,
        run_mode=mode,
        language=language,
        dataset_version=dataset_version,
        as_of_date=as_of_date,
        evidence_by_id=evidence,
        secret_values=ctx.secret_values,
        requested_period=ctx.requested_period,
    )
    if not violations:
        return allow_decision()
    converted = _as_guardrail_violations(violations)
    if any(item.code == "GUARDRAIL_SECRET_LEAK_BLOCKED" for item in violations):
        return block_decision(
            "GUARDRAIL_SECRET_LEAK_BLOCKED",
            "Report contains secret-like content.",
            converted,
        )
    if any(item.code == "GUARDRAIL_PII_BLOCKED" for item in violations):
        return block_decision(
            "GUARDRAIL_PII_BLOCKED",
            "Report contains personal data or customer identifiers.",
            converted,
        )
    return repair_decision(
        violations[0].code,
        "Report failed validation.",
        converted,
    )


def guard_finalize(ctx: GuardrailContext, payload: Any) -> GuardrailDecision:
    approved = field(payload, "validator_approved", False) is True
    draft = field(payload, "draft_report", None)
    if not approved or draft is None:
        missing = "validator_approved" if not approved else "draft_report"
        return block_decision(
            "GUARDRAIL_FINALIZE_BLOCKED",
            "Finalize requires a validator-approved report.",
            [
                GuardrailViolation(
                    path=missing,
                    code="GUARDRAIL_FINALIZE_BLOCKED",
                    message="Report must be approved by deterministic validation before finalize.",
                )
            ],
        )
    return allow_decision()


def register(engine: GuardrailEngine) -> None:
    engine.register("report", "report_guard", guard_report, security_critical=True)
    engine.register("finalize", "finalize_guard", guard_finalize, security_critical=True)
