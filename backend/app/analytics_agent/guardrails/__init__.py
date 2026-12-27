"""v2 deterministic guardrail engine and boundary rules."""

from .engine import (
    GuardrailContext,
    GuardrailEngine,
    GuardrailEventRecorder,
    GuardrailMode,
    NoopRecorder,
    RegisteredGuardrail,
)
from .models import (
    GuardrailBoundary,
    GuardrailDecision,
    GuardrailDecisionType,
    GuardrailEvent,
    GuardrailModel,
    GuardrailSeverity,
    GuardrailViolation,
    allow_decision,
    block_decision,
    flag_decision,
    redact_decision,
    repair_decision,
)


def build_default_engine(
    *,
    recorder: GuardrailEventRecorder | None = None,
    guardrail_mode: GuardrailMode = "enforce",
) -> GuardrailEngine:
    """Build an engine with all v2 boundary guardrails registered."""
    from . import content, evidence, graph, model, report, request, tool

    engine = GuardrailEngine(recorder=recorder, guardrail_mode=guardrail_mode)
    request.register(engine)
    model.register(engine)
    tool.register(engine)
    evidence.register(engine)
    content.register(engine)
    graph.register(engine)
    report.register(engine)
    return engine
