from app.analytics_agent.guardrails import (
    GuardrailContext,
    GuardrailEngine,
    GuardrailEvent,
    GuardrailViolation,
    allow_decision,
    block_decision,
    flag_decision,
    redact_decision,
    repair_decision,
)


class RecordingRecorder:
    def __init__(self):
        self.events: list[GuardrailEvent] = []

    def record(self, event: GuardrailEvent) -> None:
        self.events.append(event)


class BrokenRecorder:
    def record(self, event: GuardrailEvent) -> None:
        raise RuntimeError("disk full")


def test_decision_precedence_and_violation_merge():
    engine = GuardrailEngine()
    engine.register("report", "allow", lambda ctx, payload: allow_decision())
    engine.register("report", "flag", lambda ctx, payload: flag_decision("FLAG", "warning"))
    engine.register(
        "report",
        "repair",
        lambda ctx, payload: repair_decision(
            "REPAIR",
            "fix report",
            [GuardrailViolation(path="report.x", code="REPAIR", message="bad")],
        ),
    )
    engine.register(
        "report",
        "redact",
        lambda ctx, payload: redact_decision(
            "REDACT",
            "masked",
            [GuardrailViolation(path="report.y", code="REDACT", message="secret")],
        ),
    )
    engine.register("report", "block", lambda ctx, payload: block_decision("BLOCK", "blocked"))

    decision = engine.evaluate("report", GuardrailContext(), {})
    assert decision.decision == "block"
    assert decision.code == "BLOCK"
    assert decision.severity == "critical"
    assert {violation.code for violation in decision.violations} == {"REPAIR", "REDACT"}

    no_block = GuardrailEngine()
    no_block.register("report", "allow", lambda ctx, payload: allow_decision())
    no_block.register("report", "redact", lambda ctx, payload: redact_decision("REDACT", "masked"))
    no_block.register("report", "repair", lambda ctx, payload: repair_decision("REPAIR", "fix"))
    assert no_block.evaluate("report", GuardrailContext(), {}).decision == "repair"


def test_rule_exception_fails_closed_except_observability():
    engine = GuardrailEngine()

    def broken(ctx, payload):
        raise RuntimeError("boom")

    engine.register("report", "broken", broken)
    blocked = engine.evaluate("report", GuardrailContext(), {})
    assert blocked.decision == "block"
    assert blocked.code == "GUARDRAIL_ERROR"
    assert blocked.metadata["guardrail"] == "broken"

    engine.register("observability", "broken_obs", broken)
    obs = engine.evaluate("observability", GuardrailContext(), {})
    assert obs.decision == "allow_with_flags"
    assert obs.code == "GUARDRAIL_ERROR"
    assert obs.metadata["guardrail"] == "broken_obs"


def test_shadow_mode_only_downgrades_non_security_rules():
    engine = GuardrailEngine(guardrail_mode="shadow")
    engine.register(
        "report",
        "heuristic",
        lambda ctx, payload: block_decision("HEURISTIC_BLOCK", "would block"),
        security_critical=False,
    )
    shadowed = engine.evaluate("report", GuardrailContext(), {})
    assert shadowed.decision == "allow_with_flags"
    assert shadowed.code == "HEURISTIC_BLOCK"
    assert shadowed.metadata["shadowed"] is True
    assert shadowed.metadata["shadowed_decision"] == "block"

    engine.register(
        "report",
        "security",
        lambda ctx, payload: block_decision("SECURITY_BLOCK", "blocked"),
        security_critical=True,
    )
    enforced = engine.evaluate("report", GuardrailContext(), {})
    assert enforced.decision == "block"
    assert enforced.code == "SECURITY_BLOCK"


def test_recorder_receives_events_and_recorder_failure_blocks_non_observability():
    recorder = RecordingRecorder()
    engine = GuardrailEngine(recorder=recorder)
    engine.register("report", "ok", lambda ctx, payload: allow_decision())
    engine.register("report", "block", lambda ctx, payload: block_decision("BAD", "bad"))
    result = engine.evaluate("report", GuardrailContext(run_id="r1", node="report_generator"), {})
    assert result.decision == "block"
    assert [event.decision for event in recorder.events] == ["allow", "block"]
    assert all(event.run_id == "r1" for event in recorder.events)

    broken = GuardrailEngine(recorder=BrokenRecorder())
    broken.register("report", "ok", lambda ctx, payload: allow_decision())
    blocked = broken.evaluate("report", GuardrailContext(), {})
    assert blocked.decision == "block"
    assert blocked.code == "GUARDRAIL_PERSISTENCE_INVALID"

    broken.register("observability", "ok_obs", lambda ctx, payload: allow_decision())
    obs = broken.evaluate("observability", GuardrailContext(), {})
    assert obs.decision == "allow"
