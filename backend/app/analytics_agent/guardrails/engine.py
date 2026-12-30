"""Deterministic guardrail engine with fail-closed/fail-open boundaries."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Protocol

from .models import (
    GuardrailBoundary,
    GuardrailDecision,
    GuardrailDecisionType,
    GuardrailEvent,
    GuardrailViolation,
    allow_decision,
    block_decision,
    flag_decision,
)

GuardrailMode = str  # "enforce" | "shadow" (validated by callers/config)
GuardrailRuleFn = Callable[["GuardrailContext", Any], GuardrailDecision]

_PRECEDENCE: dict[GuardrailDecisionType, int] = {
    "allow": 0,
    "allow_with_flags": 1,
    "redact": 2,
    "repair": 3,
    "block": 4,
}


@dataclass(slots=True)
class GuardrailContext:
    run_id: str | None = None
    node: str | None = None
    agent: str | None = None
    mode: str | None = None
    language: str | None = None
    guardrail_mode: GuardrailMode | None = None
    evidence_by_id: Mapping[str, Mapping[str, Any]] | None = None
    dataset_version: str | None = None
    as_of_date: str | None = None
    secret_values: tuple[str, ...] = ()
    allowed_model_aliases: Mapping[str, frozenset[str]] | None = None
    max_result_bytes: int = 65536
    requested_period: Mapping[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class GuardrailEventRecorder(Protocol):
    def record(self, event: GuardrailEvent) -> None: ...


class NoopRecorder:
    def record(self, event: GuardrailEvent) -> None:
        return None


@dataclass(slots=True)
class RegisteredGuardrail:
    name: str
    boundary: GuardrailBoundary
    rule: GuardrailRuleFn
    security_critical: bool = True


class GuardrailEngine:
    def __init__(
        self,
        *,
        recorder: GuardrailEventRecorder | None = None,
        guardrail_mode: GuardrailMode = "enforce",
    ) -> None:
        self.recorder: GuardrailEventRecorder = recorder or NoopRecorder()
        self.guardrail_mode = guardrail_mode
        self._rules: dict[GuardrailBoundary, list[RegisteredGuardrail]] = {}

    def register(
        self,
        boundary: GuardrailBoundary,
        name: str,
        rule: GuardrailRuleFn,
        *,
        security_critical: bool = True,
    ) -> None:
        self._rules.setdefault(boundary, []).append(
            RegisteredGuardrail(
                name=name,
                boundary=boundary,
                rule=rule,
                security_critical=security_critical,
            )
        )

    def evaluate(
        self,
        boundary: GuardrailBoundary,
        ctx: GuardrailContext,
        payload: Any = None,
    ) -> GuardrailDecision:
        rules = self._rules.get(boundary, [])
        if not rules:
            return allow_decision()
        effective_mode = ctx.guardrail_mode or self.guardrail_mode
        decisions: list[GuardrailDecision] = []
        for rule in rules:
            decision = self._run_rule(rule, ctx, payload, boundary)
            if (
                effective_mode == "shadow"
                and not rule.security_critical
                and decision.decision in ("block", "repair", "redact")
            ):
                decision = flag_decision(
                    decision.code,
                    decision.message,
                    violations=decision.violations,
                    metadata={
                        **decision.metadata,
                        "shadowed": True,
                        "shadowed_decision": decision.decision,
                        "guardrail": rule.name,
                    },
                )
            recorder_failed = False
            try:
                self.recorder.record(
                    GuardrailEvent(
                        boundary=boundary,
                        guardrail=rule.name,
                        decision=decision.decision,
                        code=decision.code,
                        severity=decision.severity,
                        run_id=ctx.run_id,
                        node=ctx.node,
                        agent=ctx.agent,
                        violations=decision.violations,
                        metadata=decision.metadata,
                    )
                )
            except Exception:
                recorder_failed = True
            if recorder_failed and boundary != "observability":
                decision = block_decision(
                    "GUARDRAIL_PERSISTENCE_INVALID",
                    "Guardrail event recording failed.",
                    metadata={"guardrail": rule.name},
                )
            decisions.append(decision)
        return self._combine(decisions)

    def _run_rule(
        self,
        rule: RegisteredGuardrail,
        ctx: GuardrailContext,
        payload: Any,
        boundary: GuardrailBoundary,
    ) -> GuardrailDecision:
        try:
            decision = rule.rule(ctx, payload)
            if not isinstance(decision, GuardrailDecision):
                raise TypeError("guardrail rule must return GuardrailDecision")
            return decision
        except Exception as exc:
            if boundary == "observability":
                return flag_decision(
                    "GUARDRAIL_ERROR",
                    "Observability guardrail failed; continuing.",
                    metadata={"guardrail": rule.name, "error_type": type(exc).__name__},
                )
            return block_decision(
                "GUARDRAIL_ERROR",
                "Guardrail internal error.",
                metadata={"guardrail": rule.name, "error_type": type(exc).__name__},
            )

    @staticmethod
    def _combine(decisions: list[GuardrailDecision]) -> GuardrailDecision:
        if not decisions:
            return allow_decision()
        top = max(decisions, key=lambda decision: _PRECEDENCE[decision.decision])
        if top.decision == "allow":
            return top
        violations: list[GuardrailViolation] = []
        seen: set[tuple[str, str, str]] = set()
        for decision in decisions:
            for violation in decision.violations:
                key = (violation.path, violation.code, violation.message)
                if key not in seen:
                    seen.add(key)
                    violations.append(violation)
        metadata: dict[str, Any] = {}
        for decision in decisions:
            metadata.update(decision.metadata)
        metadata.update(top.metadata)
        code = top.code
        if code is None:
            for decision in decisions:
                if decision.decision == top.decision and decision.code:
                    code = decision.code
                    break
        return top.model_copy(
            update={"violations": violations, "metadata": metadata, "code": code}
        )
