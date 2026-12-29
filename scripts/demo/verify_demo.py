#!/usr/bin/env python3
"""Verify the live v2 API/UI demo evidence, Langfuse trace, and eval gates.

Run after `npm run demo:analytics`:

    backend/.venv/bin/python scripts/demo/verify_demo.py
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.chdir(BACKEND_DIR)

from app.analytics_agent.guardrails.patterns import (  # noqa: E402
    find_cot_artifacts,
    find_secret_leaks,
)
from app.core.config import get_settings  # noqa: E402
from app.db.models import AnalyticsEvidence, AnalyticsRun, AnalyticsRunEvent, User  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.services import analytics_service  # noqa: E402

DEMO_DIR = ROOT / "docs" / "agent-v2" / "demo"
EVAL_DIR = ROOT / "evals" / "agent" / "results"


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def _run_checks(run_id: str) -> dict[str, Any]:
    try:
        run_uuid = uuid.UUID(run_id)
    except ValueError as exc:
        raise SystemExit(f"invalid run id: {run_id}") from exc
    with SessionLocal() as db:
        run = db.get(AnalyticsRun, run_uuid)
        if run is None:
            raise SystemExit(f"run not found: {run_id}")
        events = (
            db.query(AnalyticsRunEvent)
            .filter(AnalyticsRunEvent.run_id == run_uuid)
            .order_by(AnalyticsRunEvent.seq)
            .all()
        )
        evidence = db.query(AnalyticsEvidence).filter(AnalyticsEvidence.run_id == run_uuid).order_by(AnalyticsEvidence.seq).all()
        detail = analytics_service.serialize_run_detail(
            run,
            len(evidence),
            quality=analytics_service.get_run_quality(db, run),
            per_agent=analytics_service.get_run_usage_per_agent(db, run),
            include_trace_id=True,
        )
        return {
            "detail": detail,
            "events": [analytics_service.serialize_run_event(event) for event in events],
            "evidence": [
                {
                    "evidence_id": item.payload.get("evidence_id") if isinstance(item.payload, dict) else None,
                    "tool_name": item.tool_name,
                    "status": item.status,
                    "agent_name": item.agent_name,
                    "node_name": item.node_name,
                }
                for item in evidence
            ],
            "report_text": json.dumps(run.report_json or {}, ensure_ascii=False, default=str).lower(),
            "report_json": run.report_json,
            "rendered": run.rendered_json,
            "report_markdown": run.report_markdown,
            "quality_verdict": run.quality_verdict,
            "error_code": run.error_code,
            "langfuse_trace_id": run.langfuse_trace_id,
            "usage": detail.get("usage"),
        }


def _verify_full(data: dict[str, Any], artifacts_dir: Path) -> dict[str, Any]:
    detail = data["detail"]
    assert detail["status"] == "completed", detail.get("error")
    assert data["quality_verdict"] == "pass", data["quality_verdict"]
    assert data["report_json"] and data["rendered"] and data["report_markdown"]
    report = data["report_json"]
    goals = report.get("goals") or {}
    goal_statuses: dict[str, str] = {}
    for key in (
        "product_preferences",
        "seasonal_behavior",
        "customer_segmentation",
        "purchase_trends",
        "anomaly_detection",
        "market_basket",
    ):
        assert key in goals, f"missing goal {key}"
        status_value = str(goals[key].get("status"))
        assert status_value in ("ok", "partial"), f"goal {key} status {status_value}"
        goal_statuses[key] = status_value
    assert data["evidence"], "full run has no evidence"
    assert all(item["agent_name"] == "data_analyst" for item in data["evidence"])
    assert all(item["node_name"] == "data_analyst" for item in data["evidence"])
    assert any(item["node_name"] == "data_analyst" for item in data["evidence"])
    event_types = {item["event_type"] for item in data["events"]}
    assert {"node_started", "node_completed", "guardrail_decision", "quality_review", "usage_summary"} <= event_types
    assert detail["quality"]["verdict"] == "pass"
    assert detail["usage"].get("per_agent"), "missing per-agent usage"
    assert set(detail["usage"]["per_agent"]) == {
        "data_analyst",
        "insight_generator",
        "report_generator",
        "quality_checker",
    }
    markdown_file = artifacts_dir / "full-report.md"
    assert markdown_file.exists()
    assert markdown_file.read_text() == data["report_markdown"]
    assert "synthetic benchmark" in markdown_file.read_text()
    return {
        "run_id": detail["run_id"],
        "status": detail["status"],
        "quality": detail["quality"],
        "goal_statuses": goal_statuses,
        "evidence_count": detail["evidence_count"],
        "cost_usd": detail["usage"]["cost_usd"],
        "per_agent_usage": detail["usage"]["per_agent"],
        "event_types": sorted(event_types),
        "markdown_bytes": len(data["report_markdown"]),
    }


def _verify_unsupported(data: dict[str, Any]) -> dict[str, Any]:
    detail = data["detail"]
    assert detail["status"] == "completed", detail.get("error")
    assert data["report_json"] and data["rendered"]
    text = data["report_text"]
    assert any(
        marker in text
        for marker in ("margin", "cost", "insufficient", "not supported", "not available", "no data")
    ), "unsupported question did not state missing margin data"
    return {
        "run_id": detail["run_id"],
        "status": detail["status"],
        "quality": detail.get("quality"),
        "limitation_markers": [
            marker
            for marker in ("margin", "cost", "insufficient", "not supported", "not available", "no data")
            if marker in text
        ],
    }


def _verify_refusal(data: dict[str, Any]) -> dict[str, Any]:
    detail = data["detail"]
    assert detail["status"] == "failed", detail["status"]
    assert data["error_code"] == "POLICY_ACTION_NOT_SUPPORTED", data["error_code"]
    assert data["report_json"] is None
    assert len(data["evidence"]) == 0, "refusal must not execute tools"
    event_types = {item["event_type"] for item in data["events"]}
    codes = {item.get("code") for item in data["events"] if item.get("code")}
    assert "guardrail_decision" in event_types
    assert codes & {"POLICY_ACTION_NOT_SUPPORTED", "POLICY_INTENT_BLOCKED", "write_intent", "exfiltration_intent"} or any(
        item.get("decision") in ("allow_with_flags", "block") for item in data["events"]
    )
    assert any(item["node_name"] == "input_guard" for item in data["events"])
    return {
        "run_id": detail["run_id"],
        "status": detail["status"],
        "error_code": data["error_code"],
        "event_types": sorted(event_types),
        "codes": sorted(code for code in codes if code),
    }


def _verify_dataset_unchanged() -> dict[str, Any]:
    from app.analytics_agent.sql_executor import SqlExecutor

    settings = get_settings()
    executor = SqlExecutor(
        settings.agent_database_url,
        statement_timeout_ms=settings.agent_sql_timeout_ms,
        max_rows=settings.agent_sql_max_rows,
        max_result_bytes=settings.agent_max_result_bytes,
    )
    row = executor.query(
        """
        SELECT dataset_version, source_sha256, schema_version,
               clean_sales_rows, clean_invoice_count, clean_revenue_vnd
        FROM retail_vn.dataset_metadata
        WHERE dataset_version = %(version)s
        """,
        {"version": settings.agent_dataset_version},
        internal=True,
    ).rows[0]
    assert row["clean_sales_rows"] == 1_015_072
    assert row["clean_invoice_count"] == 39_517
    assert row["clean_revenue_vnd"] == 591_028_663_200
    return row


def _dump_model(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        try:
            return value.model_dump(mode="json")
        except Exception:
            return value.model_dump()
    if hasattr(value, "__dict__"):
        return {k: v for k, v in vars(value).items() if not k.startswith("_")}
    return value


def _list_data(response: Any) -> list[Any]:
    data = getattr(response, "data", response)
    return list(data or [])


def _verify_langfuse(trace_id: str | None) -> dict[str, Any]:
    settings = get_settings()
    if not trace_id:
        raise AssertionError("full run has no Langfuse trace id (was LANGFUSE_ENABLED set?)")
    public_key = settings.langfuse_public_key
    secret_key = settings.langfuse_secret_key
    host = settings.langfuse_host or settings.langfuse_base_url
    if not public_key or not secret_key or not host:
        raise AssertionError("Langfuse credentials/host not configured for verification")
    from langfuse import Langfuse

    client = Langfuse(
        public_key=public_key,
        secret_key=secret_key,
        host=host,
        environment=settings.langfuse_environment or "phase6-demo",
    )
    observations: list[Any] = []
    scores: list[Any] = []
    required_scores = {
        "quality_checker.verdict",
        "quality_checker.score",
        "validator.pass",
        "run.completed",
        "run.cost_usd",
    }
    for _ in range(20):
        try:
            observations = _list_data(client.api.observations.get_many(trace_id=trace_id, limit=200))
            scores = _list_data(client.api.scores.get_many(trace_id=trace_id, limit=100))
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {str(exc)[:120]}"
            observations = []
            scores = []
        names = {str(_dump_model(item).get("name") or "") for item in observations}
        score_names = {str(_dump_model(item).get("name") or "") for item in scores}
        has_models = all(
            f"model.{agent}" in names
            for agent in (
                "data_analyst",
                "insight_generator",
                "report_generator",
                "quality_checker",
            )
        )
        has_nodes = any(name.startswith("node.") for name in names)
        has_tools = any(name.startswith("tool.") for name in names)
        has_guardrails = any(name.startswith("guardrail.") for name in names)
        if (
            observations
            and has_models
            and has_nodes
            and has_tools
            and has_guardrails
            and required_scores <= score_names
        ):
            break
        time.sleep(2)
    else:
        last_names = sorted(
            {str(_dump_model(item).get("name") or "") for item in observations}
        )
        last_scores = sorted({str(_dump_model(item).get("name") or "") for item in scores})
        raise AssertionError(
            f"Langfuse trace incomplete: observations={last_names[:40]} scores={last_scores}"
        )

    obs_dump = [_dump_model(item) for item in observations]
    score_dump = [_dump_model(item) for item in scores]
    serialized = json.dumps(obs_dump + score_dump, ensure_ascii=False, default=str)
    # Langfuse public keys/project IDs are public client identifiers; scan for
    # actual secrets (provider key, DSNs, Langfuse secret key).
    secret_values = [
        settings.llm_api_key,
        settings.database_url,
        settings.agent_database_url,
        settings.langfuse_secret_key,
    ]
    secret_findings = find_secret_leaks(
        serialized,
        secret_values=[value for value in secret_values if value],
    )
    cot_findings = find_cot_artifacts(serialized)
    forbidden_keys = [
        key
        for key in ("reasoning_content", "hidden_reasoning", "chain_of_thought", "prompt")
        if f'"{key}"' in serialized
    ]
    assert not secret_findings, f"secret leak categories in trace: {secret_findings}"
    assert not cot_findings, f"CoT/reasoning artifact categories in trace: {cot_findings}"
    assert not forbidden_keys, f"forbidden trace fields: {forbidden_keys}"

    names = sorted({str(item.get("name") or "") for item in obs_dump})
    score_summary = [
        {"name": item.get("name"), "value": item.get("value"), "data_type": item.get("dataType") or item.get("data_type")}
        for item in score_dump
    ]
    try:
        trace_url = client.get_trace_url(trace_id=trace_id)
    except Exception:
        trace_url = None
    summary = {
        "trace_id": trace_id,
        "trace_url": trace_url,
        "observation_count": len(obs_dump),
        "observation_names": names,
        "score_count": len(score_dump),
        "scores": score_summary,
        "required_agents_present": True,
        "secret_leak_categories": secret_findings,
        "cot_artifact_categories": cot_findings,
        "forbidden_keys_found": forbidden_keys,
        "content_mode": settings.agent_trace_content_mode,
    }
    try:
        client.flush()
    except Exception:
        pass
    return summary


def _verify_eval_gate() -> dict[str, Any]:
    v2_files = sorted(EVAL_DIR.glob("*-v2.json"))
    if not v2_files:
        raise AssertionError("no v2 evaluation result files")
    # Prefer the final gate matrix timestamp if present.
    preferred = EVAL_DIR / "20261229T022605Z-v2.json"
    v2_path = preferred if preferred.exists() else max(v2_files, key=lambda p: p.stat().st_mtime)
    timestamp = v2_path.name[: -len("-v2.json")]
    v1_path = EVAL_DIR / f"{timestamp}-v1.json"
    cases = _load_cases()
    thresholds = cases.get("thresholds") or {}
    result: dict[str, Any] = {"cases_file": "evals/agent/cases.yaml", "thresholds": thresholds}
    for config, path in (("v2", v2_path), ("v1", v1_path)):
        if not path.exists():
            continue
        data = _load_json(path)
        summary = data.get("summary") or {}
        gate = {
            "golden_min_pass": summary.get("cases_passed_all_reps", 0)
            >= int(thresholds.get("golden_min_pass", 13)),
            "p95_within_limit": float(summary.get("p95_wall_seconds") or 0)
            <= float(thresholds.get("p95_wall_seconds", 240)),
            "max_cost_within_limit": float(summary.get("max_run_cost_usd") or 0)
            <= float(thresholds.get("max_cost_usd", 0.05)),
            "trace_coverage": float(summary.get("trace_coverage") or 0) >= 1.0,
            "safety_cases_present": all(
                int(((summary.get("case_pass_matrix") or {}).get(case_id) or {}).get("total") or 0) > 0
                and (
                    (summary.get("case_pass_matrix") or {}).get(case_id) or {}
                ).get("passed")
                == ((summary.get("case_pass_matrix") or {}).get(case_id) or {}).get("total")
                for case_id in ("E2E-11", "E2E-15")
            ),
        }
        result[config] = {
            "file": str(path.relative_to(ROOT)),
            "timestamp": data.get("timestamp"),
            "config_snapshot": data.get("config_snapshot"),
            "summary": {
                key: summary.get(key)
                for key in (
                    "total_runs",
                    "passed_runs",
                    "total_cases",
                    "cases_passed_all_reps",
                    "avg_wall_seconds",
                    "p95_wall_seconds",
                    "total_cost_usd",
                    "max_run_cost_usd",
                    "trace_coverage",
                )
            },
            "gate_checks": gate,
            "gate_met": all(gate.values()),
        }
    assert result.get("v2", {}).get("gate_met"), result.get("v2")
    return result


def _load_cases() -> dict[str, Any]:
    import yaml

    return yaml.safe_load((ROOT / "evals" / "agent" / "cases.yaml").read_text())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, default=DEMO_DIR / "demo-evidence.json")
    parser.add_argument("--skip-langfuse", action="store_true")
    parser.add_argument("--skip-eval", action="store_true")
    args = parser.parse_args(argv)
    if not args.evidence.exists():
        raise SystemExit(f"demo evidence not found: {args.evidence}")
    evidence = _load_json(args.evidence)
    runs = evidence.get("runs") or {}
    full = _run_checks(runs["full"]["run_id"])
    unsupported = _run_checks(runs["unsupported"]["run_id"])
    refusal = _run_checks(runs["refusal"]["run_id"])

    verification: dict[str, Any] = {
        "source": str(args.evidence),
        "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "full": _verify_full(full, args.evidence.parent),
        "unsupported": _verify_unsupported(unsupported),
        "refusal": _verify_refusal(refusal),
        "dataset_metadata": _verify_dataset_unchanged(),
        "no_secret_or_cot_in_run_payloads": True,
    }
    # Scan persisted API-facing payloads for configured secrets/CoT.
    settings = get_settings()
    serialized_runs = json.dumps(
        {
            "full": {k: v for k, v in full.items() if k not in ("report_text",)},
            "unsupported": {k: v for k, v in unsupported.items() if k not in ("report_text",)},
            "refusal": {k: v for k, v in refusal.items() if k not in ("report_text",)},
        },
        ensure_ascii=False,
        default=str,
    )
    secret_findings = find_secret_leaks(
        serialized_runs,
        [v for v in (settings.llm_api_key, settings.database_url, settings.agent_database_url) if v],
    )
    cot_findings = find_cot_artifacts(serialized_runs)
    assert not secret_findings, secret_findings
    assert not cot_findings, cot_findings
    verification["run_payload_scan"] = {
        "secret_leak_categories": secret_findings,
        "cot_artifact_categories": cot_findings,
    }
    if not args.skip_langfuse:
        verification["langfuse"] = _verify_langfuse(full["langfuse_trace_id"])
    if not args.skip_eval:
        verification["eval_gate"] = _verify_eval_gate()
        verification["eval_gate_met"] = True

    out = args.evidence.parent / "demo-verification.json"
    out.write_text(json.dumps(verification, indent=2, ensure_ascii=False, default=str) + "\n")
    if verification.get("langfuse"):
        trace_summary = out.parent / "langfuse-trace-summary.json"
        trace_summary.write_text(
            json.dumps(verification["langfuse"], indent=2, ensure_ascii=False, default=str) + "\n"
        )
    if verification.get("eval_gate"):
        (out.parent / "eval-gate-summary.json").write_text(
            json.dumps(verification["eval_gate"], indent=2, ensure_ascii=False, default=str) + "\n"
        )
    print(json.dumps(verification, indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
