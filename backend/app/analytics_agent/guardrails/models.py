"""Typed guardrail decisions, violations and audit events."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

GuardrailBoundary = Literal[
    "request",
    "input",
    "graph_start",
    "model_pre",
    "model_post",
    "tool_pre",
    "tool_post",
    "evidence",
    "agent_handoff",
    "graph_loop",
    "insight",
    "report",
    "quality",
    "finalize",
    "persistence",
    "observability",
]
GuardrailDecisionType = Literal["allow", "allow_with_flags", "redact", "repair", "block"]
GuardrailSeverity = Literal["info", "warning", "error", "critical"]


class GuardrailModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GuardrailViolation(GuardrailModel):
    path: str = Field(default="", max_length=300)
    code: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=800)
    hint: str | None = Field(default=None, max_length=800)


class GuardrailDecision(GuardrailModel):
    decision: GuardrailDecisionType = "allow"
    code: str | None = Field(default=None, max_length=64)
    severity: GuardrailSeverity = "info"
    message: str = Field(default="", max_length=800)
    violations: list[GuardrailViolation] = Field(default_factory=list, max_length=100)
    metadata: dict[str, Any] = Field(default_factory=dict)


class GuardrailEvent(GuardrailModel):
    boundary: GuardrailBoundary
    guardrail: str = Field(min_length=1, max_length=96)
    decision: GuardrailDecisionType
    code: str | None = Field(default=None, max_length=64)
    severity: GuardrailSeverity = "info"
    run_id: str | None = Field(default=None, max_length=64)
    node: str | None = Field(default=None, max_length=64)
    agent: str | None = Field(default=None, max_length=64)
    violations: list[GuardrailViolation] = Field(default_factory=list, max_length=100)
    metadata: dict[str, Any] = Field(default_factory=dict)


def allow_decision(
    message: str = "",
    *,
    metadata: dict[str, Any] | None = None,
) -> GuardrailDecision:
    return GuardrailDecision(
        decision="allow",
        severity="info",
        message=message,
        metadata=dict(metadata or {}),
    )


def flag_decision(
    code: str | None = None,
    message: str = "",
    violations: list[GuardrailViolation] | None = None,
    *,
    metadata: dict[str, Any] | None = None,
) -> GuardrailDecision:
    return GuardrailDecision(
        decision="allow_with_flags",
        code=code,
        severity="warning",
        message=message,
        violations=list(violations or []),
        metadata=dict(metadata or {}),
    )


def redact_decision(
    code: str | None = None,
    message: str = "",
    violations: list[GuardrailViolation] | None = None,
    *,
    metadata: dict[str, Any] | None = None,
) -> GuardrailDecision:
    return GuardrailDecision(
        decision="redact",
        code=code,
        severity="warning",
        message=message,
        violations=list(violations or []),
        metadata=dict(metadata or {}),
    )


def repair_decision(
    code: str | None = None,
    message: str = "",
    violations: list[GuardrailViolation] | None = None,
    *,
    metadata: dict[str, Any] | None = None,
) -> GuardrailDecision:
    return GuardrailDecision(
        decision="repair",
        code=code,
        severity="error",
        message=message,
        violations=list(violations or []),
        metadata=dict(metadata or {}),
    )


def block_decision(
    code: str | None = None,
    message: str = "",
    violations: list[GuardrailViolation] | None = None,
    *,
    metadata: dict[str, Any] | None = None,
) -> GuardrailDecision:
    return GuardrailDecision(
        decision="block",
        code=code,
        severity="critical",
        message=message,
        violations=list(violations or []),
        metadata=dict(metadata or {}),
    )
