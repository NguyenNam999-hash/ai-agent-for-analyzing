"""Evidence, tool-result and persistence guardrails."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from ..validator import resolve_pointer
from ._util import field, serialize_value
from .engine import GuardrailContext, GuardrailEngine
from .models import (
    GuardrailDecision,
    GuardrailViolation,
    allow_decision,
    block_decision,
    repair_decision,
)
from .patterns import (
    find_cot_artifacts,
    find_pii_leaks,
    find_pii_leaks_in_data,
    find_secret_leaks,
)

EVIDENCE_ID_RE = re.compile(r"^ev_\d{4,}$")


def _is_scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def guard_evidence_citation(ctx: GuardrailContext, payload: Any) -> GuardrailDecision:
    evidence_id = field(payload, "evidence_id", None) or field(payload, "id", None)
    path = field(payload, "path", None)
    expect_array = bool(field(payload, "expect_array_objects", False))
    evidence_by_id = field(payload, "evidence_by_id", None) or ctx.evidence_by_id or {}
    violations: list[GuardrailViolation] = []
    record = None
    if isinstance(evidence_by_id, Mapping):
        record = evidence_by_id.get(evidence_id) if isinstance(evidence_id, str) else None
    if record is None:
        violations.append(
            GuardrailViolation(
                path=str(evidence_id or "evidence_id"),
                code="REPORT_EVIDENCE_INVALID",
                message=f"Evidence '{evidence_id}' does not exist in this run.",
            )
        )
    else:
        record_map = record if isinstance(record, Mapping) else {}
        if record_map.get("status") != "ok":
            violations.append(
                GuardrailViolation(
                    path=str(evidence_id),
                    code="REPORT_EVIDENCE_INVALID",
                    message=f"Evidence '{evidence_id}' is not a successful result.",
                )
            )
        if ctx.run_id and record_map.get("run_id") not in (None, ctx.run_id):
            violations.append(
                GuardrailViolation(
                    path=str(evidence_id),
                    code="REPORT_EVIDENCE_INVALID",
                    message=f"Evidence '{evidence_id}' belongs to another run.",
                )
            )
    if not isinstance(path, str) or not (path == "/data" or path.startswith("/data/")):
        violations.append(
            GuardrailViolation(
                path="path",
                code="REPORT_EVIDENCE_INVALID",
                message="Evidence path must point inside /data.",
                hint="Use paths like /data/top_by_revenue/0/revenue_vnd.",
            )
        )
    elif record is not None and isinstance(record, Mapping):
        payload_map = record.get("payload")
        try:
            value = resolve_pointer(payload_map, path)
        except (KeyError, TypeError, IndexError):
            violations.append(
                GuardrailViolation(
                    path="path",
                    code="REPORT_EVIDENCE_INVALID",
                    message=f"Path '{path}' does not resolve in evidence '{evidence_id}'.",
                )
            )
        else:
            if expect_array:
                if not isinstance(value, list) or not value or not all(isinstance(item, dict) for item in value):
                    violations.append(
                        GuardrailViolation(
                            path="path",
                            code="REPORT_RENDER_SPEC_INVALID",
                            message=f"Path '{path}' must resolve to a non-empty array of objects.",
                        )
                    )
            elif not _is_scalar(value):
                violations.append(
                    GuardrailViolation(
                        path="path",
                        code="REPORT_EVIDENCE_INVALID",
                        message=f"Claim path '{path}' must resolve to a scalar value.",
                    )
                )
        scope = payload_map.get("scope") if isinstance(payload_map, Mapping) else None
        if (
            ctx.dataset_version
            and isinstance(scope, Mapping)
            and scope.get("dataset_version")
            and scope.get("dataset_version") != ctx.dataset_version
        ):
            violations.append(
                GuardrailViolation(
                    path="scope.dataset_version",
                    code="GUARDRAIL_EVIDENCE_INVALID",
                    message="Evidence dataset scope does not match this run.",
                )
            )
        pii_findings = find_pii_leaks_in_data(payload_map)
        if pii_findings:
            violations.append(
                GuardrailViolation(
                    path=str(evidence_id),
                    code="GUARDRAIL_PII_BLOCKED",
                    message="Evidence contains customer-level identifiers or personal data.",
                )
            )
    if violations:
        code = violations[0].code
        if any(v.code == "GUARDRAIL_EVIDENCE_INVALID" for v in violations):
            code = "GUARDRAIL_EVIDENCE_INVALID"
        return repair_decision(
            code,
            "Evidence citation failed guardrails.",
            violations,
            metadata={"evidence_id": evidence_id},
        )
    return allow_decision(metadata={"evidence_id": evidence_id, "path": path})


def guard_tool_result(ctx: GuardrailContext, payload: Any) -> GuardrailDecision:
    if isinstance(payload, Mapping) and isinstance(payload.get("payload"), Mapping):
        envelope: Any = payload["payload"]
    else:
        envelope = payload
    if not isinstance(envelope, Mapping):
        return repair_decision(
            "GUARDRAIL_EVIDENCE_INVALID",
            "Tool result must be an object envelope.",
            [
                GuardrailViolation(
                    path="",
                    code="GUARDRAIL_EVIDENCE_INVALID",
                    message="Tool result envelope is not a mapping.",
                )
            ],
        )
    ok = envelope.get("ok")
    if not isinstance(ok, bool):
        return repair_decision(
            "GUARDRAIL_EVIDENCE_INVALID",
            "Tool result envelope is missing boolean ok.",
            [
                GuardrailViolation(
                    path="ok",
                    code="GUARDRAIL_EVIDENCE_INVALID",
                    message="Tool result must include boolean 'ok'.",
                )
            ],
        )
    pii_findings = find_pii_leaks_in_data(envelope)
    if pii_findings:
        return block_decision(
            "GUARDRAIL_PII_BLOCKED",
            "Tool result contains customer-level identifiers or personal data.",
            [
                GuardrailViolation(
                    path="data",
                    code="GUARDRAIL_PII_BLOCKED",
                    message=f"PII/identifier data detected in tool result: {', '.join(pii_findings)}.",
                )
            ],
        )
    serialized = serialize_value(envelope)
    if len(serialized.encode("utf-8")) > ctx.max_result_bytes:
        return repair_decision(
            "SQL_RESULT_TOO_LARGE",
            "Tool result exceeds the configured payload limit.",
            [
                GuardrailViolation(
                    path="",
                    code="SQL_RESULT_TOO_LARGE",
                    message="Tool result payload exceeds configured limit.",
                )
            ],
            metadata={"max_result_bytes": ctx.max_result_bytes},
        )
    if find_secret_leaks(serialized, ctx.secret_values):
        return block_decision(
            "GUARDRAIL_SECRET_LEAK_BLOCKED",
            "Tool result contains secret-like content.",
            [
                GuardrailViolation(
                    path="",
                    code="GUARDRAIL_SECRET_LEAK_BLOCKED",
                    message="Secret or credential-like token detected in tool result.",
                )
            ],
        )
    scope = envelope.get("scope")
    if (
        ctx.dataset_version
        and isinstance(scope, Mapping)
        and scope.get("dataset_version")
        and scope.get("dataset_version") != ctx.dataset_version
    ):
        return repair_decision(
            "GUARDRAIL_EVIDENCE_INVALID",
            "Tool result dataset scope does not match this run.",
            [
                GuardrailViolation(
                    path="scope.dataset_version",
                    code="GUARDRAIL_EVIDENCE_INVALID",
                    message="Tool result scope mismatch.",
                )
            ],
        )
    if ok:
        evidence_id = envelope.get("evidence_id")
        if not isinstance(evidence_id, str) or not EVIDENCE_ID_RE.match(evidence_id):
            return repair_decision(
                "GUARDRAIL_EVIDENCE_INVALID",
                "Successful tool result is missing a valid evidence_id.",
                [
                    GuardrailViolation(
                        path="evidence_id",
                        code="GUARDRAIL_EVIDENCE_INVALID",
                        message="Successful tool result requires evidence_id like ev_0001.",
                    )
                ],
            )
        if not envelope.get("tool") or "data" not in envelope:
            return repair_decision(
                "GUARDRAIL_EVIDENCE_INVALID",
                "Successful tool result is missing tool/data fields.",
                [
                    GuardrailViolation(
                        path="",
                        code="GUARDRAIL_EVIDENCE_INVALID",
                        message="Successful tool result requires tool and data fields.",
                    )
                ],
            )
    else:
        error = envelope.get("error")
        if not isinstance(error, Mapping) or not error.get("code"):
            return repair_decision(
                "GUARDRAIL_EVIDENCE_INVALID",
                "Error tool result is missing a structured error code.",
                [
                    GuardrailViolation(
                        path="error",
                        code="GUARDRAIL_EVIDENCE_INVALID",
                        message="Error result requires error.code.",
                    )
                ],
            )
    return allow_decision(metadata={"tool": envelope.get("tool")})


def guard_persistence(ctx: GuardrailContext, payload: Any) -> GuardrailDecision:
    text = serialize_value(payload)
    if len(text.encode("utf-8")) > ctx.max_result_bytes:
        return block_decision(
            "GUARDRAIL_PERSISTENCE_INVALID",
            "Persistence payload exceeds the configured size cap.",
            [
                GuardrailViolation(
                    path="",
                    code="GUARDRAIL_PERSISTENCE_INVALID",
                    message="Persistence payload too large.",
                )
            ],
            metadata={"max_result_bytes": ctx.max_result_bytes},
        )
    if find_secret_leaks(text, ctx.secret_values):
        return block_decision(
            "GUARDRAIL_SECRET_LEAK_BLOCKED",
            "Persistence payload contains secret-like content.",
            [
                GuardrailViolation(
                    path="",
                    code="GUARDRAIL_SECRET_LEAK_BLOCKED",
                    message="Secret or credential-like token detected before persistence.",
                )
            ],
        )
    if find_pii_leaks(text) or find_pii_leaks_in_data(payload):
        return block_decision(
            "GUARDRAIL_PII_BLOCKED",
            "Persistence payload contains customer-level identifiers or personal data.",
            [
                GuardrailViolation(
                    path="",
                    code="GUARDRAIL_PII_BLOCKED",
                    message="PII/identifier content detected before persistence.",
                )
            ],
        )
    if find_cot_artifacts(text):
        return block_decision(
            "GUARDRAIL_CONTENT_BLOCKED",
            "Persistence payload contains reasoning/chain-of-thought artifacts.",
            [
                GuardrailViolation(
                    path="",
                    code="GUARDRAIL_CONTENT_BLOCKED",
                    message="Reasoning artifact detected in persistence payload.",
                )
            ],
        )
    return allow_decision()


def register(engine: GuardrailEngine) -> None:
    engine.register("evidence", "evidence_citation", guard_evidence_citation, security_critical=True)
    engine.register("persistence", "persistence", guard_persistence, security_critical=True)
