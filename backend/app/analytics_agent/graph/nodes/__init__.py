"""Node dependency container and shared helpers for the v2 graph agents."""

from __future__ import annotations

from collections.abc import Callable, Mapping

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from ...contracts import AnalysisComplete, GOAL_KEYS
from ...errors import RunFailure
from ...gateway import AgentModelConfig, GatewayError, ModelRequest, ModelResponse
from ...guardrails import GuardrailContext, GuardrailViolation
from ..wrapper import NodeRuntime

DEFAULT_DATASET_VERSION = "retail_vn_online_retail_ii@1.0.0"
DEFAULT_AS_OF_DATE = "2022-12-10"
DEFAULT_BUDGET: dict[str, Any] = {
    "model_turns": 0,
    "tool_calls": 0,
    "input_tokens": 0,
    "cached_input_tokens": 0,
    "output_tokens": 0,
    "cost_usd": 0.0,
    "started_at": None,
    "agent_turn_counts": {},
    "per_agent_usage": {},
    "repair_count": 0,
    "schema_retry_count": 0,
    "followup_count": 0,
    "policy_violations": 0,
}


@dataclass
class NodeDeps:
    gateway: Any
    runtime: NodeRuntime = field(default_factory=NodeRuntime)
    tools: Any = None
    sql_executor: Any = None
    dataset_version: str = DEFAULT_DATASET_VERSION
    as_of_date: str = DEFAULT_AS_OF_DATE
    model_configs: dict[str, AgentModelConfig] = field(default_factory=dict)
    evidence_by_id: dict[str, dict[str, Any]] = field(default_factory=dict)
    secret_values: tuple[str, ...] = ()
    evidence_sink: Callable[[dict[str, Any]], None] | None = None
    max_run_sql_calls: int = 4

    def config_for(self, agent: str) -> AgentModelConfig:
        configured = self.model_configs.get(agent)
        if configured is not None:
            return configured
        return AgentModelConfig(agent=agent, api_key="")

    def scope(self) -> dict[str, Any]:
        if self.tools is not None and hasattr(self.tools, "scope"):
            return self.tools.scope()
        return {
            "dataset_version": self.dataset_version,
            "as_of_date": self.as_of_date,
            "date_from": "2020-12-01",
            "date_to": "2022-12-09",
            "grain": "one row per clean sale line (retail_vn.v_sales_lines)",
            "currency": "VND",
        }


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def copy_budget(state: Any) -> dict[str, Any]:
    raw = _get(state, "budget", {}) or {}
    if hasattr(raw, "model_dump"):
        raw = raw.model_dump()
    budget = {**DEFAULT_BUDGET, **dict(raw)}
    budget.setdefault("agent_turn_counts", {})
    return budget


def apply_usage(
    budget: dict[str, Any],
    response: Any,
    agent: str | None = None,
) -> None:
    usage = _get(response, "usage", None)
    if usage is None:
        return
    input_tokens = int(_get(usage, "input_tokens", 0) or 0)
    cached_input_tokens = int(_get(usage, "cached_input_tokens", 0) or 0)
    output_tokens = int(_get(usage, "output_tokens", 0) or 0)
    cost_usd = float(_get(usage, "cost_usd", 0.0) or 0.0)
    budget["input_tokens"] = int(budget.get("input_tokens", 0) or 0) + input_tokens
    budget["cached_input_tokens"] = int(budget.get("cached_input_tokens", 0) or 0) + cached_input_tokens
    budget["output_tokens"] = int(budget.get("output_tokens", 0) or 0) + output_tokens
    budget["cost_usd"] = round(float(budget.get("cost_usd", 0.0) or 0.0) + cost_usd, 8)
    if agent:
        per_agent = budget.setdefault("per_agent_usage", {})
        entry = per_agent.setdefault(
            agent,
            {
                "model_turns": 0,
                "input_tokens": 0,
                "cached_input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
            },
        )
        entry["model_turns"] = int(entry.get("model_turns", 0) or 0) + 1
        entry["input_tokens"] = int(entry.get("input_tokens", 0) or 0) + input_tokens
        entry["cached_input_tokens"] = int(entry.get("cached_input_tokens", 0) or 0) + cached_input_tokens
        entry["output_tokens"] = int(entry.get("output_tokens", 0) or 0) + output_tokens
        entry["cost_usd"] = round(float(entry.get("cost_usd", 0.0) or 0.0) + cost_usd, 8)


def guardrail_context(
    state: Any,
    deps: NodeDeps,
    *,
    node: str | None = None,
    agent: str | None = None,
) -> GuardrailContext:
    request = _get(state, "request", {}) or {}
    plan = _get(state, "plan", {}) or {}
    requested_period = _get(plan, "requested_period", None)
    return GuardrailContext(
        run_id=_get(request, "run_id", None),
        node=node,
        agent=agent,
        mode=_get(request, "mode", None),
        language=_get(request, "language", None),
        dataset_version=_get(request, "dataset_version", None) or deps.dataset_version,
        as_of_date=_get(request, "as_of_date", None) or deps.as_of_date,
        evidence_by_id=dict(deps.evidence_by_id),
        secret_values=deps.secret_values,
        requested_period=requested_period if isinstance(requested_period, Mapping) else None,
    )


def invoke_gateway(
    deps: NodeDeps,
    state: Any,
    budget: dict[str, Any],
    *,
    agent: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    response_schema: Any = None,
    metadata: dict[str, Any] | None = None,
) -> tuple[ModelResponse, ModelRequest]:
    deps.runtime.check_limits({**dict(state), "budget": budget}, agent, agent)
    request = ModelRequest(
        agent=agent,
        messages=messages,
        tools=tools,
        response_schema=response_schema,
        defer_schema_validation=response_schema is not None,
        metadata=dict(metadata or {}),
    )
    request_preview = ModelRequest(agent=agent)
    try:
        response = deps.gateway.complete(request, deps.config_for(agent))
    except GatewayError as exc:
        raise RunFailure(exc.code, exc.message) from exc
    except RunFailure:
        raise
    budget["model_turns"] = int(budget.get("model_turns", 0) or 0) + 1
    apply_usage(budget, response, agent)
    _record_generation(deps, state, agent, request, response)
    deps.runtime.check_limits({**dict(state), "budget": budget}, agent, agent)
    return response, request


def _record_generation(
    deps: NodeDeps,
    state: Any,
    agent: str,
    request: ModelRequest,
    response: ModelResponse,
) -> None:
    tracer = getattr(deps.runtime.hooks, "tracer", None)
    context = getattr(deps.runtime.hooks, "trace_context", None)
    recorder = getattr(tracer, "record_generation", None)
    if tracer is None or context is None or not callable(recorder):
        return
    config = deps.config_for(agent)
    tool_names = [
        str(_get(call, "name", "") or "")
        for call in (_get(response, "tool_calls", None) or [])
    ]
    usage = _get(response, "usage", None)
    cost_usd = _get(usage, "cost_usd", None)
    try:
        recorder(
            context,
            f"model.{agent}",
            model=_get(response, "model_id", None) or config.model_id,
            input={"messages": request.messages},
            output={
                "content": _get(response, "content", None),
                "tool_calls": tool_names,
            },
            usage=usage,
            cost_usd=float(cost_usd) if cost_usd is not None else None,
            metadata={
                "agent": agent,
                "provider": _get(response, "provider", None) or config.provider,
                "variant": _get(response, "variant", None) or config.variant,
                "finish_reason": _get(response, "finish_reason", None),
                "node": _get(state, "current_node", None),
            },
        )
    except Exception:
        pass


def parse_structured(response: Any) -> Any:
    parsed = _get(response, "parsed_output", None)
    if parsed is not None:
        if hasattr(parsed, "model_dump"):
            return parsed.model_dump(mode="json")
        if isinstance(parsed, str):
            try:
                return __import__("json").loads(parsed)
            except Exception:
                return parsed
        return parsed
    content = _get(response, "content", None)
    if isinstance(content, str) and content.strip():
        try:
            return __import__("json").loads(content)
        except Exception:
            return None
    return None


def make_error_envelope(
    tool: str,
    code: str,
    message: str,
    *,
    hint: str | None = None,
    retryable: bool = False,
    violations: list[Any] | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {
        "code": code,
        "message": message,
        "retryable": retryable,
    }
    if hint:
        error["hint"] = hint
    if violations:
        serialized = []
        for item in violations:
            if isinstance(item, GuardrailViolation):
                serialized.append(item.model_dump())
            elif hasattr(item, "to_dict"):
                serialized.append(item.to_dict())
            elif isinstance(item, Mapping):
                serialized.append(dict(item))
            else:
                serialized.append({"message": str(item)})
        error["violations"] = serialized
    return {"ok": False, "tool": tool, "error": error}


def store_evidence(
    deps: NodeDeps,
    *,
    tool_name: str,
    arguments: dict[str, Any],
    payload: dict[str, Any],
    status: str,
    error_code: str | None = None,
    sql_hash: str | None = None,
    row_count: int = 0,
    truncated: bool = False,
    elapsed_ms: int = 0,
    agent_name: str = "data_analyst",
    node_name: str = "data_analyst",
    evidence_id: str | None = None,
) -> tuple[str, dict[str, Any]]:
    seq = len(deps.evidence_by_id) + 1
    if evidence_id is None:
        evidence_id = f"ev_{seq:04d}"
        while evidence_id in deps.evidence_by_id:
            seq += 1
            evidence_id = f"ev_{seq:04d}"
    else:
        suffix = evidence_id.rsplit("_", 1)[-1]
        if suffix.isdigit():
            seq = int(suffix)
    payload = dict(payload)
    payload["evidence_id"] = evidence_id
    record = {
        "id": evidence_id,
        "seq": seq,
        "tool_name": tool_name,
        "arguments": arguments,
        "status": status,
        "error_code": error_code,
        "sql_hash": sql_hash,
        "payload": payload,
        "row_count": row_count,
        "truncated": truncated,
        "elapsed_ms": elapsed_ms,
        "agent_name": agent_name,
        "node_name": node_name,
    }
    deps.evidence_by_id[evidence_id] = record
    if deps.evidence_sink is not None:
        deps.evidence_sink(record)
    return evidence_id, record


def evidence_payloads(deps: NodeDeps, ids: list[str] | None = None) -> list[dict[str, Any]]:
    if ids is None:
        ids = list(deps.evidence_by_id.keys())
    result: list[dict[str, Any]] = []
    for evidence_id in ids:
        record = deps.evidence_by_id.get(evidence_id)
        if record is not None:
            payload = record.get("payload") or {}
            compact: dict[str, Any] = {
                "evidence_id": payload.get("evidence_id", evidence_id)
            }
            if isinstance(payload, Mapping) and "data" in payload:
                compact["data"] = payload["data"]
            elif isinstance(payload, Mapping) and "error" in payload:
                compact["error"] = payload["error"]
            else:
                compact["value"] = payload
            result.append(compact)
    return result


def validation_dict(code: str, message: str, *, path: str = "") -> dict[str, Any]:
    return {"path": path, "code": code, "message": message}


def analysis_evidence_violations(analysis: AnalysisComplete, state: Any, deps: NodeDeps) -> list[dict[str, Any]]:
    request = _get(state, "request", {}) or {}
    mode = _get(request, "mode", "full")
    violations: list[dict[str, Any]] = []

    def _ok(evidence_id: str) -> bool:
        record = deps.evidence_by_id.get(evidence_id)
        return bool(record and record.get("status") == "ok")

    for evidence_id in analysis.used_evidence_ids:
        if not _ok(evidence_id):
            violations.append(
                validation_dict(
                    "ANALYSIS_EVIDENCE_INVALID",
                    f"Evidence '{evidence_id}' is not a successful result in this run.",
                    path="used_evidence_ids",
                )
            )
    for key in GOAL_KEYS:
        status = getattr(analysis.goal_status, key)
        evidence_ids = list(getattr(analysis.goal_evidence, key))
        for evidence_id in evidence_ids:
            if not _ok(evidence_id):
                violations.append(
                    validation_dict(
                        "ANALYSIS_EVIDENCE_INVALID",
                        f"Evidence '{evidence_id}' for goal '{key}' is not successful.",
                        path=f"goal_evidence.{key}",
                    )
                )
        if mode == "full":
            if status == "not_requested":
                violations.append(
                    validation_dict(
                        "ANALYSIS_GOAL_MISSING",
                        f"Full mode cannot mark goal '{key}' not_requested.",
                        path=f"goal_status.{key}",
                    )
                )
            elif status in ("ok", "partial") and not evidence_ids:
                violations.append(
                    validation_dict(
                        "ANALYSIS_GOAL_MISSING",
                        f"Goal '{key}' with status '{status}' requires successful evidence.",
                        path=f"goal_evidence.{key}",
                    )
                )
            elif status in ("insufficient_data", "not_supported"):
                if key not in analysis.unavailable_reasons and not evidence_ids:
                    violations.append(
                        validation_dict(
                            "ANALYSIS_GOAL_MISSING",
                            f"Unavailable goal '{key}' requires an unavailable reason.",
                            path=f"unavailable_reasons.{key}",
                        )
                    )
        else:
            if status in ("ok", "partial") and not evidence_ids:
                violations.append(
                    validation_dict(
                        "ANALYSIS_GOAL_MISSING",
                        f"Goal '{key}' with status '{status}' requires successful evidence.",
                        path=f"goal_evidence.{key}",
                    )
                )
    return violations


from .data_analyst import make_data_analyst_node
from .finalize import make_finalize_node
from .input_guard import make_input_guard_node
from .insight_generator import make_insight_generator_node
from .quality_checker import make_quality_checker_node
from .refusal import make_policy_refusal_node
from .render import make_renderer_node
from .report_generator import make_report_generator_node
from .validate import make_evidence_gate_node, make_validator_node

__all__ = [
    "NodeDeps",
    "make_data_analyst_node",
    "make_evidence_gate_node",
    "make_finalize_node",
    "make_input_guard_node",
    "make_insight_generator_node",
    "make_policy_refusal_node",
    "make_quality_checker_node",
    "make_renderer_node",
    "make_report_generator_node",
    "make_validator_node",
]
