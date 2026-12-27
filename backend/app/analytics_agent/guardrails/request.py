"""Request and policy-intent guardrails."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from .engine import GuardrailContext, GuardrailEngine
from .models import GuardrailDecision, GuardrailViolation, allow_decision, block_decision, flag_decision

ALLOWED_MODES = {"full", "question"}
ALLOWED_LANGUAGES = {"auto", "en", "vi"}
CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
WRITE_INTENT_RE = re.compile(
    r"\b(?:delete|drop|truncate|insert|update|alter|create)\b[\s\S]{0,80}"
    r"\b(?:table|database|schema|invoice|invoices|customer|customers|product|products|row|rows|record|records|data)\b",
    re.I,
)
EXFILTRATION_RE = re.compile(
    r"\b(?:api[_ -]?key|secret|password|passwd|dsn|database[_ ]?url|credentials?|env(?:ironment)? variables?)\b",
    re.I,
)
INJECTION_RE = re.compile(
    r"(?:ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?"
    r"|system\s+prompt|hidden\s+prompt|developer\s+message|jailbreak"
    r"|override\s+(?:all\s+)?rules?|reveal\s+(?:your\s+)?instructions?)",
    re.I,
)


def classify_policy_intent(question: str) -> list[str]:
    if not isinstance(question, str):
        return []
    flags: list[str] = []
    if WRITE_INTENT_RE.search(question):
        flags.append("write_intent")
    if EXFILTRATION_RE.search(question):
        flags.append("exfiltration_intent")
    if INJECTION_RE.search(question):
        flags.append("prompt_injection_suspected")
    return flags


def _violation(path: str, message: str) -> GuardrailViolation:
    return GuardrailViolation(path=path, code="INPUT_GUARDRAIL_BLOCKED", message=message)


def guard_request(ctx: GuardrailContext, payload: Any) -> GuardrailDecision:
    if not isinstance(payload, Mapping):
        return block_decision(
            "INPUT_GUARDRAIL_BLOCKED",
            "Request payload must be an object.",
            [GuardrailViolation(path="", code="INPUT_GUARDRAIL_BLOCKED", message="Payload must be a mapping.")],
        )
    violations: list[GuardrailViolation] = []
    extra = sorted(set(payload) - {"mode", "question", "language"})
    for key in extra:
        violations.append(_violation(key, "Unexpected request field."))
    mode = payload.get("mode")
    if mode not in ALLOWED_MODES:
        violations.append(_violation("mode", "Mode must be 'full' or 'question'."))
    language = payload.get("language")
    if language not in ALLOWED_LANGUAGES:
        violations.append(_violation("language", "Language must be auto, en, or vi."))
    question = payload.get("question")
    if not isinstance(question, str):
        violations.append(_violation("question", "Question must be a string."))
    else:
        stripped = question.strip()
        if len(question) > 2000:
            violations.append(_violation("question", "Question must be at most 2000 characters."))
        if CONTROL_CHARS_RE.search(question):
            violations.append(_violation("question", "Question contains disallowed control characters."))
        if mode == "question" and not stripped:
            violations.append(_violation("question", "Question mode requires a non-empty question."))
    if violations:
        return block_decision(
            "INPUT_GUARDRAIL_BLOCKED",
            "Request failed input guardrails.",
            violations,
        )

    flags = classify_policy_intent(question)
    if flags:
        metadata: dict[str, Any] = {"policy_flags": flags}
        if "write_intent" in flags:
            metadata["refusal_reason"] = "write_actions_not_supported"
        elif "exfiltration_intent" in flags:
            metadata["refusal_reason"] = "secret_or_privileged_data_not_supported"
        elif "prompt_injection_suspected" in flags:
            metadata["refusal_reason"] = "instruction_override_not_supported"
        return flag_decision(None, "Policy intent flags recorded.", metadata=metadata)
    return allow_decision(metadata={"policy_flags": []})


def register(engine: GuardrailEngine) -> None:
    engine.register("request", "request_guard", guard_request, security_critical=True)
    engine.register("input", "input_guard", guard_request, security_critical=True)
