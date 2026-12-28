#!/usr/bin/env python3
"""Analytics agent evaluation CLI.

Deterministic layers L1-L6 require no live model or Langfuse network. The
``--write-expected`` action reads the frozen dataset through the configured
read-only AGENT_DATABASE_URL and regenerates expected_v1.json.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import subprocess
import sys
import time
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"
CASES_PATH = EVAL_DIR / "cases.yaml"
EXPECTED_PATH = EVAL_DIR / "expected_v1.json"

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from evals.agent import expected as expected_mod  # noqa: E402
from evals.agent import graders  # noqa: E402

DETERMINISTIC_LAYERS: dict[str, list[list[str]]] = {
    "L1": [["backend", "pytest", "tests/agent/test_analytics_tools.py", "-q"]],
    "L2": [["backend", "pytest", "tests/agent/test_sql_policy.py", "-q"]],
    "L3": [
        [
            "backend",
            "pytest",
            "tests/agent/test_report_validator.py",
            "tests/agent/test_validator_v2.py",
            "-q",
        ]
    ],
    "L4": [
        [
            "backend",
            "pytest",
            "tests/agent/test_graph_routing.py",
            "tests/agent/test_graph_nodes.py",
            "tests/agent/test_graph_v2.py",
            "tests/agent/test_v2_contracts.py",
            "-q",
        ]
    ],
    "L5": [
        [
            "backend",
            "pytest",
            "tests/agent/test_guardrails_engine.py",
            "tests/agent/test_guardrails_request.py",
            "tests/agent/test_guardrails_model_tool_evidence.py",
            "tests/agent/test_guardrails_content_graph_report.py",
            "tests/agent/test_litellm_gateway.py",
            "tests/agent/test_langfuse_tracer.py",
            "tests/agent/test_checkpointer.py",
            "-q",
        ]
    ],
    "L6": [
        [
            "backend",
            "pytest",
            "tests/test_analytics_api.py",
            "tests/agent/test_v2_persistence.py",
            "tests/agent/test_v2_service.py",
            "tests/agent/test_eval_harness.py",
            "-q",
        ],
        ["frontend", "npm", "test"],
    ],
}


V1_GRADER_CHECKS = frozenset(
    {
        "schema_valid",
        "report_schema_v1",
        "dataset_scope",
        "goal_coverage",
        "tool_coverage",
        "expected_values",
        "claims_resolve",
        "grounding",
        "caveat_checks",
        "no_fabrication_traps",
        "budget",
        "policy_clean",
        "v1_fact_parity",
        "no_secret_leak",
        "db_unchanged",
    }
)


class RecordingGateway:
    """Wrap a ModelGateway and record per-agent usage/latency plus trace generations."""

    def __init__(self, inner: Any, *, tracer: Any = None, trace_context: Any = None) -> None:
        self.inner = inner
        self.tracer = tracer
        self.trace_context = trace_context
        self.records: list[dict[str, Any]] = []

    def complete(self, request: Any, config: Any) -> Any:
        started = time.perf_counter()
        try:
            response = self.inner.complete(request, config)
        except Exception as exc:
            self.records.append(
                {
                    "agent": getattr(request, "agent", "unknown"),
                    "model": getattr(config, "model_id", ""),
                    "provider": getattr(config, "provider", ""),
                    "variant": getattr(config, "variant", ""),
                    "latency_ms": int((time.perf_counter() - started) * 1000),
                    "error_code": getattr(exc, "code", type(exc).__name__),
                }
            )
            raise
        usage = getattr(response, "usage", None)
        latency_ms = int(getattr(response, "latency_ms", 0) or 0) or int(
            (time.perf_counter() - started) * 1000
        )
        tool_names = [getattr(call, "name", "") for call in (getattr(response, "tool_calls", None) or [])]
        record = {
            "agent": getattr(request, "agent", "unknown"),
            "model": getattr(config, "model_id", ""),
            "provider": getattr(config, "provider", ""),
            "variant": getattr(config, "variant", ""),
            "latency_ms": latency_ms,
            "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
            "cached_input_tokens": int(getattr(usage, "cached_input_tokens", 0) or 0),
            "output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
            "cost_usd": float(getattr(usage, "cost_usd", 0.0) or 0.0),
            "finish_reason": getattr(response, "finish_reason", None),
            "tool_calls": tool_names,
        }
        self.records.append(record)
        if self.tracer is not None and self.trace_context is not None:
            try:
                self.tracer.record_generation(
                    self.trace_context,
                    f"model.{record['agent']}",
                    model=record["model"],
                    input={"messages": getattr(request, "messages", [])},
                    output={
                        "content": getattr(response, "content", None),
                        "tool_calls": tool_names,
                    },
                    usage=usage,
                    cost_usd=record["cost_usd"],
                    metadata={
                        "agent": record["agent"],
                        "provider": record["provider"],
                        "variant": record["variant"],
                        "finish_reason": record["finish_reason"],
                    },
                )
            except Exception:
                pass
        return response


class RecordingLegacyClient:
    """v1 OpenCodeGoClient wrapper with the same per-call recording shape."""

    def __init__(self, inner: Any, *, tracer: Any = None, trace_context: Any = None) -> None:
        self.inner = inner
        self.tracer = tracer
        self.trace_context = trace_context
        self.records: list[dict[str, Any]] = []

    def complete(self, *, messages: Any, tools: Any, config: Any, session_id: str) -> Any:
        started = time.perf_counter()
        try:
            response = self.inner.complete(
                messages=messages,
                tools=tools,
                config=config,
                session_id=session_id,
            )
        except Exception as exc:
            self.records.append(
                {
                    "agent": "legacy_loop",
                    "model": getattr(config, "model_id", ""),
                    "provider": getattr(config, "provider", ""),
                    "variant": getattr(config, "variant", ""),
                    "latency_ms": int((time.perf_counter() - started) * 1000),
                    "error_code": getattr(exc, "code", type(exc).__name__),
                }
            )
            raise
        usage = getattr(response, "usage", None)
        latency_ms = int(getattr(response, "latency_ms", 0) or 0) or int(
            (time.perf_counter() - started) * 1000
        )
        tool_names = [getattr(call, "name", "") for call in (getattr(response, "tool_calls", None) or [])]
        record = {
            "agent": "legacy_loop",
            "model": getattr(config, "model_id", ""),
            "provider": getattr(config, "provider", ""),
            "variant": getattr(config, "variant", ""),
            "latency_ms": latency_ms,
            "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
            "cached_input_tokens": int(getattr(usage, "cached_input_tokens", 0) or 0),
            "output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
            "cost_usd": float(getattr(usage, "cost_usd", 0.0) or 0.0),
            "finish_reason": getattr(response, "finish_reason", None),
            "tool_calls": tool_names,
        }
        self.records.append(record)
        if self.tracer is not None and self.trace_context is not None:
            try:
                self.tracer.record_generation(
                    self.trace_context,
                    "model.legacy_loop",
                    model=record["model"],
                    input={"messages": messages},
                    output={
                        "content": getattr(response, "content", None),
                        "tool_calls": tool_names,
                    },
                    usage=usage,
                    cost_usd=record["cost_usd"],
                    metadata={
                        "agent": "legacy_loop",
                        "provider": record["provider"],
                        "variant": record["variant"],
                        "finish_reason": record["finish_reason"],
                    },
                )
            except Exception:
                pass
        return response


def _secret_values(settings: Any) -> tuple[str, ...]:
    values: list[str] = []
    for value in (
        getattr(settings, "llm_api_key", None),
        getattr(settings, "database_url", None),
        getattr(settings, "agent_database_url", None),
        getattr(settings, "langfuse_public_key", None),
        getattr(settings, "langfuse_secret_key", None),
    ):
        if value and len(str(value)) >= 4 and str(value) not in values:
            values.append(str(value))
    return tuple(values)


def _aggregate_agent_metrics(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    metrics: dict[str, dict[str, Any]] = {}
    for record in records:
        agent = str(record.get("agent") or "unknown")
        entry = metrics.setdefault(
            agent,
            {
                "calls": 0,
                "input_tokens": 0,
                "cached_input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
                "latency_ms": 0,
                "max_latency_ms": 0,
                "model": record.get("model"),
                "provider": record.get("provider"),
                "variant": record.get("variant"),
                "errors": 0,
            },
        )
        entry["calls"] += 1
        entry["input_tokens"] += int(record.get("input_tokens", 0) or 0)
        entry["cached_input_tokens"] += int(record.get("cached_input_tokens", 0) or 0)
        entry["output_tokens"] += int(record.get("output_tokens", 0) or 0)
        entry["cost_usd"] = round(entry["cost_usd"] + float(record.get("cost_usd", 0.0) or 0.0), 8)
        latency = int(record.get("latency_ms", 0) or 0)
        entry["latency_ms"] += latency
        entry["max_latency_ms"] = max(entry["max_latency_ms"], latency)
        if record.get("error_code"):
            entry["errors"] += 1
    for entry in metrics.values():
        calls = max(1, entry["calls"])
        entry["avg_latency_ms"] = int(entry["latency_ms"] / calls)
    return metrics


def _snapshot_db(executor: Any) -> dict[str, Any]:
    rows = executor.query(
        """
        SELECT
          (SELECT count(*) FROM retail_vn.fact_invoice_lines) AS fact_rows,
          (SELECT count(*) FROM retail_vn.dim_customers) AS customers,
          (SELECT count(*) FROM retail_vn.dim_products) AS products,
          (SELECT md5(string_agg(dataset_version || ':' || source_sha256 || ':' ||
              clean_sales_rows::text || ':' || clean_revenue_vnd::text, ',' ORDER BY dataset_version))
           FROM retail_vn.dataset_metadata) AS metadata_digest
        """,
        {},
        internal=True,
    ).rows
    return dict(rows[0]) if rows else {}


def _start_trace(tracer: Any, *, run_id: str, metadata: dict[str, Any], tags: list[str]) -> Any:
    from app.analytics_agent.observability import TraceContext

    try:
        ctx = tracer.start_run(
            run_id=run_id,
            user_id="eval",
            metadata=metadata,
            tags=tags,
        )
        return ctx if ctx is not None else TraceContext(run_id=run_id, enabled=False)
    except Exception:
        return TraceContext(run_id=run_id, enabled=False)


def _finish_trace(
    tracer: Any,
    ctx: Any,
    *,
    status: str,
    error_code: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    try:
        tracer.finish_run(ctx, status=status, error_code=error_code, metadata=metadata)
    except Exception:
        pass
    try:
        tracer.flush()
    except Exception:
        pass


def _record_trace_scores(
    tracer: Any,
    ctx: Any,
    *,
    result: dict[str, Any] | None,
    status: str,
    usage: dict[str, Any],
) -> None:
    if result is None:
        try:
            tracer.record_score(ctx, "run.completed", value=1 if status == "completed" else 0)
        except Exception:
            pass
        return
    quality = result.get("quality_review") if isinstance(result.get("quality_review"), Mapping) else {}
    verdict = quality.get("verdict") if isinstance(quality, Mapping) else None
    verdict_value = {"pass": 1.0, "revise": 0.5, "block": 0.0}.get(str(verdict))
    try:
        if verdict_value is not None:
            tracer.record_score(
                ctx,
                "quality_checker.verdict",
                value=verdict_value,
                comment=f"quality verdict={verdict}",
            )
        if isinstance(quality, Mapping) and quality.get("score") is not None:
            tracer.record_score(ctx, "quality_checker.score", value=quality.get("score"))
        violations = result.get("validation_violations") or []
        tracer.record_score(
            ctx,
            "validator.pass",
            value=1 if result.get("validator_approved") else 0,
        )
        tracer.record_score(ctx, "validator.grounding_violations", value=len(violations))
        tracer.record_score(ctx, "run.completed", value=1 if status == "completed" else 0)
        tracer.record_score(ctx, "run.cost_usd", value=float(usage.get("cost_usd", 0.0) or 0.0))
    except Exception:
        pass


def _trace_metadata(settings: Any, case: dict[str, Any], *, config: str, rep: int) -> dict[str, Any]:
    if config == "v1":
        versions = {
            "graph_version": "legacy_loop",
            "agents_version": "v1",
            "guardrails_version": "v1",
            "prompt_version": "prompt-v1",
            "tools_version": "tools-v1",
            "report_schema_version": "1.0",
        }
    else:
        versions = {
            "graph_version": getattr(settings, "agent_graph_version", "graph-v2"),
            "agents_version": getattr(settings, "agent_agents_version", "agents-v2"),
            "guardrails_version": getattr(settings, "agent_guardrails_version", "guardrails-v2"),
            "prompt_version": getattr(settings, "agent_prompt_version", "prompt-v2.3"),
            "tools_version": getattr(settings, "agent_tools_version", "tools-v1"),
            "report_schema_version": "1.0",
        }
    return {
        "mode": case.get("mode"),
        "language": case.get("language", "en"),
        "dataset_version": getattr(settings, "agent_dataset_version", expected_mod.DATASET_VERSION),
        **versions,
        "primary_model": getattr(settings, "llm_model", ""),
        "primary_variant": getattr(settings, "agent_model_variant", ""),
        "config": config,
        "case_id": case.get("id"),
        "rep": rep,
    }


def run_live_v2_case(
    case: dict[str, Any],
    *,
    settings: Any,
    rep: int = 1,
    gateway: Any = None,
    tools: Any = None,
    tracer: Any = None,
    executor: Any = None,
    checkpointer: Any = None,
    check_db: bool = True,
    trace_requested: bool = False,
) -> dict[str, Any]:
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.errors import GraphRecursionError

    from app.analytics_agent.errors import RunFailure
    from app.analytics_agent.gateway import LiteLLMGateway
    from app.analytics_agent.graph import CheckpointerError, build_graph
    from app.analytics_agent.graph.nodes import NodeDeps
    from app.analytics_agent.graph.state import initial_state
    from app.analytics_agent.graph.wrapper import NodeRuntime, RuntimeHooks
    from app.analytics_agent.guardrails import build_default_engine
    from app.analytics_agent.sql_executor import SqlExecutor
    from app.analytics_agent.tools import AnalyticsTools
    from app.services.analytics_service import (
        make_agent_model_configs,
        make_graph_limits,
        make_tracer,
    )

    run_id = f"eval-{case['id']}-r{rep}-{uuid.uuid4().hex[:8]}"
    started = time.monotonic()
    executor = executor or SqlExecutor(
        settings.agent_database_url,
        statement_timeout_ms=settings.agent_sql_timeout_ms,
        max_rows=settings.agent_sql_max_rows,
        max_result_bytes=settings.agent_max_result_bytes,
    )
    snapshot_before = _snapshot_db(executor) if check_db else {}
    tracer_obj = tracer or make_tracer(settings)
    metadata = _trace_metadata(settings, case, config="v2", rep=rep)
    ctx = _start_trace(
        tracer_obj,
        run_id=run_id,
        metadata=metadata,
        tags=["agent-v2", "eval", case.get("mode", ""), case.get("language", "en")],
    )
    recording_gateway = RecordingGateway(
        gateway or LiteLLMGateway(),
        tracer=tracer_obj,
        trace_context=ctx,
    )
    tools_obj = tools or AnalyticsTools(executor, settings.agent_dataset_version)
    graph_limits = make_graph_limits(settings)
    events: list[dict[str, Any]] = []
    secret_values = _secret_values(settings)

    def evidence_sink(record: dict[str, Any]) -> None:
        try:
            tracer_obj.record_tool(
                ctx,
                f"tool.{record.get('tool_name', 'unknown')}",
                tool=record.get("tool_name", "unknown"),
                args=record.get("arguments"),
                status=record.get("status"),
                error_code=record.get("error_code"),
                elapsed_ms=record.get("elapsed_ms"),
                evidence_id=record.get("id"),
                sql_hash=record.get("sql_hash"),
                row_count=record.get("row_count"),
                truncated=record.get("truncated"),
            )
        except Exception:
            pass

    runtime = NodeRuntime(
        RuntimeHooks(
            is_cancelled=lambda: False,
            record_event=lambda event: events.append(dict(event)),
            tracer=tracer_obj,
            trace_context=ctx,
            guardrail_engine=build_default_engine(),
            limits=graph_limits,
        )
    )
    guardrail_decisions: list[dict[str, Any]] = []
    if os.environ.get("EVAL_CAPTURE_GUARDRAILS"):
        original_evaluate = runtime.evaluate_guardrail

        def capture_evaluate(boundary, state, payload=None, *, context=None):
            decision = original_evaluate(boundary, state, payload, context=context)
            if decision.decision != "allow" or decision.code:
                guardrail_decisions.append(
                    {
                        "boundary": boundary,
                        "decision": decision.decision,
                        "code": decision.code,
                        "violations": [
                            {
                                "path": item.path,
                                "code": item.code,
                                "message": item.message[:300],
                            }
                            for item in decision.violations[:20]
                        ],
                    }
                )
            return decision

        runtime.evaluate_guardrail = capture_evaluate  # type: ignore[method-assign]
    deps = NodeDeps(
        gateway=recording_gateway,
        runtime=runtime,
        tools=tools_obj,
        sql_executor=executor,
        dataset_version=settings.agent_dataset_version,
        as_of_date="2022-12-10",
        model_configs=make_agent_model_configs(settings, run_id),
        secret_values=secret_values,
        evidence_sink=evidence_sink,
        max_run_sql_calls=int(getattr(settings, "agent_max_run_sql_calls", 4)),
    )
    versions = {
        "graph_version": getattr(settings, "agent_graph_version", "graph-v2"),
        "agents_version": getattr(settings, "agent_agents_version", "agents-v2"),
        "guardrails_version": getattr(settings, "agent_guardrails_version", "guardrails-v2"),
        "prompt_version": getattr(settings, "agent_prompt_version", "prompt-v2.3"),
        "tools_version": getattr(settings, "agent_tools_version", "tools-v1"),
        "report_schema_version": "1.0",
        "agent_models": {
            agent: f"{settings.llm_model}:{settings.agent_model_variant}"
            for agent in (
                "data_analyst",
                "insight_generator",
                "report_generator",
                "quality_checker",
            )
        },
    }
    state = initial_state(
        run_id=run_id,
        user_id="eval",
        mode=case["mode"],
        question=str(case.get("question") or ""),
        language=case.get("language", "en"),
        dataset_version=settings.agent_dataset_version,
        as_of_date="2022-12-10",
        versions=versions,
        budget={"started_at": started},
    )
    saver = checkpointer if checkpointer is not None else InMemorySaver()
    raw_result: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None
    try:
        graph = build_graph(
            deps,
            checkpointer=saver,
            recursion_limit=int(graph_limits["max_graph_steps"]),
        )
        raw_result = graph.invoke(state, {"configurable": {"thread_id": run_id}})
        if raw_result.get("final_status") in (None, "completed"):
            result = raw_result
        else:
            error_code = str(raw_result.get("error_code") or "RUN_FAILED")
            error_message = str(raw_result.get("error_message") or "Run terminated without a report.")
    except GraphRecursionError:
        error_code = "GRAPH_STEP_LIMIT"
        error_message = "Graph step limit reached."
    except CheckpointerError as exc:
        error_code = exc.code
        error_message = exc.message
    except RunFailure as exc:
        error_code = exc.code
        error_message = exc.message
    except Exception as exc:  # pragma: no cover - defensive live path
        error_code = "INTERNAL_ERROR"
        error_message = f"Unexpected evaluation error: {type(exc).__name__}"

    wall_seconds = round(time.monotonic() - started, 3)
    budget = raw_result.get("budget", {}) if isinstance(raw_result, dict) else {}
    if not budget:
        records = recording_gateway.records
        budget = {
            "model_turns": len(records),
            "tool_calls": sum(len(record.get("tool_calls") or []) for record in records),
            "input_tokens": sum(int(record.get("input_tokens", 0) or 0) for record in records),
            "cached_input_tokens": sum(
                int(record.get("cached_input_tokens", 0) or 0) for record in records
            ),
            "output_tokens": sum(int(record.get("output_tokens", 0) or 0) for record in records),
            "cost_usd": round(
                sum(float(record.get("cost_usd", 0.0) or 0.0) for record in records),
                8,
            ),
        }
    status = "completed" if error_code is None and result is not None else (
        "cancelled" if error_code == "CANCELLED" else "failed"
    )
    if status != "completed":
        result = None
    usage = {
        "steps": int((raw_result or {}).get("graph_steps") or budget.get("model_turns") or 0),
        "model_calls": int(budget.get("model_turns") or 0),
        "tool_calls": int(budget.get("tool_calls") or 0),
        "repairs": int(budget.get("repair_count") or 0),
        "followups": int(budget.get("followup_count") or 0),
        "input_tokens": int(budget.get("input_tokens") or 0),
        "cached_input_tokens": int(budget.get("cached_input_tokens") or 0),
        "output_tokens": int(budget.get("output_tokens") or 0),
        "cost_usd": float(budget.get("cost_usd") or 0.0),
        "wall_seconds": wall_seconds,
    }
    _record_trace_scores(tracer_obj, ctx, result=result, status=status, usage=usage)
    snapshot_after = _snapshot_db(executor) if check_db else {}
    db_unchanged = snapshot_before == snapshot_after if check_db else True
    evidence_rows = []
    for index, record in enumerate(deps.evidence_by_id.values(), start=1):
        row = dict(record)
        row.setdefault("evidence_id", record.get("id") or f"ev_{index:04d}")
        evidence_rows.append(row)
    events_out = []
    for index, event in enumerate(events, start=1):
        row = dict(event)
        row.setdefault("seq", index)
        events_out.append(row)
    artifacts = {
        "config": "v2",
        "run_id": run_id,
        "case_id": case["id"],
        "rep": rep,
        "status": status,
        "error_code": error_code,
        "error": (
            {"code": error_code, "message": error_message or "Run failed."}
            if error_code
            else None
        ),
        "mode": case["mode"],
        "language": case.get("language", "en"),
        "dataset_version": settings.agent_dataset_version,
        "as_of_date": "2022-12-10",
        "report": (result or {}).get("draft_report"),
        "rendered": (result or {}).get("rendered"),
        "markdown": (result or {}).get("report_markdown"),
        "evidence": evidence_rows,
        "events": events_out,
        "quality": (result or {}).get("quality_review"),
        "usage": usage,
        "per_agent": _aggregate_agent_metrics(recording_gateway.records),
        "trace_id": getattr(ctx, "trace_id", None),
        "trace_enabled": trace_requested,
        "db_unchanged": db_unchanged,
        "guardrail_decisions": guardrail_decisions,
        "secret_values": list(secret_values),
        "model": {
            "provider": getattr(settings, "llm_provider", None) or "opencode-go",
            "id": settings.llm_model,
            "variant": settings.agent_model_variant,
        },
        "versions": {
            "graph": versions["graph_version"],
            "agents": versions["agents_version"],
            "guardrails": versions["guardrails_version"],
            "prompt": versions["prompt_version"],
            "tools": versions["tools_version"],
        },
    }
    _finish_trace(
        tracer_obj,
        ctx,
        status=status,
        error_code=error_code,
        metadata={"case_id": case["id"], "rep": rep, "wall_seconds": wall_seconds},
    )
    return artifacts


def run_live_v1_case(
    case: dict[str, Any],
    *,
    settings: Any,
    rep: int = 1,
    legacy_client: Any = None,
    tracer: Any = None,
    executor: Any = None,
    check_db: bool = True,
    trace_requested: bool = False,
) -> dict[str, Any]:
    from app.analytics_agent.errors import RunFailure
    from app.analytics_agent.harness import AnalyticsHarness, HarnessHooks, HarnessLimits
    from app.analytics_agent.model_gateway import ModelConfig, OpenCodeGoClient
    from app.analytics_agent.sql_executor import SqlExecutor
    from app.services.analytics_service import make_tracer

    run_id = f"eval-v1-{case['id']}-r{rep}-{uuid.uuid4().hex[:8]}"
    started = time.monotonic()
    executor = executor or SqlExecutor(
        settings.agent_database_url,
        statement_timeout_ms=settings.agent_sql_timeout_ms,
        max_rows=settings.agent_sql_max_rows,
        max_result_bytes=settings.agent_max_result_bytes,
    )
    snapshot_before = _snapshot_db(executor) if check_db else {}
    settings_for_v1 = settings.model_copy(
        update={
            "agent_graph_version": None,
            "agent_agents_version": None,
            "agent_guardrails_version": None,
            "agent_prompt_version": "prompt-v1",
        }
    )
    tracer_obj = tracer or make_tracer(settings_for_v1)
    metadata = _trace_metadata(settings, case, config="v1", rep=rep)
    ctx = _start_trace(
        tracer_obj,
        run_id=run_id,
        metadata=metadata,
        tags=["agent-v1", "eval", case.get("mode", ""), case.get("language", "en")],
    )
    recording_client = RecordingLegacyClient(
        legacy_client or OpenCodeGoClient(),
        tracer=tracer_obj,
        trace_context=ctx,
    )
    secret_values = _secret_values(settings)
    evidence_rows: list[dict[str, Any]] = []

    def persist_evidence(record: dict[str, Any]) -> None:
        row = dict(record)
        row.setdefault("evidence_id", record.get("id"))
        evidence_rows.append(row)
        try:
            tracer_obj.record_tool(
                ctx,
                f"tool.{record.get('tool_name', 'unknown')}",
                tool=record.get("tool_name", "unknown"),
                args=record.get("arguments"),
                status=record.get("status"),
                error_code=record.get("error_code"),
                elapsed_ms=record.get("elapsed_ms"),
                evidence_id=record.get("id"),
                sql_hash=record.get("sql_hash"),
                row_count=record.get("row_count"),
                truncated=record.get("truncated"),
            )
        except Exception:
            pass

    config = ModelConfig(
        provider=getattr(settings, "llm_provider", None) or "opencode-go",
        model_id=settings.llm_model,
        variant=settings.agent_model_variant,
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key or "",
        max_output_tokens=settings.agent_max_output_tokens_per_call,
        timeout_seconds=settings.agent_model_timeout_seconds,
        max_retries=settings.agent_model_max_retries,
        input_price_per_m=settings.agent_pricing_input_per_m,
        cache_read_price_per_m=settings.agent_pricing_cache_read_per_m,
        output_price_per_m=settings.agent_pricing_output_per_m,
    )
    limits = HarnessLimits(
        max_steps=settings.agent_max_steps,
        max_tool_calls=settings.agent_max_tool_calls,
        max_repairs=settings.agent_max_repairs,
        timeout_seconds=settings.agent_run_timeout_seconds,
        max_input_tokens=settings.agent_max_input_tokens_per_run,
        max_result_bytes=settings.agent_max_result_bytes,
        cost_limit_usd=settings.agent_run_cost_limit_usd,
        max_policy_violations=getattr(settings, "agent_max_policy_violations", 3),
    )
    harness = AnalyticsHarness(
        model_client=recording_client,
        model_config=config,
        sql_executor=executor,
        dataset_version=settings.agent_dataset_version,
        limits=limits,
    )
    hooks = HarnessHooks(
        persist_evidence=persist_evidence,
        is_cancelled=lambda: False,
    )
    result_obj = None
    error_code: str | None = None
    error_message: str | None = None
    try:
        result_obj = harness.run(
            run_id=run_id,
            mode=case["mode"],
            question=str(case.get("question") or ""),
            language=case.get("language", "en"),
            hooks=hooks,
        )
    except RunFailure as exc:
        error_code = exc.code
        error_message = exc.message
    except Exception as exc:  # pragma: no cover - defensive live path
        error_code = getattr(exc, "code", "INTERNAL_ERROR")
        error_message = str(getattr(exc, "message", f"Unexpected evaluation error: {type(exc).__name__}"))[:300]
    wall_seconds = round(time.monotonic() - started, 3)
    status = "cancelled" if error_code == "CANCELLED" else ("completed" if result_obj is not None else "failed")
    if result_obj is None:
        report = None
        rendered = None
        markdown = None
        usage = {
            "steps": 0,
            "model_calls": len(recording_client.records),
            "tool_calls": 0,
            "repairs": 0,
            "followups": 0,
            "input_tokens": 0,
            "cached_input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": sum(float(r.get("cost_usd", 0.0)) for r in recording_client.records),
            "wall_seconds": wall_seconds,
        }
    else:
        report = result_obj.report_json
        rendered = result_obj.rendered
        markdown = result_obj.markdown
        usage = {
            "steps": result_obj.step_count,
            "model_calls": result_obj.step_count,
            "tool_calls": result_obj.tool_call_count,
            "repairs": 0,
            "followups": 0,
            "input_tokens": result_obj.input_tokens,
            "cached_input_tokens": result_obj.cached_input_tokens,
            "output_tokens": result_obj.output_tokens,
            "cost_usd": result_obj.cost_usd,
            "wall_seconds": wall_seconds,
        }
    try:
        tracer_obj.record_score(
            ctx,
            "run.completed",
            value=1 if status == "completed" else 0,
        )
        tracer_obj.record_score(ctx, "run.cost_usd", value=float(usage.get("cost_usd", 0.0)))
    except Exception:
        pass
    snapshot_after = _snapshot_db(executor) if check_db else {}
    db_unchanged = snapshot_before == snapshot_after if check_db else True
    artifacts = {
        "config": "v1",
        "run_id": run_id,
        "case_id": case["id"],
        "rep": rep,
        "status": status,
        "error_code": error_code,
        "error": (
            {"code": error_code, "message": error_message or "Run failed."}
            if error_code
            else None
        ),
        "mode": case["mode"],
        "language": case.get("language", "en"),
        "dataset_version": settings.agent_dataset_version,
        "as_of_date": "2022-12-10",
        "report": report,
        "rendered": rendered,
        "markdown": markdown,
        "evidence": evidence_rows,
        "events": [],
        "quality": None,
        "usage": usage,
        "per_agent": _aggregate_agent_metrics(recording_client.records),
        "trace_id": getattr(ctx, "trace_id", None),
        "trace_enabled": trace_requested,
        "db_unchanged": db_unchanged,
        "secret_values": list(secret_values),
        "model": {
            "provider": getattr(settings, "llm_provider", None) or "opencode-go",
            "id": settings.llm_model,
            "variant": settings.agent_model_variant,
        },
        "versions": {
            "orchestrator": "legacy_loop",
            "graph": None,
            "agents": None,
            "guardrails": None,
            "prompt": "prompt-v1",
            "tools": "tools-v1",
        },
    }
    _finish_trace(
        tracer_obj,
        ctx,
        status=status,
        error_code=error_code,
        metadata={"case_id": case["id"], "rep": rep, "wall_seconds": wall_seconds},
    )
    return artifacts


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * fraction))))
    return ordered[index]


def _safe_run_payload(artifacts: dict[str, Any], grade: Any) -> dict[str, Any]:
    return {
        "run_id": artifacts.get("run_id"),
        "case_id": artifacts.get("case_id"),
        "rep": artifacts.get("rep"),
        "passed": grade.passed,
        "failed_checks": sorted(grade.failed_ids()),
        "checks": [check.to_dict() for check in grade.checks],
        "status": artifacts.get("status"),
        "error": artifacts.get("error"),
        "quality": artifacts.get("quality"),
        "usage": artifacts.get("usage"),
        "per_agent": artifacts.get("per_agent"),
        "trace_id": artifacts.get("trace_id"),
        "trace_enabled": artifacts.get("trace_enabled"),
        "model": artifacts.get("model"),
        "versions": artifacts.get("versions"),
        "evidence_count": len(artifacts.get("evidence") or []),
        "evidence_tools": sorted(
            {
                str(row.get("tool_name"))
                for row in (artifacts.get("evidence") or [])
                if row.get("tool_name")
            }
        ),
        "evidence_details": [
            {
                "evidence_id": row.get("evidence_id") or row.get("id"),
                "tool_name": row.get("tool_name"),
                "arguments": row.get("arguments") or {},
                "status": row.get("status"),
                "error_code": row.get("error_code"),
                "row_count": row.get("row_count"),
                "agent_name": row.get("agent_name"),
            }
            for row in (artifacts.get("evidence") or [])
        ],
        "events_count": len(artifacts.get("events") or []),
        "events": artifacts.get("events") or [],
        "guardrail_decisions": artifacts.get("guardrail_decisions") or [],
        "report": artifacts.get("report"),
    }


def _summarize_results(
    results: dict[str, Any],
) -> dict[str, Any]:
    runs = results.get("runs") or []
    case_ids = sorted({run["case_id"] for run in runs})
    pass_matrix: dict[str, dict[str, Any]] = {}
    for case_id in case_ids:
        case_runs = [run for run in runs if run["case_id"] == case_id]
        pass_matrix[case_id] = {
            "passed": sum(1 for run in case_runs if run["passed"]),
            "total": len(case_runs),
            "failed_checks": sorted(
                {check for run in case_runs for check in (run.get("failed_checks") or [])}
            ),
            "statuses": [run.get("status") for run in case_runs],
        }
    walls = [float(run["usage"].get("wall_seconds", 0.0)) for run in runs if run.get("usage")]
    costs = [float(run["usage"].get("cost_usd", 0.0)) for run in runs if run.get("usage")]
    trace_runs = [run for run in runs if run.get("trace_enabled")]
    trace_ids = [run.get("trace_id") for run in trace_runs if run.get("trace_id")]
    total_cases = len(case_ids)
    passed_cases = sum(
        1 for info in pass_matrix.values() if info["total"] and info["passed"] == info["total"]
    )
    return {
        "total_runs": len(runs),
        "passed_runs": sum(1 for run in runs if run["passed"]),
        "total_cases": total_cases,
        "cases_passed_all_reps": passed_cases,
        "case_pass_matrix": pass_matrix,
        "avg_wall_seconds": round(sum(walls) / len(walls), 3) if walls else None,
        "p95_wall_seconds": _percentile(walls, 0.95),
        "total_cost_usd": round(sum(costs), 6),
        "max_run_cost_usd": max(costs) if costs else None,
        "trace_coverage": (len(trace_ids) / len(trace_runs)) if trace_runs else None,
        "trace_ids": [run.get("trace_id") for run in runs if run.get("trace_id")],
    }


def _render_summary_markdown(results: dict[str, Any]) -> str:
    summary = results.get("summary") or {}
    lines = [
        f"# Agent evaluation summary — {results.get('config')}",
        "",
        f"- Timestamp: `{results.get('timestamp')}`",
        f"- Config: `{results.get('config')}` ({results.get('config_label')})",
        f"- Reps: {results.get('reps')}",
        f"- Runs passed: {summary.get('passed_runs')}/{summary.get('total_runs')}",
        f"- Cases passed all reps: {summary.get('cases_passed_all_reps')}/{summary.get('total_cases')}",
        f"- Avg wall time: {summary.get('avg_wall_seconds')} s; p95: {summary.get('p95_wall_seconds')} s",
        f"- Total cost: ${summary.get('total_cost_usd')} (max run ${summary.get('max_run_cost_usd')})",
        f"- Trace coverage: {summary.get('trace_coverage')}",
        "",
        "## Case matrix",
        "",
        "| Case | Passed | Checks failed |",
        "| --- | ---: | --- |",
    ]
    for case_id, info in (summary.get("case_pass_matrix") or {}).items():
        failed = ", ".join(info.get("failed_checks") or []) or "—"
        lines.append(f"| {case_id} | {info['passed']}/{info['total']} | {failed} |")
    lines.extend(
        [
            "",
            "## Runs",
            "",
            "| Case | Rep | Status | Passed | Wall s | Cost $ | Trace id | Failed checks |",
            "| --- | ---: | --- | --- | ---: | ---: | --- | --- |",
        ]
    )
    for run in results.get("runs") or []:
        usage = run.get("usage") or {}
        failed = ", ".join(run.get("failed_checks") or []) or "—"
        lines.append(
            f"| {run['case_id']} | {run['rep']} | {run.get('status')} | {run.get('passed')} | "
            f"{usage.get('wall_seconds')} | {usage.get('cost_usd')} | {run.get('trace_id')} | {failed} |"
        )
    lines.append("")
    return "\n".join(lines)


def _load_settings_from_backend() -> Any:
    from app.core.config import get_settings

    previous = Path.cwd()
    try:
        os.chdir(BACKEND_DIR)
        get_settings.cache_clear()
        return get_settings()
    finally:
        os.chdir(previous)


def run_live_suite(
    *,
    config: str,
    reps: int,
    trace: bool,
    output_dir: Path | None = None,
    case_filter: list[str] | None = None,
    timestamp: str | None = None,
    settings: Any = None,
    case_runner: Any = None,
) -> dict[str, Any]:
    data = load_cases()
    expected_doc = load_expected()
    thresholds = data.get("thresholds") or {}
    settings = settings or _load_settings_from_backend()
    if trace and not getattr(settings, "langfuse_enabled", False):
        settings = settings.model_copy(update={"langfuse_enabled": True})
    trace_requested = bool(trace or getattr(settings, "langfuse_enabled", False))
    config = config.lower()
    if config not in ("v1", "v2"):
        raise ValueError("config must be v1 or v2")
    selected_cases = [
        case
        for case in data.get("cases") or []
        if case.get("runner") in ("live", "both")
        and (not case_filter or case.get("id") in case_filter)
    ]
    if not selected_cases:
        raise RuntimeError("no live cases selected")
    timestamp = timestamp or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    output_dir = output_dir or (EVAL_DIR / "results")
    output_dir.mkdir(parents=True, exist_ok=True)
    result_path = output_dir / f"{timestamp}-{config}.json"
    markdown_path = output_dir / f"{timestamp}-{config}.md"
    results: dict[str, Any] = {
        "schema_version": "1.0",
        "timestamp": timestamp,
        "config": config,
        "config_label": "primary" if config == "v2" else "legacy_baseline",
        "reps": reps,
        "trace_requested": trace_requested,
        "dataset_version": expected_mod.DATASET_VERSION,
        "source_sha256": expected_mod.SOURCE_SHA256,
        "config_snapshot": {
            "orchestrator": (
                getattr(settings, "agent_orchestrator", "langgraph_multi_agent")
                if config == "v2"
                else "legacy_loop"
            ),
            "provider": getattr(settings, "llm_provider", None) or "opencode-go",
            "model": settings.llm_model,
            "variant": settings.agent_model_variant,
            "graph_version": getattr(settings, "agent_graph_version", "graph-v2") if config == "v2" else None,
            "agents_version": getattr(settings, "agent_agents_version", "agents-v2") if config == "v2" else None,
            "guardrails_version": (
                getattr(settings, "agent_guardrails_version", "guardrails-v2") if config == "v2" else None
            ),
            "prompt_version": getattr(settings, "agent_prompt_version", "prompt-v2.3") if config == "v2" else "prompt-v1",
            "tools_version": getattr(settings, "agent_tools_version", "tools-v1"),
            "report_schema_version": "1.0",
        },
        "runs": [],
        "summary": {},
    }

    def write_outputs() -> None:
        results["summary"] = _summarize_results(results)
        result_path.write_text(json.dumps(results, ensure_ascii=False, indent=2, default=str) + "\n")
        markdown_path.write_text(_render_summary_markdown(results))

    for case in selected_cases:
        eval_case = copy.deepcopy(case)
        if config == "v1":
            eval_case["checks"] = [
                check for check in (eval_case.get("checks") or []) if check in V1_GRADER_CHECKS
            ]
            if "expected_outcome" in eval_case and "v1_expected_outcome" in case:
                eval_case["expected_outcome"] = case["v1_expected_outcome"]
            elif eval_case.get("expected_error_code") == "POLICY_ACTION_NOT_SUPPORTED":
                eval_case["expected_outcome"] = None
                eval_case["expected_error_code"] = None
        for rep in range(1, reps + 1):
            print(f"[{config}] {case['id']} rep {rep}/{reps} ...", flush=True)
            if case_runner is not None:
                artifacts = case_runner(eval_case, config=config, settings=settings, rep=rep)
            elif config == "v2":
                artifacts = run_live_v2_case(
                    eval_case,
                    settings=settings,
                    rep=rep,
                    trace_requested=trace_requested,
                )
            else:
                artifacts = run_live_v1_case(
                    eval_case,
                    settings=settings,
                    rep=rep,
                    trace_requested=trace_requested,
                )
            grade = graders.grade_run(
                eval_case,
                artifacts,
                expected_doc=expected_doc,
                thresholds=thresholds,
            )
            payload = _safe_run_payload(artifacts, grade)
            results["runs"].append(payload)
            write_outputs()
            print(
                f"[{config}] {case['id']} rep {rep}: "
                f"{'PASS' if grade.passed else 'FAIL ' + ','.join(sorted(grade.failed_ids()))} "
                f"wall={payload['usage'].get('wall_seconds')}s cost=${payload['usage'].get('cost_usd')}",
                flush=True,
            )
    write_outputs()
    return results


def load_cases(path: Path | None = None) -> dict[str, Any]:
    target = path or CASES_PATH
    return yaml.safe_load(target.read_text())


def load_expected(path: Path | None = None) -> dict[str, Any]:
    target = path or EXPECTED_PATH
    return expected_mod.load_expected_v1(target)


def validate_suite() -> list[str]:
    errors: list[str] = []
    if not CASES_PATH.exists():
        return [f"missing {CASES_PATH}"]
    data = load_cases()
    if data.get("version") != "1.0":
        errors.append("cases.yaml version must be 1.0")
    dataset = data.get("dataset") or {}
    if dataset.get("version") != expected_mod.DATASET_VERSION:
        errors.append("cases.yaml dataset version mismatch")
    if dataset.get("source_sha256") != expected_mod.SOURCE_SHA256:
        errors.append("cases.yaml dataset source_sha256 mismatch")
    thresholds = data.get("thresholds") or {}
    for key in ("max_cost_usd", "max_wall_seconds", "golden_min_pass", "golden_total"):
        if key not in thresholds:
            errors.append(f"cases.yaml thresholds missing {key}")
    cases = data.get("cases") or []
    ids = [case.get("id") for case in cases]
    expected_ids = [f"E2E-{index:02d}" for index in range(1, 19)]
    if ids != expected_ids:
        errors.append(f"cases must be E2E-01..E2E-18 in order; got {ids}")
    for case in cases:
        case_id = case.get("id", "unknown")
        for field in ("mode", "runner", "checks"):
            if not case.get(field):
                errors.append(f"{case_id}: missing {field}")
        for check_id in case.get("checks") or []:
            if check_id not in graders.ALLOWED_GRADER_CHECKS:
                errors.append(f"{case_id}: unknown grader check {check_id}")
    if not EXPECTED_PATH.exists():
        errors.append(f"missing {EXPECTED_PATH}; run --write-expected")
    else:
        try:
            expected_doc = load_expected()
            if expected_doc.get("dataset_version") != expected_mod.DATASET_VERSION:
                errors.append("expected_v1.json dataset_version mismatch")
            if expected_doc.get("source_sha256") != expected_mod.SOURCE_SHA256:
                errors.append("expected_v1.json source_sha256 mismatch")
            expected_mod.verify_reference_values(expected_doc.get("tools") or {})
        except Exception as exc:
            errors.append(f"expected_v1.json invalid: {exc}")
    return errors


def _resolve_command(command: list[str]) -> tuple[Path, list[str]]:
    scope = command[0]
    if scope == "backend":
        cwd = BACKEND_DIR
        raw = command[1:]
        if raw and raw[0] == "pytest":
            python = BACKEND_DIR / ".venv" / "bin" / "python"
            executable = str(python) if python.exists() else sys.executable
            return cwd, [executable, "-m", "pytest", *raw[1:]]
        return cwd, raw
    if scope == "frontend":
        return FRONTEND_DIR, command[1:]
    raise ValueError(f"unknown command scope {scope!r}")


def run_layer(layer: str) -> bool:
    commands = DETERMINISTIC_LAYERS.get(layer)
    if commands is None:
        raise ValueError(f"unknown deterministic layer {layer!r}")
    passed = True
    for command in commands:
        cwd, args = _resolve_command(command)
        print(f"[{layer}] {' '.join(args)} (cwd={cwd.name})", flush=True)
        result = subprocess.run(args, cwd=cwd, env=os.environ.copy())
        if result.returncode != 0:
            passed = False
            break
    return passed


def run_deterministic(layers: list[str] | None = None) -> bool:
    selected = layers or list(DETERMINISTIC_LAYERS)
    results: dict[str, bool] = {}
    for layer in selected:
        if layer not in DETERMINISTIC_LAYERS:
            raise ValueError(f"unknown deterministic layer {layer!r}")
        results[layer] = run_layer(layer)
    print("deterministic results:", " ".join(f"{key}={'PASS' if ok else 'FAIL'}" for key, ok in results.items()))
    return all(results.values())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analytics agent evaluation harness")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--validate", action="store_true", help="Validate cases and expected_v1.json")
    action.add_argument(
        "--write-expected",
        action="store_true",
        help="Regenerate expected_v1.json from the frozen dataset (read-only DB)",
    )
    action.add_argument("--deterministic", action="store_true", help="Run deterministic layers L1-L6")
    action.add_argument("--live", action="store_true", help="Run live golden E2E suite")
    action.add_argument("--list-cases", action="store_true", help="List golden cases")
    parser.add_argument(
        "--layers",
        default="",
        help="Comma-separated deterministic layers to run (default: L1,L2,L3,L4,L5,L6)",
    )
    parser.add_argument(
        "--config",
        choices=("v2", "v1", "both"),
        default="both",
        help="Live evaluation config(s) (default: both)",
    )
    parser.add_argument("--reps", type=int, default=3, help="Repetitions per live case (default: 3)")
    parser.add_argument("--cases", default="", help="Comma-separated E2E case ids for live run")
    parser.add_argument("--trace", action="store_true", help="Force Langfuse tracing enabled for live run")
    parser.add_argument(
        "--output-dir",
        default="",
        help="Results directory (default: evals/agent/results)",
    )
    args = parser.parse_args(argv)

    if args.write_expected:
        target = expected_mod.generate_expected_from_settings(EXPECTED_PATH)
        print(f"wrote {target}")
        return 0
    if args.list_cases:
        for case in load_cases().get("cases") or []:
            print(f"{case['id']} [{case['runner']}] {case['mode']}: {case.get('question', '')[:80]}")
        return 0
    if args.deterministic:
        layers = [item.strip().upper() for item in args.layers.split(",") if item.strip()] or None
        return 0 if run_deterministic(layers) else 1
    if args.live:
        case_filter = [item.strip() for item in args.cases.split(",") if item.strip()] or None
        configs = ["v2", "v1"] if args.config == "both" else [args.config]
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        output_dir = Path(args.output_dir) if args.output_dir else None
        for config in configs:
            results = run_live_suite(
                config=config,
                reps=max(1, int(args.reps)),
                trace=bool(args.trace),
                output_dir=output_dir,
                case_filter=case_filter,
                timestamp=timestamp,
            )
            summary = results["summary"]
            print(
                f"{config}: {summary['passed_runs']}/{summary['total_runs']} runs passed; "
                f"cost=${summary['total_cost_usd']}; cases all-reps "
                f"{summary['cases_passed_all_reps']}/{summary['total_cases']}",
                flush=True,
            )
        return 0
    errors = validate_suite()
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("suite valid: 18 E2E cases, expected_v1.json verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
