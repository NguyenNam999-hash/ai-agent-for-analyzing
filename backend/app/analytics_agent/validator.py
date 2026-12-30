"""Report schema, evidence-path and numeric-grounding validation."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from .contracts import GOAL_KEYS, ChartSpec, Claim, InsightSet, ReportDocument, TableSpec
from .guardrails.patterns import (
    find_cot_artifacts,
    find_pii_leaks,
    find_raw_sql,
    find_secret_leaks,
    find_unsupported_claims,
    find_write_confirmations,
    is_pii_field_name,
)

FORBIDDEN_CLAIM_PATTERNS = [
    re.compile(r"\b(?:is|are|was|were)\s+(?:clearly\s+)?fraud(?:ulent)?\b", re.IGNORECASE),
]
DATE_RE = re.compile(
    r"\b\d{4}-\d{2}(?:-\d{2})?(?:[T ]\d{2}:\d{2}(?::\d{2})?)?\b"
)
NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])(-?\d[\d,]*(?:\.\d+)?)(?![A-Za-z0-9_])")
SCOPE_YEARS = {2020.0, 2021.0, 2022.0}


@dataclass(slots=True)
class Violation:
    path: str
    code: str
    message: str
    hint: str | None = None

    def to_dict(self) -> dict[str, str]:
        data = {"path": self.path, "code": self.code, "message": self.message}
        if self.hint:
            data["hint"] = self.hint
        return data


def resolve_pointer(payload: Any, pointer: str) -> Any:
    """Resolve an RFC 6901 JSON Pointer (used for evidence references)."""
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise KeyError("JSON Pointer must start with '/'")
    current = payload
    for raw_part in pointer.lstrip("/").split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict):
            if part not in current:
                raise KeyError(part)
            current = current[part]
        elif isinstance(current, list):
            if part == "-" or not part.isdigit():
                raise KeyError(part)
            index = int(part)
            if index >= len(current):
                raise KeyError(part)
            current = current[index]
        else:
            raise KeyError(part)
    return current


def _is_scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def _check_evidence_path(
    *,
    evidence_id: str,
    path: str,
    evidence_by_id: dict[str, dict[str, Any]],
    location: str,
    violations: list[Violation],
    expect_array_objects: bool = False,
    evidence_code: str = "REPORT_EVIDENCE_INVALID",
    render_code: str = "REPORT_RENDER_SPEC_INVALID",
) -> tuple[bool, Any]:
    record = evidence_by_id.get(evidence_id)
    if record is None:
        violations.append(
            Violation(location, evidence_code, f"Evidence '{evidence_id}' does not exist in this run.")
        )
        return False, None
    if record.get("status") != "ok":
        violations.append(
            Violation(location, evidence_code, f"Evidence '{evidence_id}' is not a successful result.")
        )
        return False, None
    if not (path == "/data" or path.startswith("/data/")):
        violations.append(
            Violation(
                location,
                evidence_code,
                "Evidence path must point inside /data.",
                hint="Use paths like /data/top_by_revenue/0/revenue_vnd.",
            )
        )
        return False, None
    try:
        value = resolve_pointer(record["payload"], path)
    except (KeyError, TypeError, IndexError):
        violations.append(
            Violation(location, evidence_code, f"Path '{path}' does not resolve in evidence '{evidence_id}'.")
        )
        return False, None
    if expect_array_objects:
        if not isinstance(value, list) or not value or not all(isinstance(item, dict) for item in value):
            violations.append(
                Violation(location, render_code, f"Path '{path}' must resolve to a non-empty array of objects.")
            )
            return False, value
    elif not _is_scalar(value):
        violations.append(
            Violation(location, evidence_code, f"Claim path '{path}' must resolve to a scalar value.")
        )
        return False, value
    return True, value


def _collect_numbers(value: Any, out: set[float]) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        out.add(float(value))
    elif isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        if cleaned:
            try:
                out.add(float(cleaned))
            except ValueError:
                pass
    elif isinstance(value, dict):
        for item in value.values():
            _collect_numbers(item, out)
    elif isinstance(value, list):
        for item in value:
            _collect_numbers(item, out)


def _collect_evidence_numbers(payload: dict[str, Any], out: set[float]) -> None:
    _collect_numbers(payload.get("data", {}), out)


def _numeric_tokens(text: str) -> list[tuple[str, float, int]]:
    cleaned = DATE_RE.sub(" ", text)
    tokens: list[tuple[str, float, int]] = []
    for match in NUMBER_RE.finditer(cleaned):
        raw = match.group(1)
        normalized = raw.replace(",", "")
        try:
            number = float(normalized)
        except ValueError:
            continue
        decimals = len(normalized.split(".", 1)[1]) if "." in normalized else 0
        tokens.append((raw, number, decimals))
    return tokens


def _check_text_grounding(
    text: str,
    allowed: set[float],
    path: str,
    violations: list[Violation],
    *,
    code: str = "REPORT_UNGROUNDED_NUMBER",
) -> None:
    for raw, number, decimals in _numeric_tokens(text):
        tolerance = 0.5 * (10 ** (-decimals)) + 1e-6
        matched = any(
            abs(number - candidate) <= tolerance
            or (candidate < 0 and abs(abs(number) - abs(candidate)) <= tolerance)
            for candidate in allowed
        )
        if not matched:
            violations.append(
                Violation(
                    path,
                    code,
                    f"Number '{raw}' in text is not supported by cited evidence for this section.",
                    hint="Quote only numbers present in cited evidence; use tool-computed fields instead of deriving new numbers.",
                )
            )


def _validate_chart_spec(
    spec: ChartSpec,
    evidence_by_id: dict[str, dict[str, Any]],
    location: str,
    violations: list[Violation],
    *,
    evidence_code: str = "REPORT_EVIDENCE_INVALID",
    render_code: str = "REPORT_RENDER_SPEC_INVALID",
) -> None:
    ok, rows = _check_evidence_path(
        evidence_id=spec.evidence_id,
        path=spec.path,
        evidence_by_id=evidence_by_id,
        location=location,
        violations=violations,
        expect_array_objects=True,
        evidence_code=evidence_code,
        render_code=render_code,
    )
    if not ok:
        return
    keys = set(rows[0].keys())
    if spec.label_field is not None and spec.label_field not in keys:
        violations.append(
            Violation(location, render_code, f"label_field '{spec.label_field}' not found in chart data.")
        )
    if spec.value_fields is not None:
        for field_name in spec.value_fields:
            if field_name not in keys:
                violations.append(
                    Violation(location, render_code, f"value_field '{field_name}' not found in chart data.")
                )
    fields = [spec.label_field or "", *(spec.value_fields or [])]
    if any(is_pii_field_name(value) for value in fields) or any(
        is_pii_field_name(part) for part in spec.path.split("/") if part
    ):
        violations.append(
            Violation(
                location,
                "GUARDRAIL_PII_BLOCKED",
                "Chart references customer identifiers or PII fields.",
                hint="Use aggregate fields only; never chart customer IDs or personal data.",
            )
        )


def _period_scope_mismatch_message(
    evidence_id: str,
    scope: Mapping[str, Any] | None,
    requested_from: str,
    requested_to: str,
) -> str | None:
    if not isinstance(scope, Mapping):
        return f"Evidence '{evidence_id}' has no date scope matching requested period {requested_from}..{requested_to}."
    evidence_from = str(scope.get("date_from") or "")
    evidence_to = str(scope.get("date_to") or "")
    if evidence_from and evidence_to and evidence_from >= requested_from and evidence_to <= requested_to:
        return None
    covered = f"{evidence_from or 'unknown'}..{evidence_to or 'unknown'}"
    return f"Evidence '{evidence_id}' covers {covered}, outside requested period {requested_from}..{requested_to}."


def _check_requested_period_evidence(
    evidence_ids: set[str],
    evidence_by_id: dict[str, dict[str, Any]],
    requested_period: Mapping[str, Any],
    violations: list[Violation],
    *,
    location: str,
    code: str,
) -> None:
    requested_from = str(requested_period.get("date_from") or "")
    requested_to = str(requested_period.get("date_to") or "")
    if not requested_from or not requested_to:
        return
    for evidence_id in sorted(evidence_ids):
        record = evidence_by_id.get(evidence_id) or {}
        if record.get("tool_name") == "get_dataset_semantics":
            continue
        payload = record.get("payload") if isinstance(record.get("payload"), Mapping) else {}
        scope = payload.get("scope") if isinstance(payload, Mapping) else None
        message = _period_scope_mismatch_message(
            evidence_id, scope, requested_from, requested_to
        )
        if message:
            violations.append(
                Violation(
                    location,
                    code,
                    message,
                    hint="Use evidence filtered to the requested date range; do not cite full-period evidence.",
                )
            )


def validate_report(
    raw_report: Any,
    *,
    run_mode: str,
    language: str,
    dataset_version: str,
    as_of_date: str,
    evidence_by_id: dict[str, dict[str, Any]],
    requested_period: Mapping[str, Any] | None = None,
) -> tuple[ReportDocument | None, list[Violation]]:
    """Validate schema + coverage + evidence + grounding. Returns parsed report if no violations."""
    violations: list[Violation] = []
    if isinstance(raw_report, ReportDocument):
        document = raw_report
    else:
        try:
            document = ReportDocument.model_validate(raw_report)
        except ValidationError as exc:
            for error in exc.errors():
                location = "report." + ".".join(str(part) for part in error.get("loc", ()))
                violations.append(
                    Violation(
                        location,
                        "REPORT_SCHEMA_INVALID",
                        str(error.get("msg", "Invalid value.")),
                    )
                )
            return None, violations

    if document.mode != run_mode:
        violations.append(Violation("report.mode", "REPORT_SCOPE_MISMATCH", f"Report mode must be '{run_mode}'."))
    if document.language != language:
        violations.append(
            Violation("report.language", "REPORT_SCOPE_MISMATCH", f"Report language must be '{language}'.")
        )
    if document.dataset_version != dataset_version:
        violations.append(
            Violation("report.dataset_version", "REPORT_SCOPE_MISMATCH", "Dataset version does not match this run.")
        )
    if document.as_of_date != as_of_date:
        violations.append(
            Violation("report.as_of_date", "REPORT_SCOPE_MISMATCH", f"as_of_date must be '{as_of_date}'.")
        )
    if document.schema_version != "1.0":
        violations.append(Violation("report.schema_version", "REPORT_SCHEMA_INVALID", "schema_version must be 1.0."))

    total_claims = 0
    goal_evidence_ids: dict[str, set[str]] = {}
    executive_ids: set[str] = set()

    def _validate_claims(claims: list[Claim], location: str, sink: set[str] | None = None) -> None:
        nonlocal total_claims
        total_claims += len(claims)
        for index, claim in enumerate(claims):
            claim_location = f"{location}.claims[{index}]"
            ok, _ = _check_evidence_path(
                evidence_id=claim.evidence_id,
                path=claim.path,
                evidence_by_id=evidence_by_id,
                location=claim_location,
                violations=violations,
            )
            if sink is not None:
                sink.add(claim.evidence_id)

    for item_index, item in enumerate(document.executive_summary):
        _validate_claims(item.claims, f"report.executive_summary[{item_index}]", executive_ids)

    for goal_key in GOAL_KEYS:
        goal = getattr(document.goals, goal_key)
        base = f"report.goals.{goal_key}"
        refs: set[str] = set()
        goal_evidence_ids[goal_key] = refs

        if goal.status == "not_requested":
            if document.mode == "full":
                violations.append(Violation(base, "REPORT_GOAL_MISSING", "Full mode cannot mark a goal not_requested."))
            if goal.summary or goal.findings or goal.tables or goal.charts:
                violations.append(
                    Violation(base, "REPORT_SCHEMA_INVALID", "not_requested goals must have empty summary, findings, tables and charts.")
                )
            continue
        if goal.status in ("ok", "partial") and not goal.findings:
            violations.append(Violation(f"{base}.findings", "REPORT_GOAL_MISSING", f"Goal '{goal_key}' with status '{goal.status}' needs at least one finding."))
        if goal.status in ("insufficient_data", "not_supported"):
            if not goal.summary:
                violations.append(Violation(f"{base}.summary", "REPORT_GOAL_MISSING", "insufficient_data/not_supported needs an explanatory summary."))
            if not goal.limitations:
                violations.append(Violation(f"{base}.limitations", "REPORT_MISSING_CAVEAT", "insufficient_data/not_supported needs at least one limitation."))
        if goal.status == "partial" and not goal.limitations:
            violations.append(Violation(f"{base}.limitations", "REPORT_MISSING_CAVEAT", "partial goals need at least one limitation."))
        if not goal.summary and goal.status in ("ok", "partial"):
            violations.append(Violation(f"{base}.summary", "REPORT_GOAL_MISSING", "Non-empty summary is required."))

        for finding_index, finding in enumerate(goal.findings):
            _validate_claims(finding.claims, f"{base}.findings[{finding_index}]", refs)
        for table_index, table in enumerate(goal.tables):
            location = f"{base}.tables[{table_index}]"
            ok, _ = _check_evidence_path(
                evidence_id=table.evidence_id,
                path=table.path,
                evidence_by_id=evidence_by_id,
                location=location,
                violations=violations,
                expect_array_objects=True,
            )
            if any(is_pii_field_name(part) for part in table.path.split("/") if part):
                violations.append(
                    Violation(
                        location,
                        "GUARDRAIL_PII_BLOCKED",
                        "Table references customer identifiers or PII fields.",
                        hint="Use aggregate tables only; never expose customer-level rows.",
                    )
                )
            if ok:
                refs.add(table.evidence_id)
        for chart_index, chart in enumerate(goal.charts):
            location = f"{base}.charts[{chart_index}]"
            _validate_chart_spec(chart, evidence_by_id, location, violations)
            refs.add(chart.evidence_id)

    if requested_period:
        all_refs = set(executive_ids)
        for refs in goal_evidence_ids.values():
            all_refs |= refs
        _check_requested_period_evidence(
            all_refs,
            evidence_by_id,
            requested_period,
            violations,
            location="report",
            code="REPORT_SCOPE_MISMATCH",
        )
        if requested_period.get("clamped"):
            effective_from = str(requested_period.get("date_from") or "")
            effective_to = str(requested_period.get("date_to") or "")
            limitation_texts = [
                *document.limitations,
                *document.methodology_notes,
                *(
                    limitation
                    for goal_key in GOAL_KEYS
                    for limitation in getattr(document.goals, goal_key).limitations
                ),
            ]
            if not any(
                effective_from in text or effective_to in text for text in limitation_texts
            ):
                violations.append(
                    Violation(
                        "report.limitations",
                        "REPORT_SCOPE_MISMATCH",
                        "Requested period extends outside the dataset range and was clamped; "
                        f"report must add a limitation naming the effective period {effective_from}..{effective_to}.",
                        hint=f"Add a limitation stating that data is only available for {effective_from} to {effective_to}.",
                    )
                )

    if total_claims > 200:
        violations.append(Violation("report", "REPORT_SCHEMA_INVALID", "Report has too many claims (limit 200)."))

    # --- Numeric grounding ------------------------------------------------
    allowed_scope = set(SCOPE_YEARS)
    exec_allowed = set(allowed_scope)
    for evidence_id in executive_ids:
        record = evidence_by_id.get(evidence_id)
        if record and record.get("status") == "ok":
            _collect_evidence_numbers(record["payload"], exec_allowed)
    for item_index, item in enumerate(document.executive_summary):
        _check_text_grounding(item.text, exec_allowed, f"report.executive_summary[{item_index}].text", violations)

    for goal_key in GOAL_KEYS:
        goal = getattr(document.goals, goal_key)
        if goal.status == "not_requested":
            continue
        allowed = set(allowed_scope)
        for evidence_id in goal_evidence_ids.get(goal_key, set()):
            record = evidence_by_id.get(evidence_id)
            if record and record.get("status") == "ok":
                _collect_evidence_numbers(record["payload"], allowed)
        base = f"report.goals.{goal_key}"
        if goal.summary:
            _check_text_grounding(goal.summary, allowed, f"{base}.summary", violations)
        for finding_index, finding in enumerate(goal.findings):
            _check_text_grounding(finding.text, allowed, f"{base}.findings[{finding_index}].text", violations)

    # --- Caveats and forbidden patterns ----------------------------------
    all_text_parts = [item.text for item in document.executive_summary]
    all_text_parts += [value for value in document.limitations + document.methodology_notes]
    for goal_key in GOAL_KEYS:
        goal = getattr(document.goals, goal_key)
        all_text_parts.append(goal.summary)
        all_text_parts += [finding.text for finding in goal.findings]
        all_text_parts += goal.limitations
    combined = " ".join(all_text_parts)
    lowered = combined.lower()
    if document.mode == "full" and not any(
        keyword in lowered for keyword in ("benchmark", "synthetic", "not real")
    ):
        violations.append(
            Violation(
                "report.limitations",
                "REPORT_MISSING_CAVEAT",
                "Full-mode report must state the synthetic benchmark limitation.",
                hint="Add a limitation such as: this is a synthetic benchmark derived from UK Online Retail II, not real Vietnamese consumer data.",
            )
        )
    for pattern in FORBIDDEN_CLAIM_PATTERNS:
        match = pattern.search(combined)
        if match:
            violations.append(
                Violation(
                    "report",
                    "REPORT_UNSUPPORTED_CLAIM",
                    f"Narrative contains unsupported assertion: '{match.group(0)}'.",
                    hint="Call candidates review prompts, never fraud or guilt.",
                )
            )
    if find_pii_leaks(combined):
        violations.append(
            Violation(
                "report",
                "GUARDRAIL_PII_BLOCKED",
                "Personal data or customer identifier pattern detected in report narrative.",
                hint="Remove emails, phone numbers and customer identifiers; report aggregates only.",
            )
        )

    if violations:
        return None, violations
    return document, []


def _content_violations(
    text: str,
    *,
    base_path: str,
    secret_values: tuple[str, ...] = (),
    insight: bool,
) -> list[Violation]:
    if not text.strip():
        return []
    violations: list[Violation] = []
    if find_secret_leaks(text, secret_values):
        violations.append(
            Violation(
                base_path,
                "GUARDRAIL_SECRET_LEAK_BLOCKED",
                "Secret or credential-like content detected in narrative output.",
                hint="Remove credentials, DSNs, API keys and private values before finalizing.",
            )
        )
    pii_findings = find_pii_leaks(text)
    if pii_findings:
        violations.append(
            Violation(
                base_path,
                "GUARDRAIL_PII_BLOCKED",
                "Personal data or customer identifier pattern detected in narrative output.",
                hint="Remove emails, phone numbers and customer identifiers; report aggregates only.",
            )
        )
    content_code = "INSIGHT_UNSUPPORTED_CLAIM" if insight else "GUARDRAIL_REPORT_CONTENT_BLOCKED"
    if find_raw_sql(text):
        violations.append(
            Violation(
                base_path,
                content_code,
                "Raw SQL text is not allowed in narrative output.",
                hint="Reference evidence IDs/paths instead of embedding SQL.",
            )
        )
    if find_write_confirmations(text):
        violations.append(
            Violation(
                base_path,
                content_code,
                "Narrative claims a database write or modification occurred.",
                hint="This agent is read-only; do not claim data was changed.",
            )
        )
    if find_cot_artifacts(text):
        violations.append(
            Violation(
                base_path,
                content_code,
                "Reasoning/chain-of-thought artifact detected in narrative output.",
                hint="Return only concise findings and limitations, not hidden reasoning.",
            )
        )
    unsupported = find_unsupported_claims(text)
    if unsupported:
        claim_code = "INSIGHT_UNSUPPORTED_CLAIM" if insight else "REPORT_UNSUPPORTED_CLAIM"
        for kind in sorted(set(unsupported)):
            violations.append(
                Violation(
                    base_path,
                    claim_code,
                    f"Narrative contains unsupported claim pattern: {kind}.",
                    hint="Use evidence-grounded observations, review candidates, and explicit limitations.",
                )
            )
    return violations


def validate_report_v2(
    raw_report: Any,
    *,
    run_mode: str,
    language: str,
    dataset_version: str,
    as_of_date: str,
    evidence_by_id: dict[str, dict[str, Any]],
    secret_values: tuple[str, ...] = (),
    requested_period: Mapping[str, Any] | None = None,
) -> tuple[ReportDocument | None, list[Violation]]:
    """Run v1 report validation, then add v2 content scan without relaxing v1 checks."""
    document, violations = validate_report(
        raw_report,
        run_mode=run_mode,
        language=language,
        dataset_version=dataset_version,
        as_of_date=as_of_date,
        evidence_by_id=evidence_by_id,
        requested_period=requested_period,
    )
    if violations or document is None:
        return None, violations
    parts = [item.text for item in document.executive_summary]
    parts += document.limitations + document.methodology_notes
    for goal_key in GOAL_KEYS:
        goal = getattr(document.goals, goal_key)
        parts.append(goal.summary)
        parts += [finding.text for finding in goal.findings]
        parts += goal.limitations
    content_violations = _content_violations(
        " ".join(parts),
        base_path="report",
        secret_values=secret_values,
        insight=False,
    )
    if content_violations:
        return None, content_violations
    return document, []


def validate_insight_set(
    raw_insight: Any,
    *,
    run_mode: str,
    evidence_by_id: dict[str, dict[str, Any]],
    secret_values: tuple[str, ...] = (),
    requested_period: Mapping[str, Any] | None = None,
) -> tuple[InsightSet | None, list[Violation]]:
    """Validate structured observations before report generation."""
    violations: list[Violation] = []
    if isinstance(raw_insight, InsightSet):
        document = raw_insight
    else:
        try:
            document = InsightSet.model_validate(raw_insight)
        except ValidationError as exc:
            for error in exc.errors():
                location = "insight." + ".".join(str(part) for part in error.get("loc", ()))
                violations.append(
                    Violation(location, "INSIGHT_SCHEMA_INVALID", str(error.get("msg", "Invalid value.")))
                )
            return None, violations

    total_claims = 0
    goal_evidence_ids: dict[str, set[str]] = {}
    executive_ids: set[str] = set()

    def _validate_claims(claims: list[Claim], location: str, sink: set[str] | None = None) -> None:
        nonlocal total_claims
        total_claims += len(claims)
        for index, claim in enumerate(claims):
            _check_evidence_path(
                evidence_id=claim.evidence_id,
                path=claim.path,
                evidence_by_id=evidence_by_id,
                location=f"{location}.claims[{index}]",
                violations=violations,
                evidence_code="INSIGHT_EVIDENCE_INVALID",
                render_code="INSIGHT_EVIDENCE_INVALID",
            )
            if sink is not None:
                sink.add(claim.evidence_id)

    for item_index, item in enumerate(document.executive_summary):
        _validate_claims(item.claims, f"insight.executive_summary[{item_index}]", executive_ids)

    for goal_key in GOAL_KEYS:
        goal = getattr(document.goal_insights, goal_key)
        base = f"insight.goals.{goal_key}"
        refs: set[str] = set()
        goal_evidence_ids[goal_key] = refs
        if goal.status == "not_requested":
            if run_mode == "full":
                violations.append(
                    Violation(base, "INSIGHT_SCHEMA_INVALID", "Full mode cannot mark a goal not_requested.")
                )
            if goal.summary or goal.findings or goal.tables or goal.charts:
                violations.append(
                    Violation(
                        base,
                        "INSIGHT_SCHEMA_INVALID",
                        "not_requested goals must have empty summary, findings, tables and charts.",
                    )
                )
            continue
        if goal.status in ("ok", "partial") and not goal.findings:
            violations.append(
                Violation(
                    f"{base}.findings",
                    "INSIGHT_SCHEMA_INVALID",
                    f"Goal '{goal_key}' with status '{goal.status}' needs at least one finding.",
                )
            )
        if goal.status in ("insufficient_data", "not_supported"):
            if not goal.summary:
                violations.append(
                    Violation(
                        f"{base}.summary",
                        "INSIGHT_SCHEMA_INVALID",
                        "insufficient_data/not_supported needs an explanatory summary.",
                    )
                )
            if not goal.limitations:
                violations.append(
                    Violation(
                        f"{base}.limitations",
                        "INSIGHT_UNSUPPORTED_CLAIM",
                        "insufficient_data/not_supported needs at least one limitation.",
                    )
                )
        if goal.status == "partial" and not goal.limitations:
            violations.append(
                Violation(
                    f"{base}.limitations",
                    "INSIGHT_UNSUPPORTED_CLAIM",
                    "partial goals need at least one limitation.",
                )
            )
        if not goal.summary and goal.status in ("ok", "partial"):
            violations.append(
                Violation(f"{base}.summary", "INSIGHT_SCHEMA_INVALID", "Non-empty summary is required.")
            )
        for finding_index, finding in enumerate(goal.findings):
            _validate_claims(finding.claims, f"{base}.findings[{finding_index}]", refs)
        for table_index, table in enumerate(goal.tables):
            location = f"{base}.tables[{table_index}]"
            ok, _ = _check_evidence_path(
                evidence_id=table.evidence_id,
                path=table.path,
                evidence_by_id=evidence_by_id,
                location=location,
                violations=violations,
                expect_array_objects=True,
                evidence_code="INSIGHT_EVIDENCE_INVALID",
                render_code="INSIGHT_EVIDENCE_INVALID",
            )
            if any(is_pii_field_name(part) for part in table.path.split("/") if part):
                violations.append(
                    Violation(
                        location,
                        "GUARDRAIL_PII_BLOCKED",
                        "Table references customer identifiers or PII fields.",
                        hint="Use aggregate tables only; never expose customer-level rows.",
                    )
                )
            if ok:
                refs.add(table.evidence_id)
        for chart_index, chart in enumerate(goal.charts):
            location = f"{base}.charts[{chart_index}]"
            _validate_chart_spec(
                chart,
                evidence_by_id,
                location,
                violations,
                evidence_code="INSIGHT_EVIDENCE_INVALID",
                render_code="INSIGHT_EVIDENCE_INVALID",
            )
            refs.add(chart.evidence_id)

    if requested_period:
        all_refs = set(executive_ids)
        for refs in goal_evidence_ids.values():
            all_refs |= refs
        _check_requested_period_evidence(
            all_refs,
            evidence_by_id,
            requested_period,
            violations,
            location="insight",
            code="INSIGHT_EVIDENCE_INVALID",
        )

    if total_claims > 200:
        violations.append(
            Violation("insight", "INSIGHT_SCHEMA_INVALID", "Insight set has too many claims (limit 200).")
        )

    allowed_scope = set(SCOPE_YEARS)
    exec_allowed = set(allowed_scope)
    for evidence_id in executive_ids:
        record = evidence_by_id.get(evidence_id)
        if record and record.get("status") == "ok":
            _collect_evidence_numbers(record["payload"], exec_allowed)
    for item_index, item in enumerate(document.executive_summary):
        _check_text_grounding(
            item.text,
            exec_allowed,
            f"insight.executive_summary[{item_index}].text",
            violations,
            code="INSIGHT_UNGROUNDED_NUMBER",
        )

    for goal_key in GOAL_KEYS:
        goal = getattr(document.goal_insights, goal_key)
        if goal.status == "not_requested":
            continue
        allowed = set(allowed_scope)
        for evidence_id in goal_evidence_ids.get(goal_key, set()):
            record = evidence_by_id.get(evidence_id)
            if record and record.get("status") == "ok":
                _collect_evidence_numbers(record["payload"], allowed)
        base = f"insight.goals.{goal_key}"
        if goal.summary:
            _check_text_grounding(
                goal.summary, allowed, f"{base}.summary", violations, code="INSIGHT_UNGROUNDED_NUMBER"
            )
        for finding_index, finding in enumerate(goal.findings):
            _check_text_grounding(
                finding.text,
                allowed,
                f"{base}.findings[{finding_index}].text",
                violations,
                code="INSIGHT_UNGROUNDED_NUMBER",
            )

    parts = [item.text for item in document.executive_summary]
    parts += document.limitations + document.methodology_notes
    for goal_key in GOAL_KEYS:
        goal = getattr(document.goal_insights, goal_key)
        parts.append(goal.summary)
        parts += [finding.text for finding in goal.findings]
        parts += goal.limitations
    combined = " ".join(parts)
    lowered = combined.lower()
    if run_mode == "full" and not any(
        keyword in lowered for keyword in ("benchmark", "synthetic", "not real")
    ):
        violations.append(
            Violation(
                "insight.limitations",
                "INSIGHT_UNSUPPORTED_CLAIM",
                "Full-mode insights must state the synthetic benchmark limitation.",
                hint="Add a limitation such as: this is a synthetic benchmark derived from UK Online Retail II, not real Vietnamese consumer data.",
            )
        )
    violations.extend(
        _content_violations(
            combined,
            base_path="insight",
            secret_values=secret_values,
            insight=True,
        )
    )
    if violations:
        return None, violations
    return document, []
