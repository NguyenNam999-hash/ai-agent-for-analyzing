"""Analytics run orchestration, persistence and in-process worker."""

from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from collections.abc import Mapping
from datetime import UTC, date, datetime, time as datetime_time, timedelta
from typing import Any

from langgraph.errors import GraphRecursionError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.analytics_agent.contracts import DEFAULT_FULL_QUESTION, GOAL_KEYS
from app.analytics_agent.errors import RunFailure, ToolError
from app.analytics_agent.gateway import AgentModelConfig, LiteLLMGateway
from app.analytics_agent.graph import (
    ORCHESTRATOR_V2,
    CheckpointerError,
    build_checkpointer,
    build_graph,
    resolve_orchestrator,
)
from app.analytics_agent.graph.nodes import NodeDeps
from app.analytics_agent.graph.state import initial_state
from app.analytics_agent.graph.wrapper import NodeRuntime, RuntimeHooks
from app.analytics_agent.guardrails import build_default_engine
from app.analytics_agent.guardrails.graph import DEFAULT_GRAPH_LIMITS
from app.analytics_agent.harness import AnalyticsHarness, HarnessHooks, HarnessLimits
from app.analytics_agent.model_gateway import ModelConfig, OpenCodeGoClient
from app.analytics_agent.observability import (
    LangfuseTracer,
    NoopTracer,
    TraceContext,
    emit_alert,
    is_alert_code,
    redact_text,
)
from app.analytics_agent.repository import (
    append_run_event,
    list_run_events as list_run_event_rows,
    serialize_run_event,
)
from app.analytics_agent.sql_executor import SqlExecutor
from app.analytics_agent.tools import AnalyticsTools
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.models import AnalyticsEvidence, AnalyticsRun, AnalyticsRunEvent, User
from app.db.session import SessionLocal

logger = logging.getLogger("app.analytics")
_VIETNAMESE_RE = re.compile(r"[ăâđêôơưàảãáạằẳẵắặầẩẫấậèẻẽéẹềểễếệìỉĩíịòỏõóọồổỗốộờởỡớợùủũúụừửữứựỳỷỹýỵ]", re.IGNORECASE)
_worker_lock = threading.Lock()
_worker_semaphore: threading.BoundedSemaphore | None = None
_active_jobs: set[str] = set()
_METRIC_FILTER_RE = re.compile(r"^\s*(>=|<=|=|>|<)\s*(\d+(?:\.\d+)?)\s*$")


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat().replace("+00:00", "Z")


def _get_semaphore(settings: Settings) -> threading.BoundedSemaphore:
    global _worker_semaphore
    with _worker_lock:
        if _worker_semaphore is None:
            _worker_semaphore = threading.BoundedSemaphore(max(1, settings.agent_max_concurrent_runs))
        return _worker_semaphore


def _require_enabled(settings: Settings) -> None:
    if not settings.agent_enabled:
        raise AppError(status_code=503, code="AGENT_DISABLED", message="The analytics agent is disabled.")


def _ensure_model_and_db(settings: Settings) -> None:
    if not settings.llm_api_key:
        raise AppError(status_code=503, code="MODEL_NOT_CONFIGURED", message="The analytics model API key is not configured.")
    if not settings.agent_database_url:
        raise AppError(status_code=503, code="ANALYTICS_DB_UNAVAILABLE", message="The analytics database connection is not configured.")


def make_executor(settings: Settings) -> SqlExecutor:
    return SqlExecutor(
        settings.agent_database_url,
        statement_timeout_ms=settings.agent_sql_timeout_ms,
        max_rows=settings.agent_sql_max_rows,
        max_result_bytes=settings.agent_max_result_bytes,
    )


def make_model_config(settings: Settings) -> ModelConfig:
    return ModelConfig(
        provider=settings.llm_provider or "opencode-go",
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


def make_limits(settings: Settings) -> HarnessLimits:
    return HarnessLimits(
        max_steps=settings.agent_max_steps,
        max_tool_calls=settings.agent_max_tool_calls,
        max_repairs=settings.agent_max_repairs,
        timeout_seconds=settings.agent_run_timeout_seconds,
        max_input_tokens=settings.agent_max_input_tokens_per_run,
        max_result_bytes=settings.agent_max_result_bytes,
        cost_limit_usd=settings.agent_run_cost_limit_usd,
    )


V2_AGENT_ORDER = ("data_analyst", "insight_generator", "report_generator", "quality_checker")
ACCESSIBLE_STAGE_LABELS: dict[str, str] = {
    "queued": "Queued",
    "running": "Running",
    "input_guard": "Checking request",
    "data_analyst": "Analyzing data",
    "evidence_gate": "Checking evidence",
    "insight_generator": "Generating insights",
    "insight_guard": "Checking insights",
    "report_generator": "Writing report",
    "quality_checker": "Checking quality",
    "deterministic_validator": "Validating report",
    "renderer": "Rendering report",
    "finalize": "Finalizing report",
    "policy_refusal": "Policy refusal",
    "completed": "Completed",
    "failed": "Failed",
    "cancelled": "Cancelled",
}


def _secret_values(settings: Settings) -> tuple[str, ...]:
    values = []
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


def make_gateway(settings: Settings) -> Any:
    return LiteLLMGateway()


def make_tools(settings: Settings, executor: SqlExecutor) -> Any:
    return AnalyticsTools(executor, settings.agent_dataset_version)


def make_tracer(settings: Settings) -> Any:
    if not getattr(settings, "langfuse_enabled", False):
        return NoopTracer()
    host = getattr(settings, "langfuse_host", None) or getattr(settings, "langfuse_base_url", None)
    return LangfuseTracer(
        enabled=True,
        public_key=getattr(settings, "langfuse_public_key", None),
        secret_key=getattr(settings, "langfuse_secret_key", None),
        host=host,
        environment=getattr(settings, "langfuse_environment", None),
        sample_rate=float(getattr(settings, "langfuse_sample_rate", 1.0) or 0.0),
        content_mode=getattr(settings, "agent_trace_content_mode", "redacted"),
        secret_values=_secret_values(settings),
        flush_timeout_seconds=float(getattr(settings, "agent_trace_flush_timeout_seconds", 2.0) or 2.0),
    )


def make_graph_limits(settings: Settings) -> dict[str, Any]:
    return {
        "max_model_turns": int(settings.agent_max_steps),
        "max_tool_calls": int(settings.agent_max_tool_calls),
        "max_repairs": int(settings.agent_max_repairs),
        "max_followups": int(
            getattr(settings, "agent_max_followups", DEFAULT_GRAPH_LIMITS["max_followups"])
        ),
        "timeout_seconds": float(settings.agent_run_timeout_seconds),
        "max_input_tokens": int(settings.agent_max_input_tokens_per_run),
        "cost_limit_usd": float(settings.agent_run_cost_limit_usd),
        "max_policy_violations": int(
            getattr(
                settings,
                "agent_max_policy_violations",
                DEFAULT_GRAPH_LIMITS["max_policy_violations"],
            )
        ),
        "max_graph_steps": int(getattr(settings, "agent_max_graph_steps", 60) or 60),
    }


def make_agent_model_configs(settings: Settings, run_id: str) -> dict[str, AgentModelConfig]:
    max_outputs = {
        "data_analyst": int(
            getattr(
                settings,
                "agent_max_output_tokens_data_analyst",
                settings.agent_max_output_tokens_per_call,
            )
        ),
        "insight_generator": int(
            getattr(
                settings,
                "agent_max_output_tokens_insight",
                settings.agent_max_output_tokens_per_call,
            )
        ),
        "report_generator": int(
            getattr(
                settings,
                "agent_max_output_tokens_report",
                settings.agent_max_output_tokens_per_call,
            )
        ),
        "quality_checker": int(
            getattr(
                settings,
                "agent_max_output_tokens_quality",
                settings.agent_max_output_tokens_per_call,
            )
        ),
    }
    configs: dict[str, AgentModelConfig] = {}
    for agent in V2_AGENT_ORDER:
        configs[agent] = AgentModelConfig(
            agent=agent,
            provider=settings.llm_provider or "opencode-go",
            model_id=settings.llm_model,
            variant=settings.agent_model_variant,
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key or "",
            max_output_tokens=max_outputs[agent],
            timeout_seconds=settings.agent_model_timeout_seconds,
            max_retries=settings.agent_model_max_retries,
            session_id=run_id,
            input_price_per_m=settings.agent_pricing_input_per_m,
            cache_read_price_per_m=settings.agent_pricing_cache_read_per_m,
            output_price_per_m=settings.agent_pricing_output_per_m,
        )
    return configs


def _trace_metadata(
    settings: Settings,
    *,
    mode: str,
    language: str,
    dataset_version: str,
) -> dict[str, Any]:
    return {
        "mode": mode,
        "language": language,
        "dataset_version": dataset_version,
        "graph_version": getattr(settings, "agent_graph_version", "graph-v2"),
        "agents_version": getattr(settings, "agent_agents_version", "agents-v2"),
        "guardrails_version": getattr(settings, "agent_guardrails_version", "guardrails-v2"),
        "prompt_version": settings.agent_prompt_version,
        "tools_version": settings.agent_tools_version,
        "report_schema_version": "1.0",
        "primary_model": settings.llm_model,
        "primary_variant": settings.agent_model_variant,
    }


def check_dataset_ready(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    _require_enabled(settings)
    _ensure_model_and_db(settings)
    executor = make_executor(settings)
    try:
        rows = executor.query(
            """
            SELECT dataset_version, source_sha256, schema_version, clean_sales_rows,
                   clean_invoice_count, clean_revenue_vnd
            FROM retail_vn.dataset_metadata
            WHERE dataset_version = %(version)s
            """,
            {"version": settings.agent_dataset_version},
            internal=True,
        ).rows
    except ToolError as exc:
        raise AppError(
            status_code=503,
            code="DATASET_VERSION_MISMATCH" if exc.code != "ANALYTICS_DB_UNAVAILABLE" else exc.code,
            message="The analytics dataset is not ready or does not match the configured version.",
        ) from exc
    if not rows:
        raise AppError(
            status_code=503,
            code="DATASET_VERSION_MISMATCH",
            message="The analytics dataset version does not match configuration.",
        )
    return rows[0]


def resolve_language(requested: str, question: str) -> str:
    if requested in ("en", "vi"):
        return requested
    return "vi" if _VIETNAMESE_RE.search(question) else "en"


def dataset_payload(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    _require_enabled(settings)
    _ensure_model_and_db(settings)
    meta = check_dataset_ready(settings)
    return {
        "dataset_version": meta["dataset_version"],
        "schema_version": meta["schema_version"],
        "date_from": "2020-12-01",
        "date_to": "2022-12-09",
        "clean_sales_rows": int(meta["clean_sales_rows"]),
        "clean_invoice_count": int(meta["clean_invoice_count"]),
        "clean_revenue_vnd": int(meta["clean_revenue_vnd"]),
        "model": {
            "provider": settings.llm_provider or "opencode-go",
            "id": settings.llm_model,
            "display_name": "DeepSeek V4.1 Flash 1214",
            "variant": settings.agent_model_variant,
        },
        "architecture": {
            "orchestrator": resolve_orchestrator(settings),
            "graph_version": getattr(settings, "agent_graph_version", "graph-v2"),
            "agents": list(V2_AGENT_ORDER),
            "guardrails_version": getattr(settings, "agent_guardrails_version", "guardrails-v2"),
            "agents_version": getattr(settings, "agent_agents_version", "agents-v2"),
        },
        "six_goals": list(GOAL_KEYS),
    }


def create_run(db: Session, user: User, *, mode: str, question: str | None, language: str) -> AnalyticsRun:
    settings = get_settings()
    check_dataset_ready(settings)
    now = _now()
    active = db.scalar(
        select(func.count())
        .select_from(AnalyticsRun)
        .where(
            AnalyticsRun.created_by == user.id,
            AnalyticsRun.status.in_(("queued", "running")),
        )
    )
    if int(active or 0) >= settings.agent_max_active_runs_per_user:
        raise AppError(
            status_code=409,
            code="ACTIVE_RUN_LIMIT",
            message="You already have an active analytics run.",
        )
    recent = db.scalar(
        select(func.count())
        .select_from(AnalyticsRun)
        .where(
            AnalyticsRun.created_by == user.id,
            AnalyticsRun.created_at >= now - timedelta(hours=1),
        )
    )
    if int(recent or 0) >= settings.agent_max_runs_per_hour_per_user:
        raise AppError(
            status_code=429,
            code="RUN_RATE_LIMIT",
            message="Hourly analytics run limit reached. Try again later.",
        )
    queue_size = db.scalar(
        select(func.count())
        .select_from(AnalyticsRun)
        .where(AnalyticsRun.status == "queued")
    )
    if int(queue_size or 0) >= 20:
        raise AppError(status_code=429, code="RUN_QUEUE_FULL", message="The analytics queue is full. Try again later.")

    effective_question = (question or "").strip()
    if mode == "full":
        effective_question = effective_question or DEFAULT_FULL_QUESTION
    resolved_language = resolve_language(language, effective_question)
    orchestrator = getattr(settings, "agent_orchestrator", "langgraph_multi_agent")
    is_v2 = orchestrator != "legacy_loop"
    prompt_version = settings.agent_prompt_version if is_v2 else "prompt-v1"
    run = AnalyticsRun(
        id=uuid.uuid4(),
        created_by=user.id,
        mode=mode,
        question=effective_question,
        language=resolved_language,
        status="queued",
        dataset_version=settings.agent_dataset_version,
        model_provider=settings.llm_provider or "opencode-go",
        model_id=settings.llm_model,
        model_variant=settings.agent_model_variant,
        prompt_version=prompt_version,
        tools_version=settings.agent_tools_version,
        report_schema_version="1.0",
        step_count=0,
        tool_call_count=0,
        input_tokens=0,
        cached_input_tokens=0,
        output_tokens=0,
        cost_usd=0,
        graph_version=getattr(settings, "agent_graph_version", "graph-v2") if is_v2 else None,
        agents_version=getattr(settings, "agent_agents_version", "agents-v2") if is_v2 else None,
        guardrails_version=getattr(settings, "agent_guardrails_version", "guardrails-v2") if is_v2 else None,
        current_agent=None,
        model_call_count=0,
        repair_count=0,
        followup_count=0,
        quality_verdict=None,
        langfuse_trace_id=None,
        created_at=now,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def spawn_worker(run_id: uuid.UUID) -> None:
    thread = threading.Thread(target=run_job, args=(str(run_id),), daemon=True, name=f"analytics-{run_id}")
    thread.start()


def recover_stale_runs() -> int:
    """Mark runs left queued/running by a previous process as failed."""
    with SessionLocal() as db:
        result = db.execute(
            update(AnalyticsRun)
            .where(AnalyticsRun.status.in_(("queued", "running")))
            .values(
                status="failed",
                error_code="WORKER_RESTARTED",
                error_message="The backend restarted before this run finished.",
                finished_at=_now(),
            )
        )
        db.commit()
        recovered = int(result.rowcount or 0)
    if recovered:
        emit_alert(
            logger,
            "WORKER_RESTARTED",
            fields={"recovered_runs": recovered},
        )
    return recovered


def _run_still_running(run_id: str) -> bool:
    with SessionLocal() as db:
        run = db.get(AnalyticsRun, uuid.UUID(run_id))
        return bool(run and run.status == "running")


def _is_cancelled(run_id: str) -> bool:
    with SessionLocal() as db:
        run = db.get(AnalyticsRun, uuid.UUID(run_id))
        return not run or run.status != "running"


def _persist_evidence(run_id: str, record: dict[str, Any]) -> None:
    with SessionLocal() as db:
        run = db.get(AnalyticsRun, uuid.UUID(run_id))
        if not run or run.status != "running":
            return
        run_uuid = uuid.UUID(run_id)
        evidence_uuid = metadata_uuid(run_uuid, str(record["id"]))
        evidence = AnalyticsEvidence(
            id=evidence_uuid,
            run_id=uuid.UUID(run_id),
            seq=int(record["seq"]),
            tool_name=record["tool_name"],
            arguments=record.get("arguments") or {},
            status=record.get("status", "ok"),
            error_code=record.get("error_code"),
            sql_hash=record.get("sql_hash"),
            payload=record.get("payload") or {},
            row_count=int(record.get("row_count") or 0),
            truncated=bool(record.get("truncated")),
            elapsed_ms=int(record.get("elapsed_ms") or 0),
            agent_name=record.get("agent_name"),
            node_name=record.get("node_name"),
            created_at=_now(),
        )
        db.add(evidence)
        db.commit()


def metadata_uuid(run_id: uuid.UUID | str, evidence_id: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"retail-vn-evidence:{run_id}:{evidence_id}")


def _update_progress(run_id: str, progress: dict[str, Any]) -> None:
    with SessionLocal() as db:
        run = db.get(AnalyticsRun, uuid.UUID(run_id))
        if not run or run.status != "running":
            return
        run.step_count = int(progress["step_count"])
        run.tool_call_count = int(progress["tool_call_count"])
        run.input_tokens = int(progress["input_tokens"])
        run.cached_input_tokens = int(progress["cached_input_tokens"])
        run.output_tokens = int(progress["output_tokens"])
        run.cost_usd = float(progress["cost_usd"])
        db.commit()


def _persist_event(run_id: str, event: dict[str, Any], settings: Settings) -> None:
    try:
        with SessionLocal() as db:
            run = db.get(AnalyticsRun, uuid.UUID(run_id))
            if run is None or run.status != "running":
                return
            append_run_event(db, run.id, event, secret_values=_secret_values(settings))
            node_name = event.get("node_name")
            if event.get("event_type") == "node_started" and node_name:
                run.current_agent = str(node_name)[:48]
            db.commit()
    except Exception:
        logger.warning("analytics_event_persist_failed", extra={"run_id": run_id})


def _update_trace_id(run_id: str, trace_id: Any) -> None:
    if not trace_id:
        return
    try:
        with SessionLocal() as db:
            run = db.get(AnalyticsRun, uuid.UUID(run_id))
            if run is None or run.status != "running":
                return
            run.langfuse_trace_id = str(trace_id)[:128]
            db.commit()
    except Exception:
        logger.warning("analytics_trace_id_persist_failed", extra={"run_id": run_id})


def _mark_run_failure(run_id: str, code: str, message: str) -> None:
    try:
        settings = get_settings()
        secret_values = _secret_values(settings)
    except Exception:
        secret_values = ()
    safe_message = redact_text(message, secret_values, max_length=1000) or "The analytics run failed."
    with SessionLocal() as db:
        run = db.get(AnalyticsRun, uuid.UUID(run_id))
        if run is None:
            return
        if run.status == "cancelled" or code == "CANCELLED":
            run.status = "cancelled"
        else:
            run.status = "failed"
            run.error_code = code
            run.error_message = safe_message[:1000]
        run.finished_at = _now()
        db.commit()
        duration = _duration_seconds(run.started_at, run.finished_at)
        cost_usd = float(run.cost_usd or 0.0)
    if code not in ("CANCELLED",):
        emit_alert(
            logger,
            code,
            run_id=run_id,
            fields={
                "cost_usd": cost_usd,
                "duration_seconds": duration if duration is not None else 0,
            },
        )


def _persist_v2_success(run_id: str, result: Mapping[str, Any], *, trace_id: Any = None) -> None:
    budget = result.get("budget") if isinstance(result.get("budget"), Mapping) else {}
    per_agent = budget.get("per_agent_usage") if isinstance(budget.get("per_agent_usage"), Mapping) else {}
    quality_review = result.get("quality_review") if isinstance(result.get("quality_review"), Mapping) else {}
    verdict = quality_review.get("verdict")
    quality_verdict = str(verdict) if verdict in ("pass", "revise", "block") else None
    with SessionLocal() as db:
        run = db.get(AnalyticsRun, uuid.UUID(run_id))
        if run is None or run.status != "running":
            return
        run.status = "completed"
        run.report_json = result.get("draft_report")
        run.rendered_json = result.get("rendered")
        run.report_markdown = result.get("report_markdown")
        run.step_count = int(result.get("graph_steps") or budget.get("model_turns") or 0)
        run.model_call_count = int(budget.get("model_turns") or 0)
        run.tool_call_count = int(budget.get("tool_calls") or 0)
        run.repair_count = int(budget.get("repair_count") or 0)
        run.followup_count = int(budget.get("followup_count") or 0)
        run.input_tokens = int(budget.get("input_tokens") or 0)
        run.cached_input_tokens = int(budget.get("cached_input_tokens") or 0)
        run.output_tokens = int(budget.get("output_tokens") or 0)
        run.cost_usd = float(budget.get("cost_usd") or 0.0)
        run.current_agent = run.current_agent or "finalize"
        run.quality_verdict = quality_verdict
        if trace_id:
            run.langfuse_trace_id = str(trace_id)[:128]
        run.error_code = None
        run.error_message = None
        run.finished_at = _now()
        if per_agent:
            append_run_event(
                db,
                run.id,
                {
                    "event_type": "usage_summary",
                    "node_name": "finalize",
                    "agent_name": "system",
                    "payload": {
                        "per_agent": dict(per_agent),
                        "cost_usd": float(budget.get("cost_usd") or 0.0),
                        "model_turns": int(budget.get("model_turns") or 0),
                    },
                },
            )
        db.commit()


def _record_run_trace_scores(
    tracer: Any,
    trace_context: TraceContext,
    *,
    result: Mapping[str, Any] | None,
    status: str,
    usage: Mapping[str, Any] | None,
) -> None:
    record_score = getattr(tracer, "record_score", None)
    if not callable(record_score) or not getattr(trace_context, "enabled", False):
        return
    metrics: list[tuple[str, Any, str | None]] = []
    quality: Mapping[str, Any] = {}
    if isinstance(result, Mapping) and isinstance(result.get("quality_review"), Mapping):
        quality = result["quality_review"]  # type: ignore[assignment]
    verdict = quality.get("verdict")
    verdict_value = {"pass": 1.0, "revise": 0.5, "block": 0.0}.get(str(verdict))
    if verdict_value is not None:
        metrics.append(("quality_checker.verdict", verdict_value, f"quality verdict={verdict}"))
    if quality.get("score") is not None:
        metrics.append(("quality_checker.score", quality.get("score"), None))
    violations = []
    if isinstance(result, Mapping):
        violations = list(result.get("validation_violations") or [])
        guardrail_events = list(result.get("guardrail_events") or [])
    else:
        guardrail_events = []
    metrics.append(
        (
            "validator.pass",
            1 if isinstance(result, Mapping) and result.get("validator_approved") else 0,
            None,
        )
    )
    metrics.append(("validator.grounding_violations", len(violations), None))
    flagged = 0
    for event in guardrail_events:
        if isinstance(event, Mapping) and event.get("decision") not in (None, "allow"):
            flagged += 1
    metrics.append(("guardrail.violations", flagged, None))
    metrics.append(("run.completed", 1 if status == "completed" else 0, None))
    metrics.append(
        (
            "run.cost_usd",
            float((usage or {}).get("cost_usd", 0.0) or 0.0),
            None,
        )
    )
    for name, value, comment in metrics:
        try:
            record_score(trace_context, name, value=value, comment=comment)
        except Exception:
            pass


def _run_v2_job(
    run_id: str,
    *,
    user_id: str,
    mode: str,
    question: str,
    language: str,
    dataset_version: str,
    settings: Settings,
) -> None:
    tracer = make_tracer(settings)
    trace_context = TraceContext(run_id=run_id, enabled=False)
    trace_status = "failed"
    trace_error: str | None = None
    trace_result: Mapping[str, Any] | None = None
    trace_usage: dict[str, Any] = {}
    saver = None
    try:
        try:
            started = tracer.start_run(
                run_id=run_id,
                user_id=user_id,
                metadata=_trace_metadata(
                    settings,
                    mode=mode,
                    language=language,
                    dataset_version=dataset_version,
                ),
                tags=["agent-v2", mode, language, settings.app_env],
            )
            if started is not None:
                trace_context = started
        except Exception:
            logger.warning("analytics_trace_start_failed", extra={"run_id": run_id})
            emit_alert(logger, "TRACE_START_FAILED", run_id=run_id)
        if getattr(trace_context, "trace_id", None):
            _update_trace_id(run_id, trace_context.trace_id)

        saver = build_checkpointer(
            settings,
            schema=getattr(settings, "agent_checkpointer_schema", "agent_runtime") or "agent_runtime",
        )
        executor = make_executor(settings)
        graph_limits = make_graph_limits(settings)
        runtime = NodeRuntime(
            RuntimeHooks(
                is_cancelled=lambda: _is_cancelled(run_id),
                record_event=lambda event: _persist_event(run_id, event, settings),
                tracer=tracer,
                trace_context=trace_context,
                guardrail_engine=build_default_engine(),
                limits=graph_limits,
            )
        )
        def _evidence_sink(record: dict[str, Any]) -> None:
            _persist_evidence(run_id, record)
            record_tool = getattr(tracer, "record_tool", None)
            if callable(record_tool) and getattr(trace_context, "enabled", False):
                try:
                    tool_name = str(record.get("tool_name") or "unknown")
                    record_tool(
                        trace_context,
                        f"tool.{tool_name}",
                        tool=tool_name,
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

        deps = NodeDeps(
            gateway=make_gateway(settings),
            runtime=runtime,
            tools=make_tools(settings, executor),
            sql_executor=executor,
            dataset_version=dataset_version,
            as_of_date="2022-12-10",
            model_configs=make_agent_model_configs(settings, run_id),
            secret_values=_secret_values(settings),
            evidence_sink=_evidence_sink,
            max_run_sql_calls=int(getattr(settings, "agent_max_run_sql_calls", 4)),
        )
        versions = {
            "graph_version": getattr(settings, "agent_graph_version", "graph-v2"),
            "agents_version": getattr(settings, "agent_agents_version", "agents-v2"),
            "guardrails_version": getattr(settings, "agent_guardrails_version", "guardrails-v2"),
            "prompt_version": settings.agent_prompt_version,
            "tools_version": settings.agent_tools_version,
            "report_schema_version": "1.0",
            "agent_models": {
                agent: f"{settings.llm_model}:{settings.agent_model_variant}"
                for agent in V2_AGENT_ORDER
            },
        }
        initial = initial_state(
            run_id=run_id,
            user_id=user_id,
            mode=mode,
            question=question,
            language=language,
            dataset_version=dataset_version,
            as_of_date="2022-12-10",
            versions=versions,
            budget={"started_at": time.monotonic()},
        )
        graph = build_graph(
            deps,
            checkpointer=saver,
            recursion_limit=int(graph_limits["max_graph_steps"]),
        )
        result = graph.invoke(initial, {"configurable": {"thread_id": run_id}})
        final_status = result.get("final_status") if isinstance(result, Mapping) else None
        if final_status == "completed":
            if not result.get("draft_report") or not result.get("rendered") or not result.get("report_markdown"):
                raise RunFailure("RUN_FAILED", "Graph completed without a validated report.")
            trace_result = result
            result_budget = result.get("budget") if isinstance(result.get("budget"), Mapping) else {}
            trace_usage = {
                "model_calls": int(result_budget.get("model_turns") or 0),
                "tool_calls": int(result_budget.get("tool_calls") or 0),
                "input_tokens": int(result_budget.get("input_tokens") or 0),
                "cached_input_tokens": int(result_budget.get("cached_input_tokens") or 0),
                "output_tokens": int(result_budget.get("output_tokens") or 0),
                "cost_usd": float(result_budget.get("cost_usd") or 0.0),
            }
            _persist_v2_success(run_id, result, trace_id=getattr(trace_context, "trace_id", None))
            trace_status = "completed"
            trace_error = None
        elif final_status == "cancelled":
            raise RunFailure("CANCELLED", "Run was cancelled.")
        else:
            code = str(result.get("error_code") or "RUN_FAILED")
            message = str(result.get("error_message") or "Run terminated by deterministic graph policy.")
            raise RunFailure(code, message)
    except GraphRecursionError as exc:
        trace_status = "failed"
        trace_error = "GRAPH_STEP_LIMIT"
        raise RunFailure("GRAPH_STEP_LIMIT", "Graph step limit reached.") from exc
    except CheckpointerError as exc:
        trace_status = "failed"
        trace_error = exc.code
        raise RunFailure(exc.code, exc.message) from exc
    except RunFailure as exc:
        trace_status = "cancelled" if exc.code == "CANCELLED" else "failed"
        trace_error = exc.code
        raise
    except Exception:
        trace_status = "failed"
        trace_error = "INTERNAL_ERROR"
        raise
    finally:
        try:
            _record_run_trace_scores(
                tracer,
                trace_context,
                result=trace_result,
                status=trace_status,
                usage=trace_usage,
            )
        except Exception:
            pass
        try:
            tracer.finish_run(trace_context, status=trace_status, error_code=trace_error)
        except Exception:
            logger.warning("analytics_trace_finish_failed", extra={"run_id": run_id})
            emit_alert(logger, "TRACE_FINISH_FAILED", run_id=run_id)
        try:
            tracer.flush()
        except Exception:
            logger.warning("analytics_trace_flush_failed", extra={"run_id": run_id})
            emit_alert(logger, "TRACE_FLUSH_FAILED", run_id=run_id)
        if saver is not None:
            connection = getattr(saver, "conn", None)
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass


def run_job(run_id: str) -> None:
    settings = get_settings()
    semaphore = _get_semaphore(settings)
    with _worker_lock:
        if run_id in _active_jobs:
            return
        _active_jobs.add(run_id)
    try:
        with semaphore:
            with SessionLocal() as db:
                run = db.get(AnalyticsRun, uuid.UUID(run_id))
                if run is None or run.status != "queued":
                    return
                run.status = "running"
                run.started_at = _now()
                db.commit()
                mode = run.mode
                question = run.question
                language = run.language
                created_by = str(run.created_by)
                dataset_version = run.dataset_version
            if resolve_orchestrator(settings) == ORCHESTRATOR_V2:
                try:
                    _run_v2_job(
                        run_id,
                        user_id=created_by,
                        mode=mode,
                        question=question,
                        language=language,
                        dataset_version=dataset_version,
                        settings=settings,
                    )
                except RunFailure as failure:
                    _mark_run_failure(run_id, failure.code, failure.message)
                except Exception as exc:
                    logger.error(
                        "analytics_run_failed",
                        extra={"run_id": run_id, "error_type": type(exc).__name__},
                    )
                    _mark_run_failure(
                        run_id,
                        "INTERNAL_ERROR",
                        "An unexpected error occurred while running the analysis.",
                    )
                return
            executor = make_executor(settings)
            model_config = make_model_config(settings)
            harness = AnalyticsHarness(
                model_client=OpenCodeGoClient(),
                model_config=model_config,
                sql_executor=executor,
                dataset_version=settings.agent_dataset_version,
                limits=make_limits(settings),
            )
            hooks = HarnessHooks(
                persist_evidence=lambda record: _persist_evidence(run_id, record),
                update_progress=lambda progress: _update_progress(run_id, progress),
                is_cancelled=lambda: _is_cancelled(run_id),
            )
            try:
                result = harness.run(
                    run_id=run_id,
                    mode=mode,
                    question=question,
                    language=language,
                    hooks=hooks,
                )
                with SessionLocal() as db:
                    run = db.get(AnalyticsRun, uuid.UUID(run_id))
                    if run is None or run.status != "running":
                        return
                    run.status = "completed"
                    run.report_json = result.report_json
                    run.rendered_json = result.rendered
                    run.report_markdown = result.markdown
                    run.step_count = result.step_count
                    run.tool_call_count = result.tool_call_count
                    run.input_tokens = result.input_tokens
                    run.cached_input_tokens = result.cached_input_tokens
                    run.output_tokens = result.output_tokens
                    run.cost_usd = result.cost_usd
                    run.finished_at = _now()
                    run.error_code = None
                    run.error_message = None
                    db.commit()
            except RunFailure as failure:
                _mark_run_failure(run_id, failure.code, failure.message)
            except Exception as exc:
                logger.error(
                    "analytics_run_failed",
                    extra={"run_id": run_id, "error_type": type(exc).__name__},
                )
                _mark_run_failure(
                    run_id,
                    "INTERNAL_ERROR",
                    "An unexpected error occurred while running the analysis.",
                )
    finally:
        with _worker_lock:
            _active_jobs.discard(run_id)


def _duration_seconds(started_at: datetime | None, finished_at: datetime | None) -> int | None:
    if started_at is None or finished_at is None:
        return None
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=UTC)
    if finished_at.tzinfo is None:
        finished_at = finished_at.replace(tzinfo=UTC)
    return max(0, int(round((finished_at - started_at).total_seconds())))


def _total_tokens(run: AnalyticsRun) -> int | None:
    if run.input_tokens is None and run.output_tokens is None:
        return None
    return int(run.input_tokens or 0) + int(run.output_tokens or 0)


def _stage_label(run: AnalyticsRun) -> str:
    current_agent = getattr(run, "current_agent", None)
    if run.status == "running" and current_agent:
        return ACCESSIBLE_STAGE_LABELS.get(str(current_agent), "Running")
    return ACCESSIBLE_STAGE_LABELS.get(str(run.status), str(run.status).title())


def serialize_run_summary(run: AnalyticsRun) -> dict[str, Any]:
    current_agent = getattr(run, "current_agent", None)
    return {
        "run_id": str(run.id),
        "mode": run.mode,
        "question": run.question,
        "language": run.language,
        "status": run.status,
        "stage": run.status,
        "current_agent": current_agent,
        "stage_label": _stage_label(run),
        "created_by": str(run.created_by),
        "created_at": _iso(run.created_at),
        "started_at": _iso(run.started_at),
        "finished_at": _iso(run.finished_at),
        "error_code": run.error_code,
        "duration_seconds": _duration_seconds(run.started_at, run.finished_at),
        "total_tokens": _total_tokens(run),
        "cost_usd": float(run.cost_usd) if run.cost_usd is not None else None,
    }


def serialize_run_detail(
    run: AnalyticsRun,
    evidence_count: int,
    *,
    quality: dict[str, Any] | None = None,
    per_agent: dict[str, Any] | None = None,
    include_trace_id: bool = False,
) -> dict[str, Any]:
    error = None
    if run.status == "failed":
        error = {
            "code": run.error_code or "INTERNAL_ERROR",
            "message": run.error_message or "The analytics run failed.",
        }
    versions = {
        "graph": getattr(run, "graph_version", None),
        "agents": getattr(run, "agents_version", None),
        "guardrails": getattr(run, "guardrails_version", None),
        "prompt": run.prompt_version,
        "tools": run.tools_version,
    }
    if quality is None and getattr(run, "quality_verdict", None):
        quality = {
            "verdict": run.quality_verdict,
            "score": None,
            "issue_count": None,
        }
    payload = {
        **serialize_run_summary(run),
        "dataset_version": run.dataset_version,
        "model": {"provider": run.model_provider, "id": run.model_id, "variant": run.model_variant},
        "prompt_version": run.prompt_version,
        "tools_version": run.tools_version,
        "report_schema_version": run.report_schema_version,
        "versions": versions,
        "quality": quality,
        "usage": {
            "steps": run.step_count,
            "model_calls": int(getattr(run, "model_call_count", 0) or 0),
            "tool_calls": run.tool_call_count,
            "repairs": int(getattr(run, "repair_count", 0) or 0),
            "followups": int(getattr(run, "followup_count", 0) or 0),
            "input_tokens": run.input_tokens,
            "cached_input_tokens": run.cached_input_tokens,
            "output_tokens": run.output_tokens,
            "cost_usd": float(run.cost_usd or 0),
            "per_agent": dict(per_agent or {}),
        },
        "report": run.report_json if run.status == "completed" else None,
        "rendered": run.rendered_json if run.status == "completed" else None,
        "evidence_count": evidence_count,
        "error": error,
    }
    if include_trace_id:
        payload["trace_id"] = getattr(run, "langfuse_trace_id", None)
    return payload


def _parse_metric_filter(raw: str | None, field: str) -> tuple[str, float] | None:
    if raw is None or not raw.strip():
        return None
    match = _METRIC_FILTER_RE.match(raw)
    if not match:
        raise AppError(
            status_code=422,
            code="INVALID_FILTER",
            message=f"Invalid {field} filter. Use >, >=, <, <=, or = with a non-negative number.",
        )
    return match.group(1), float(match.group(2))


def _matches_metric_filter(value: float | None, metric_filter: tuple[str, float] | None) -> bool:
    if metric_filter is None:
        return True
    if value is None:
        return False
    operator, target = metric_filter
    if operator == ">":
        return value > target
    if operator == ">=":
        return value >= target
    if operator == "<":
        return value < target
    if operator == "<=":
        return value <= target
    return abs(value - target) < 1e-9


def list_runs(
    db: Session,
    *,
    limit: int,
    offset: int,
    status: str | None = None,
    created_date: date | None = None,
    duration: str | None = None,
    tokens: str | None = None,
    cost: str | None = None,
) -> tuple[list[AnalyticsRun], int]:
    duration_filter = _parse_metric_filter(duration, "run time")
    tokens_filter = _parse_metric_filter(tokens, "tokens")
    cost_filter = _parse_metric_filter(cost, "cost")

    conditions = []
    if status:
        conditions.append(AnalyticsRun.status == status)
    if created_date is not None:
        start = datetime.combine(created_date, datetime_time.min, tzinfo=UTC)
        conditions.append(AnalyticsRun.created_at >= start)
        conditions.append(AnalyticsRun.created_at < start + timedelta(days=1))

    base = select(AnalyticsRun)
    count_base = select(func.count()).select_from(AnalyticsRun)
    for condition in conditions:
        base = base.where(condition)
        count_base = count_base.where(condition)

    if duration_filter is None and tokens_filter is None and cost_filter is None:
        total = int(db.scalar(count_base) or 0)
        rows = db.scalars(
            base.order_by(AnalyticsRun.created_at.desc()).limit(limit).offset(offset)
        ).all()
        return list(rows), total

    rows = list(db.scalars(base.order_by(AnalyticsRun.created_at.desc())).all())
    filtered = [
        run
        for run in rows
        if _matches_metric_filter(_duration_seconds(run.started_at, run.finished_at), duration_filter)
        and _matches_metric_filter(_total_tokens(run), tokens_filter)
        and _matches_metric_filter(
            float(run.cost_usd) if run.cost_usd is not None else None,
            cost_filter,
        )
    ]
    total = len(filtered)
    return filtered[offset : offset + limit], total


def get_run(db: Session, run_id: uuid.UUID) -> AnalyticsRun | None:
    return db.get(AnalyticsRun, run_id)


def get_evidence_count(db: Session, run_id: uuid.UUID) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(AnalyticsEvidence).where(AnalyticsEvidence.run_id == run_id)
        )
        or 0
    )


def list_run_events(
    db: Session,
    run_id: uuid.UUID,
    *,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[AnalyticsRunEvent], int]:
    return list_run_event_rows(db, run_id, limit=limit, offset=offset)


def get_run_quality(db: Session, run: AnalyticsRun) -> dict[str, Any] | None:
    verdict = getattr(run, "quality_verdict", None)
    if not verdict:
        return None
    event = db.scalar(
        select(AnalyticsRunEvent)
        .where(
            AnalyticsRunEvent.run_id == run.id,
            AnalyticsRunEvent.event_type == "quality_review",
        )
        .order_by(AnalyticsRunEvent.seq.desc())
        .limit(1)
    )
    payload = event.payload if event is not None and isinstance(event.payload, dict) else {}
    score = payload.get("score")
    issue_count = payload.get("issue_count")
    return {
        "verdict": verdict,
        "score": score if isinstance(score, int) else None,
        "issue_count": issue_count if isinstance(issue_count, int) else 0,
    }


def get_run_usage_per_agent(db: Session, run: AnalyticsRun) -> dict[str, Any]:
    event = db.scalar(
        select(AnalyticsRunEvent)
        .where(
            AnalyticsRunEvent.run_id == run.id,
            AnalyticsRunEvent.event_type == "usage_summary",
        )
        .order_by(AnalyticsRunEvent.seq.desc())
        .limit(1)
    )
    if event is None or not isinstance(event.payload, dict):
        return {}
    per_agent = event.payload.get("per_agent")
    if not isinstance(per_agent, dict):
        return {}
    return {
        str(agent): dict(values)
        for agent, values in per_agent.items()
        if isinstance(values, dict)
    }


def list_evidence(db: Session, run_id: uuid.UUID) -> list[AnalyticsEvidence]:
    return list(
        db.scalars(
            select(AnalyticsEvidence)
            .where(AnalyticsEvidence.run_id == run_id)
            .order_by(AnalyticsEvidence.seq)
        ).all()
    )


def get_evidence(db: Session, run_id: uuid.UUID, evidence_id: str) -> AnalyticsEvidence | None:
    run_uuid = uuid.UUID(str(run_id))
    row = db.get(AnalyticsEvidence, metadata_uuid(run_uuid, evidence_id))
    if row is None or row.run_id != run_uuid:
        legacy_uuid = uuid.uuid5(uuid.NAMESPACE_URL, f"retail-vn-evidence:{evidence_id}")
        legacy = db.get(AnalyticsEvidence, legacy_uuid)
        if legacy is None or legacy.run_id != run_uuid:
            return None
        row = legacy
    return row


def cancel_run(db: Session, run: AnalyticsRun, user: User) -> AnalyticsRun:
    if run.status not in ("queued", "running"):
        raise AppError(status_code=409, code="RUN_ALREADY_FINISHED", message="This run has already finished.")
    if run.created_by != user.id and user.role != "admin":
        raise AppError(status_code=403, code="FORBIDDEN", message="You do not have permission to perform this action.")
    run.status = "cancelled"
    run.finished_at = _now()
    db.commit()
    db.refresh(run)
    return run


def serialize_evidence_meta(evidence: AnalyticsEvidence) -> dict[str, Any]:
    return {
        "evidence_id": evidence.payload.get("evidence_id") if isinstance(evidence.payload, dict) else None,
        "seq": evidence.seq,
        "tool_name": evidence.tool_name,
        "arguments": evidence.arguments,
        "status": evidence.status,
        "error_code": evidence.error_code,
        "elapsed_ms": evidence.elapsed_ms,
        "row_count": evidence.row_count,
        "truncated": evidence.truncated,
        "agent_name": evidence.agent_name,
        "node_name": evidence.node_name,
        "created_at": _iso(evidence.created_at),
    }


def serialize_evidence_detail(evidence: AnalyticsEvidence) -> dict[str, Any]:
    return {
        **serialize_evidence_meta(evidence),
        "sql_hash": evidence.sql_hash,
        "payload": evidence.payload,
    }


def evidence_public_id(evidence: AnalyticsEvidence) -> str:
    if isinstance(evidence.payload, dict) and evidence.payload.get("evidence_id"):
        return str(evidence.payload["evidence_id"])
    return str(evidence.id)
