"""Report schema, evidence-path and numeric-grounding validation."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from .contracts import GOAL_KEYS, ChartSpec, Claim, ReportDocument, TableSpec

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
) -> tuple[bool, Any]:
    record = evidence_by_id.get(evidence_id)
    if record is None:
        violations.append(
            Violation(location, "REPORT_EVIDENCE_INVALID", f"Evidence '{evidence_id}' does not exist in this run.")
        )
        return False, None
    if record.get("status") != "ok":
        violations.append(
            Violation(location, "REPORT_EVIDENCE_INVALID", f"Evidence '{evidence_id}' is not a successful result.")
        )
        return False, None
    if not (path == "/data" or path.startswith("/data/")):
        violations.append(
            Violation(
                location,
                "REPORT_EVIDENCE_INVALID",
                "Evidence path must point inside /data.",
                hint="Use paths like /data/top_by_revenue/0/revenue_vnd.",
            )
        )
        return False, None
    try:
        value = resolve_pointer(record["payload"], path)
    except (KeyError, TypeError, IndexError):
        violations.append(
            Violation(location, "REPORT_EVIDENCE_INVALID", f"Path '{path}' does not resolve in evidence '{evidence_id}'.")
        )
        return False, None
    if expect_array_objects:
        if not isinstance(value, list) or not value or not all(isinstance(item, dict) for item in value):
            violations.append(
                Violation(location, "REPORT_RENDER_SPEC_INVALID", f"Path '{path}' must resolve to a non-empty array of objects.")
            )
            return False, value
    elif not _is_scalar(value):
        violations.append(
            Violation(location, "REPORT_EVIDENCE_INVALID", f"Claim path '{path}' must resolve to a scalar value.")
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
                    "REPORT_UNGROUNDED_NUMBER",
                    f"Number '{raw}' in text is not supported by cited evidence for this section.",
                    hint="Quote only numbers present in cited evidence; use tool-computed fields instead of deriving new numbers.",
                )
            )


def _validate_chart_spec(
    spec: ChartSpec,
    evidence_by_id: dict[str, dict[str, Any]],
    location: str,
    violations: list[Violation],
) -> None:
    ok, rows = _check_evidence_path(
        evidence_id=spec.evidence_id,
        path=spec.path,
        evidence_by_id=evidence_by_id,
        location=location,
        violations=violations,
        expect_array_objects=True,
    )
    if not ok:
        return
    keys = set(rows[0].keys())
    if spec.label_field is not None and spec.label_field not in keys:
        violations.append(
            Violation(location, "REPORT_RENDER_SPEC_INVALID", f"label_field '{spec.label_field}' not found in chart data.")
        )
    if spec.value_fields is not None:
        for field_name in spec.value_fields:
            if field_name not in keys:
                violations.append(
                    Violation(location, "REPORT_RENDER_SPEC_INVALID", f"value_field '{field_name}' not found in chart data.")
                )


def validate_report(
    raw_report: Any,
    *,
    run_mode: str,
    language: str,
    dataset_version: str,
    as_of_date: str,
    evidence_by_id: dict[str, dict[str, Any]],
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
            if ok:
                refs.add(table.evidence_id)
        for chart_index, chart in enumerate(goal.charts):
            location = f"{base}.charts[{chart_index}]"
            _validate_chart_spec(chart, evidence_by_id, location, violations)
            refs.add(chart.evidence_id)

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

    if violations:
        return None, violations
    return document, []
