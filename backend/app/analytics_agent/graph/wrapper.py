"""Common node wrapper: limits, events, trace spans and guardrail hooks."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..errors import RunFailure
from ..guardrails import GuardrailContext, GuardrailDecision, GuardrailEngine, build_default_engine
from ..guardrails._util import field as get_field
from ..guardrails.graph import guard_graph_loop
from ..observability import NoopTracer, TraceContext

NodeFn = Callable[[dict[str, Any]], dict[str, Any] | None]


@dataclass
class RuntimeHooks:
    is_cancelled: Callable[[], bool] | None = None
    record_event: Callable[[dict[str, Any]], None] | None = None
    tracer: Any = field(default_factory=NoopTracer)
    trace_context: TraceContext | None = None
    guardrail_engine: GuardrailEngine | None = None
    clock: Callable[[], float] = time.monotonic
    limits: dict[str, Any] | None = None


class NodeRuntime:
    def __init__(self, hooks: RuntimeHooks | None = None) -> None:
        self.hooks = hooks or RuntimeHooks()
        self._default_engine: GuardrailEngine | None = None

    def _engine(self) -> GuardrailEngine:
        if self.hooks.guardrail_engine is not None:
            return self.hooks.guardrail_engine
        if self._default_engine is None:
            self._default_engine = build_default_engine()
        return self._default_engine

    def _request(self, state: Any) -> Any:
        return get_field(state, "request", {}) or {}

    def _context(self, state: Any, node_name: str, agent_name: str | None = None) -> GuardrailContext:
        request = self._request(state)
        return GuardrailContext(
            run_id=get_field(request, "run_id", None),
            node=node_name,
            agent=agent_name,
            mode=get_field(request, "mode", None),
            language=get_field(request, "language", None),
            dataset_version=get_field(request, "dataset_version", None),
            as_of_date=get_field(request, "as_of_date", None),
        )

    def _limit_payload(self, state: Any) -> dict[str, Any]:
        budget = get_field(state, "budget", {}) or {}
        started_at = get_field(budget, "started_at", None)
        wall_seconds = 0.0
        if started_at is not None:
            try:
                wall_seconds = max(0.0, float(self.hooks.clock()) - float(started_at))
            except (TypeError, ValueError):
                wall_seconds = 0.0
        cancelled = bool(self.hooks.is_cancelled and self.hooks.is_cancelled())
        return {
            "cancelled": cancelled,
            "graph_steps": get_field(state, "graph_steps", 0) or 0,
            "wall_seconds": wall_seconds,
            "model_turns": get_field(budget, "model_turns", 0) or 0,
            "tool_calls": get_field(budget, "tool_calls", 0) or 0,
            "repair_count": get_field(budget, "repair_count", 0) or 0,
            "followup_count": get_field(budget, "followup_count", 0) or 0,
            "input_tokens": get_field(budget, "input_tokens", 0) or 0,
            "cost_usd": get_field(budget, "cost_usd", 0.0) or 0.0,
            "policy_violations": get_field(budget, "policy_violations", 0) or 0,
        }

    def check_limits(self, state: Any, node_name: str, agent_name: str | None = None) -> None:
        payload = self._limit_payload(state)
        context = self._context(state, node_name, agent_name)
        decision = guard_graph_loop(context, payload, limits=self.hooks.limits)
        if decision.decision == "block":
            raise RunFailure(
                decision.code or "GUARDRAIL_ERROR",
                decision.message or "Node execution blocked by guardrails.",
            )

    def emit_event(
        self,
        event_type: str,
        node_name: str,
        *,
        agent_name: str | None = None,
        code: str | None = None,
        decision: str | None = None,
        severity: str | None = None,
        elapsed_ms: int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        self._emit_event(
            event_type,
            node_name,
            agent_name=agent_name,
            code=code,
            decision=decision,
            severity=severity,
            elapsed_ms=elapsed_ms,
            payload=payload,
        )

    def _emit_event(
        self,
        event_type: str,
        node_name: str,
        *,
        agent_name: str | None = None,
        code: str | None = None,
        decision: str | None = None,
        severity: str | None = None,
        elapsed_ms: int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        if self.hooks.record_event is None:
            return
        event: dict[str, Any] = {
            "event_type": event_type,
            "node_name": node_name,
            "agent_name": agent_name,
            "code": code,
            "decision": decision,
            "severity": severity,
            "elapsed_ms": elapsed_ms,
        }
        if payload:
            event["payload"] = payload
        try:
            self.hooks.record_event(event)
        except Exception:
            pass

    def execute(self, node_name: str, state: dict[str, Any], fn: NodeFn, *, agent_name: str | None = None) -> dict[str, Any]:
        self.check_limits(state, node_name, agent_name)
        started = self.hooks.clock()
        self._emit_event("node_started", node_name, agent_name=agent_name)
        span = None
        if self.hooks.tracer is not None and self.hooks.trace_context is not None:
            try:
                span = self.hooks.tracer.start_span(
                    self.hooks.trace_context,
                    f"node.{node_name}",
                    metadata={"node": node_name, "agent": agent_name},
                )
            except Exception:
                span = None
        try:
            result = fn(state)
            self.check_limits(state, node_name, agent_name)
            patch = dict(result or {})
            patch.setdefault("current_node", node_name)
            patch.setdefault("graph_steps", int(state.get("graph_steps", 0) or 0) + 1)
            elapsed_ms = int((self.hooks.clock() - started) * 1000)
            self._emit_event(
                "node_completed",
                node_name,
                agent_name=agent_name,
                elapsed_ms=elapsed_ms,
            )
            if span is not None:
                try:
                    self.hooks.tracer.end_span(
                        span,
                        output={"node": node_name, "status": "completed"},
                        metadata={"node": node_name, "elapsed_ms": elapsed_ms},
                    )
                except Exception:
                    pass
            return patch
        except RunFailure as exc:
            elapsed_ms = int((self.hooks.clock() - started) * 1000)
            self._emit_event(
                "error",
                node_name,
                agent_name=agent_name,
                code=exc.code,
                severity="error",
                elapsed_ms=elapsed_ms,
            )
            if span is not None:
                try:
                    self.hooks.tracer.end_span(
                        span,
                        output={"node": node_name, "status": "failed", "code": exc.code},
                        metadata={"node": node_name, "status": "error", "code": exc.code},
                    )
                except Exception:
                    pass
            raise
        except Exception:
            elapsed_ms = int((self.hooks.clock() - started) * 1000)
            self._emit_event(
                "error",
                node_name,
                agent_name=agent_name,
                code="NODE_EXECUTION_FAILED",
                severity="error",
                elapsed_ms=elapsed_ms,
            )
            if span is not None:
                try:
                    self.hooks.tracer.end_span(
                        span,
                        output={"node": node_name, "status": "failed"},
                        metadata={"node": node_name, "status": "error"},
                    )
                except Exception:
                    pass
            raise

    def evaluate_guardrail(
        self,
        boundary: str,
        state: Any,
        payload: Any = None,
        *,
        context: GuardrailContext | None = None,
    ) -> GuardrailDecision:
        started = self.hooks.clock()
        ctx = context or self._context(state, get_field(state, "current_node", "unknown") or "unknown")
        decision = self._engine().evaluate(boundary, ctx, payload)  # type: ignore[arg-type]
        elapsed_ms = int((self.hooks.clock() - started) * 1000)
        self._emit_event(
            "guardrail_decision",
            ctx.node or "unknown",
            agent_name=ctx.agent,
            code=decision.code,
            decision=decision.decision,
            severity=decision.severity,
            elapsed_ms=elapsed_ms,
            payload={"boundary": boundary, "violation_count": len(decision.violations)},
        )
        if self.hooks.tracer is not None and self.hooks.trace_context is not None:
            try:
                self.hooks.tracer.record_guardrail(
                    self.hooks.trace_context,
                    f"guardrail.{boundary}",
                    boundary=boundary,
                    decision=decision.decision,
                    code=decision.code,
                    severity=decision.severity,
                    violations=[item.model_dump() for item in decision.violations],
                    metadata={"node": ctx.node, "agent": ctx.agent},
                    elapsed_ms=elapsed_ms,
                )
            except Exception:
                pass
        return decision


def wrap_node(
    node_name: str,
    fn: NodeFn,
    *,
    runtime: NodeRuntime,
    agent_name: str | None = None,
) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def wrapped(state: dict[str, Any]) -> dict[str, Any]:
        return runtime.execute(node_name, state, fn, agent_name=agent_name)

    wrapped.__name__ = f"node_{node_name}"
    return wrapped
