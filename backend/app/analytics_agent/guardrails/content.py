"""Insight and quality-review content guardrails."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from ..contracts import QualityReview
from ..validator import Violation, validate_insight_set
from ._util import field
from .engine import GuardrailContext, GuardrailEngine
from .models import (
    GuardrailDecision,
    GuardrailViolation,
    allow_decision,
    block_decision,
    repair_decision,
)
from .patterns import find_cot_artifacts, find_secret_leaks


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


def guard_insight(ctx: GuardrailContext, payload: Any) -> GuardrailDecision:
    raw = payload
    if isinstance(payload, Mapping) and "goal_insights" not in payload and "insight" in payload:
        raw = payload["insight"]
    evidence = dict(ctx.evidence_by_id) if ctx.evidence_by_id else {}
    _, violations = validate_insight_set(
        raw,
        run_mode=ctx.mode or "question",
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
            "Insight output contains secret-like content.",
            converted,
        )
    if any(item.code == "GUARDRAIL_PII_BLOCKED" for item in violations):
        return block_decision(
            "GUARDRAIL_PII_BLOCKED",
            "Insight output contains personal data or customer identifiers.",
            converted,
        )
    return repair_decision(
        violations[0].code,
        "Insight set failed validation.",
        converted,
    )


def guard_quality(ctx: GuardrailContext, payload: Any) -> GuardrailDecision:
    raw = payload
    if isinstance(payload, Mapping) and "verdict" not in payload and "quality_review" in payload:
        raw = payload["quality_review"]
    if isinstance(raw, QualityReview):
        review = raw
    else:
        try:
            review = QualityReview.model_validate(raw)
        except ValidationError as exc:
            violations = [
                GuardrailViolation(
                    path="quality." + ".".join(str(part) for part in error.get("loc", ())),
                    code="QUALITY_REVIEW_INVALID",
                    message=str(error.get("msg", "Invalid quality review.")),
                )
                for error in exc.errors()[:20]
            ]
            return repair_decision(
                "QUALITY_REVIEW_INVALID",
                "Quality review failed schema validation.",
                violations,
            )
    text_parts = [review.summary] + [issue.message for issue in review.issues]
    text = " ".join(text_parts)
    if find_secret_leaks(text, ctx.secret_values):
        return block_decision(
            "GUARDRAIL_SECRET_LEAK_BLOCKED",
            "Quality review contains secret-like content.",
            [
                GuardrailViolation(
                    path="quality",
                    code="GUARDRAIL_SECRET_LEAK_BLOCKED",
                    message="Secret or credential-like token detected in quality review.",
                )
            ],
        )
    if find_cot_artifacts(text):
        return repair_decision(
            "QUALITY_REVIEW_INVALID",
            "Quality review contains reasoning/chain-of-thought artifacts.",
            [
                GuardrailViolation(
                    path="quality",
                    code="QUALITY_REVIEW_INVALID",
                    message="Remove meta-reasoning text from quality review.",
                )
            ],
        )
    if review.verdict == "pass" and any(
        issue.severity in ("major", "critical") for issue in review.issues
    ):
        return repair_decision(
            "QUALITY_REVIEW_INVALID",
            "pass verdict cannot contain major/critical issues.",
            [
                GuardrailViolation(
                    path="quality.verdict",
                    code="QUALITY_REVIEW_INVALID",
                    message="Use revise/block when major or critical issues exist.",
                )
            ],
        )
    if review.verdict == "revise" and not review.issues:
        return repair_decision(
            "QUALITY_REVIEW_INVALID",
            "revise verdict requires at least one issue.",
            [
                GuardrailViolation(
                    path="quality.issues",
                    code="QUALITY_REVIEW_INVALID",
                    message="Add a structured issue or use pass.",
                )
            ],
        )
    if review.verdict in ("revise", "block") and not any(
        issue.severity in ("major", "critical") for issue in review.issues
    ):
        return repair_decision(
            "QUALITY_REVIEW_INVALID",
            f"{review.verdict} verdict requires at least one major or critical issue.",
            [
                GuardrailViolation(
                    path="quality.issues",
                    code="QUALITY_REVIEW_INVALID",
                    message="Reserve revise/block for major or critical issues; use pass for minor polish.",
                )
            ],
        )
    return allow_decision(metadata={"verdict": review.verdict, "score": review.score})


def register(engine: GuardrailEngine) -> None:
    engine.register("insight", "insight_guard", guard_insight, security_critical=True)
    engine.register("quality", "quality_guard", guard_quality, security_critical=True)
