"""Deterministic rendering of validated reports into UI blocks and Markdown."""

from __future__ import annotations

from typing import Any

from .contracts import GOAL_KEYS, ChartSpec, Claim, ReportDocument, TableSpec
from .validator import resolve_pointer

GOAL_LABELS = {
    "product_preferences": "Product Preferences",
    "seasonal_behavior": "Seasonal Behavior",
    "customer_segmentation": "Customer Segmentation",
    "purchase_trends": "Purchase Trends",
    "anomaly_detection": "Anomaly Detection",
    "market_basket": "Market Basket Analysis",
}

STATUS_LABELS = {
    "ok": "OK",
    "partial": "Partial",
    "insufficient_data": "Insufficient data",
    "not_supported": "Not supported",
    "not_requested": "Not requested",
}


def _tool_name(evidence_by_id: dict[str, dict[str, Any]], evidence_id: str) -> str:
    record = evidence_by_id.get(evidence_id) or {}
    return str(record.get("tool_name") or evidence_id)


def _citations(
    claims: list[Claim], evidence_by_id: dict[str, dict[str, Any]]
) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for claim in claims:
        if claim.evidence_id in seen:
            continue
        seen.add(claim.evidence_id)
        result.append(
            {
                "evidence_id": claim.evidence_id,
                "path": claim.path,
                "label": f"{_tool_name(evidence_by_id, claim.evidence_id)} · {claim.path}",
            }
        )
    return result


def _table_block(
    spec: TableSpec, evidence_by_id: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    record = evidence_by_id[spec.evidence_id]
    rows = resolve_pointer(record["payload"], spec.path)
    columns: list[str] = []
    for row in rows:
        for key in row.keys():
            if key not in columns:
                columns.append(key)
    normalized_rows: list[list[Any]] = []
    for row in rows[:200]:
        normalized_rows.append(
            [row.get(column) if not isinstance(row.get(column), (dict, list)) else str(row.get(column)) for column in columns]
        )
    return {
        "kind": "table",
        "title": spec.caption,
        "columns": columns,
        "rows": normalized_rows,
        "evidence_id": spec.evidence_id,
        "path": spec.path,
    }


def _chart_block(
    spec: ChartSpec, evidence_by_id: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    record = evidence_by_id[spec.evidence_id]
    rows: list[dict[str, Any]] = resolve_pointer(record["payload"], spec.path)
    keys: list[str] = []
    for row in rows[:20]:
        for key in row.keys():
            if key not in keys:
                keys.append(key)
    label_field = spec.label_field
    if label_field is None:
        for key in keys:
            if any(isinstance(row.get(key), str) for row in rows[:5]):
                label_field = key
                break
        if label_field is None:
            label_field = keys[0] if keys else ""
    numeric_keys = [
        key
        for key in keys
        if key != label_field
        and any(
            isinstance(row.get(key), (int, float)) and not isinstance(row.get(key), bool)
            for row in rows[:20]
        )
    ]
    value_fields = spec.value_fields or numeric_keys[:3]
    labels = [str(row.get(label_field, "")) for row in rows[:60]]
    series = []
    for field in value_fields[:3]:
        values: list[float | int | None] = []
        for row in rows[:60]:
            value = row.get(field)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                values.append(value)
            else:
                values.append(None)
        series.append({"name": field, "values": values})
    return {
        "kind": "chart",
        "chart_type": spec.type,
        "title": spec.title,
        "labels": labels,
        "series": series,
        "label_field": label_field,
        "value_fields": value_fields,
        "evidence_id": spec.evidence_id,
        "path": spec.path,
    }


def _render_blocks(
    tables: list[TableSpec],
    charts: list[ChartSpec],
    evidence_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    return [_table_block(table, evidence_by_id) for table in tables] + [
        _chart_block(chart, evidence_by_id) for chart in charts
    ]


def render_report(
    document: ReportDocument, evidence_by_id: dict[str, dict[str, Any]]
) -> tuple[dict[str, Any], str]:
    """Build the deterministic rendered view model and Markdown export."""
    rendered: dict[str, Any] = {
        "executive_summary": [
            {"text": item.text, "citations": _citations(item.claims, evidence_by_id)}
            for item in document.executive_summary
        ],
        "goals": {},
        "limitations": list(document.limitations),
        "methodology_notes": list(document.methodology_notes),
    }
    for goal_key in GOAL_KEYS:
        goal = getattr(document.goals, goal_key)
        rendered["goals"][goal_key] = {
            "status": goal.status,
            "summary": goal.summary,
            "findings": [
                {"text": finding.text, "citations": _citations(finding.claims, evidence_by_id)}
                for finding in goal.findings
            ],
            "blocks": _render_blocks(goal.tables, goal.charts, evidence_by_id)
            if goal.status != "not_requested"
            else [],
            "limitations": list(goal.limitations),
        }

    lines: list[str] = [
        "# Purchasing Behavior Analysis",
        "",
        f"- Dataset: `{document.dataset_version}`",
        f"- As-of date: `{document.as_of_date}`",
        f"- Mode: `{document.mode}` · Language: `{document.language}`",
        "- Scope: synthetic benchmark derived from Online Retail II; not real Vietnamese consumer behavior.",
        "",
        "## Executive summary",
        "",
    ]
    for item in document.executive_summary:
        cites = ", ".join(f"`{c.evidence_id}`" for c in item.claims)
        lines.append(f"- {item.text} _{cites}_")
    for goal_key in GOAL_KEYS:
        goal = getattr(document.goals, goal_key)
        lines += ["", f"## {GOAL_LABELS[goal_key]} — {STATUS_LABELS[goal.status]}", ""]
        if goal.status == "not_requested":
            lines.append("_Not requested for this question._")
            continue
        if goal.summary:
            lines += [goal.summary, ""]
        if goal.findings:
            for finding in goal.findings:
                cites = ", ".join(f"`{c.evidence_id}`" for c in finding.claims)
                lines.append(f"- {finding.text} _{cites}_")
            lines.append("")
        for table in goal.tables:
            block = _table_block(table, evidence_by_id)
            lines += [f"### {block['title']}", ""]
            lines.append("| " + " | ".join(block["columns"]) + " |")
            lines.append("| " + " | ".join("---" for _ in block["columns"]) + " |")
            for row in block["rows"][:30]:
                lines.append(
                    "| "
                    + " | ".join("" if value is None else str(value).replace("|", "\\|") for value in row)
                    + " |"
                )
            lines.append("")
        for chart in goal.charts:
            block = _chart_block(chart, evidence_by_id)
            lines += [f"### Chart: {block['title']}", ""]
            lines.append(
                f"Type: `{block['chart_type']}` · labels: `{block['label_field']}` · values: "
                + ", ".join(f"`{field}`" for field in block["value_fields"])
            )
            lines.append("")
        if goal.limitations:
            lines += ["**Limitations:** " + " ".join(goal.limitations), ""]
    if document.methodology_notes:
        lines += ["## Methodology notes", ""]
        lines += [f"- {note}" for note in document.methodology_notes]
    if document.limitations:
        lines += ["", "## Limitations", ""]
        lines += [f"- {note}" for note in document.limitations]
    return rendered, "\n".join(lines).strip() + "\n"
