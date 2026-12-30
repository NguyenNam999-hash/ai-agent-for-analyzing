"""Data Analyst Agent node: bounded tool loop and complete_analysis terminal tool."""

from __future__ import annotations

import copy
import json
import time
from typing import Any

from pydantic import ValidationError

from ...contracts import COMPLETE_ANALYSIS_TOOL, V2_TOOL_ARG_MODELS, AnalysisComplete
from ...errors import RunFailure, ToolError
from ...prompts import build_v2_messages
from ...time_scope import sql_respects_period
from ...tool_schemas import build_data_analyst_tool_schemas
from ..wrapper import wrap_node
from . import (
    NodeDeps,
    analysis_evidence_violations,
    copy_budget,
    guardrail_context,
    invoke_gateway,
    make_error_envelope,
    store_evidence,
)

MAX_DATA_ANALYST_TURNS = 16


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _call_name(call: Any) -> str:
    return str(_get(call, "name", "") or _get(_get(call, "function", None), "name", "") or "")


def _call_id(call: Any) -> str:
    return str(_get(call, "id", "") or f"call_{id(call)}")


def _call_raw_args(call: Any) -> str:
    raw = _get(call, "arguments_raw", None)
    if raw is None:
        function = _get(call, "function", None)
        raw = _get(function, "arguments", None)
    if raw is None:
        return "{}"
    if isinstance(raw, str):
        return raw
    return json.dumps(raw, ensure_ascii=False, sort_keys=True)


def _assistant_message(response: Any, calls: list[Any]) -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": _get(response, "content", "") or "",
        "tool_calls": [
            {
                "id": _call_id(call),
                "type": "function",
                "function": {
                    "name": _call_name(call),
                    "arguments": _call_raw_args(call),
                },
            }
            for call in calls
        ],
    }


def _tool_message(call: Any, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "role": "tool",
        "tool_call_id": _call_id(call),
        "content": json.dumps(payload, ensure_ascii=False, default=str),
    }


def _parse_args(call: Any) -> dict[str, Any]:
    raw = _call_raw_args(call)
    if not raw.strip():
        return {}
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("Tool arguments must be a JSON object.")
    return parsed


def _next_evidence_id(deps: NodeDeps) -> str:
    seq = len(deps.evidence_by_id) + 1
    evidence_id = f"ev_{seq:04d}"
    while evidence_id in deps.evidence_by_id:
        seq += 1
        evidence_id = f"ev_{seq:04d}"
    return evidence_id


def _row_count(data: Any) -> int:
    if isinstance(data, dict):
        for key in ("rows", "top_by_revenue", "segments", "monthly", "months"):
            if isinstance(data.get(key), list):
                return len(data[key])
        if isinstance(data.get("count"), int):
            return data["count"]
    return 1


def make_data_analyst_node(deps: NodeDeps):
    tool_schemas = build_data_analyst_tool_schemas()
    tool_cache: dict[str, tuple[str, dict[str, Any]]] = {}

    def _record_error(
        tool_name: str,
        *,
        arguments: dict[str, Any],
        code: str,
        message: str,
        hint: str | None = None,
        violations: list[Any] | None = None,
        elapsed_ms: int = 0,
    ) -> tuple[str, dict[str, Any]]:
        payload = make_error_envelope(
            tool_name,
            code,
            message,
            hint=hint,
            violations=violations,
        )
        return store_evidence(
            deps,
            tool_name=tool_name,
            arguments=arguments,
            payload=payload,
            status="error",
            error_code=code,
            elapsed_ms=elapsed_ms,
        )

    def _node(state: dict[str, Any]) -> dict[str, Any]:
        budget = copy_budget(state)
        request = state.get("request") or {}
        plan = state.get("plan") or {}
        requested_period = plan.get("requested_period")
        if not isinstance(requested_period, dict):
            requested_period = None
        insights = state.get("insights") or {}
        followup_request = state.get("followup_request") or (
            insights.get("needs_more_evidence") if isinstance(insights, dict) else None
        )
        user_payload: dict[str, Any] = {
            "mode": request.get("mode", "full"),
            "question": request.get("question", ""),
            "language": request.get("language", "en"),
            "dataset_version": request.get("dataset_version", deps.dataset_version),
            "as_of_date": request.get("as_of_date", deps.as_of_date),
            "focus": plan.get("focus") or state.get("focus"),
            "followup_request": followup_request,
        }
        if requested_period is not None:
            user_payload["requested_period"] = requested_period
        messages = build_v2_messages("data_analyst", user_payload)
        new_evidence_ids: list[str] = []
        seen_in_call: set[str] = set()
        reminded = False
        context = guardrail_context(state, deps, node="data_analyst", agent="data_analyst")

        for _ in range(MAX_DATA_ANALYST_TURNS):
            response, _ = invoke_gateway(
                deps,
                state,
                budget,
                agent="data_analyst",
                messages=messages,
                tools=tool_schemas,
            )
            calls = list(_get(response, "tool_calls", []) or [])
            if _get(response, "finish_reason", None) == "length":
                raise RunFailure("MODEL_OUTPUT_TRUNCATED", "Model output hit the output token limit.")
            if not calls:
                if not reminded:
                    reminded = True
                    messages.append({"role": "assistant", "content": _get(response, "content", "") or ""})
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "Use the provided data tools and finish with complete_analysis alone. "
                                "Do not answer with plain text."
                            ),
                        }
                    )
                    continue
                raise RunFailure("NO_TOOL_CALL", "Model returned plain text without a tool call.")

            names = [_call_name(call) for call in calls]
            if COMPLETE_ANALYSIS_TOOL in names:
                if len(calls) > 1:
                    messages.append(_assistant_message(response, calls))
                    budget["tool_calls"] = int(budget.get("tool_calls", 0) or 0) + len(calls)
                    deps.runtime.check_limits({**dict(state), "budget": budget}, "data_analyst", "data_analyst")
                    for call in calls:
                        messages.append(
                            _tool_message(
                                call,
                                make_error_envelope(
                                    _call_name(call),
                                    "COMPLETE_ANALYSIS_MUST_BE_ALONE",
                                    "complete_analysis must be the only tool call in its turn.",
                                ),
                            )
                        )
                    continue
                call = calls[0]
                budget["tool_calls"] = int(budget.get("tool_calls", 0) or 0) + 1
                deps.runtime.check_limits({**dict(state), "budget": budget}, "data_analyst", "data_analyst")
                try:
                    parsed_args = _parse_args(call)
                except Exception as exc:
                    parsed_args = None
                    error_envelope = make_error_envelope(
                        COMPLETE_ANALYSIS_TOOL,
                        "ANALYSIS_INVALID",
                        f"AnalysisComplete arguments could not be parsed: {exc}",
                    )
                    messages.append(_assistant_message(response, calls))
                    messages.append(_tool_message(call, error_envelope))
                    continue
                decision = deps.runtime.evaluate_guardrail(
                    "tool_pre",
                    state,
                    {"agent": "data_analyst", "tool": COMPLETE_ANALYSIS_TOOL, "args": parsed_args},
                    context=context,
                )
                if decision.decision != "allow":
                    error_envelope = make_error_envelope(
                        COMPLETE_ANALYSIS_TOOL,
                        "ANALYSIS_INVALID",
                        decision.message or "AnalysisComplete failed validation.",
                        violations=decision.violations,
                    )
                    messages.append(_assistant_message(response, calls))
                    messages.append(_tool_message(call, error_envelope))
                    continue
                try:
                    analysis = AnalysisComplete.model_validate(parsed_args)
                except ValidationError as exc:
                    violations = [
                        {
                            "path": ".".join(str(part) for part in error.get("loc", ())),
                            "code": "ANALYSIS_INVALID",
                            "message": str(error.get("msg", "Invalid.")),
                        }
                        for error in exc.errors()[:20]
                    ]
                    messages.append(_assistant_message(response, calls))
                    messages.append(
                        _tool_message(
                            call,
                            make_error_envelope(
                                COMPLETE_ANALYSIS_TOOL,
                                "ANALYSIS_INVALID",
                                "AnalysisComplete failed schema validation.",
                                violations=violations,
                            ),
                        )
                    )
                    continue
                violations = analysis_evidence_violations(analysis, state, deps)
                if violations:
                    messages.append(_assistant_message(response, calls))
                    messages.append(
                        _tool_message(
                            call,
                            make_error_envelope(
                                COMPLETE_ANALYSIS_TOOL,
                                "ANALYSIS_INVALID",
                                "AnalysisComplete failed evidence/coverage validation.",
                                violations=violations,
                            ),
                        )
                    )
                    continue
                return {
                    "analysis": analysis.model_dump(mode="json"),
                    "budget": budget,
                    "evidence_refs": new_evidence_ids,
                }

            messages.append(_assistant_message(response, calls))
            for call in calls:
                name = _call_name(call)
                budget["tool_calls"] = int(budget.get("tool_calls", 0) or 0) + 1
                deps.runtime.check_limits({**dict(state), "budget": budget}, "data_analyst", "data_analyst")
                try:
                    parsed_args = _parse_args(call)
                except Exception as exc:
                    parsed_args = {}
                    evidence_id, _ = _record_error(
                        name,
                        arguments={},
                        code="TOOL_INVALID_ARGS",
                        message=f"Tool arguments must be a JSON object: {exc}",
                    )
                    new_evidence_ids.append(evidence_id)
                    messages.append(_tool_message(call, deps.evidence_by_id[evidence_id]["payload"]))
                    continue
                if requested_period is not None:
                    date_model = V2_TOOL_ARG_MODELS.get(name)
                    if (
                        date_model is not None
                        and "date_from" in date_model.model_fields
                        and "date_to" in date_model.model_fields
                    ):
                        parsed_args = {
                            **parsed_args,
                            "date_from": requested_period.get("date_from"),
                            "date_to": requested_period.get("date_to"),
                        }
                decision = deps.runtime.evaluate_guardrail(
                    "tool_pre",
                    state,
                    {"agent": "data_analyst", "tool": name, "args": parsed_args},
                    context=context,
                )
                if decision.decision != "allow":
                    code = decision.code or "TOOL_INVALID_ARGS"
                    evidence_id, _ = _record_error(
                        name,
                        arguments=parsed_args,
                        code=code,
                        message=decision.message or "Tool call failed guardrails.",
                        violations=decision.violations,
                    )
                    new_evidence_ids.append(evidence_id)
                    if code == "SQL_POLICY_VIOLATION":
                        budget["policy_violations"] = int(budget.get("policy_violations", 0) or 0) + 1
                        deps.runtime.check_limits(
                            {**dict(state), "budget": budget}, "data_analyst", "data_analyst"
                        )
                    messages.append(_tool_message(call, deps.evidence_by_id[evidence_id]["payload"]))
                    continue
                model_cls = V2_TOOL_ARG_MODELS.get(name)
                if model_cls is None:
                    evidence_id, _ = _record_error(
                        name,
                        arguments=parsed_args,
                        code="TOOL_NOT_FOUND",
                        message=f"Unknown tool '{name}'.",
                    )
                    new_evidence_ids.append(evidence_id)
                    messages.append(_tool_message(call, deps.evidence_by_id[evidence_id]["payload"]))
                    continue
                try:
                    args = model_cls.model_validate(parsed_args)
                except ValidationError as exc:
                    violations = [
                        {
                            "path": ".".join(str(part) for part in error.get("loc", ())),
                            "code": "TOOL_INVALID_ARGS",
                            "message": str(error.get("msg", "Invalid.")),
                        }
                        for error in exc.errors()[:10]
                    ]
                    evidence_id, _ = _record_error(
                        name,
                        arguments=parsed_args,
                        code="TOOL_INVALID_ARGS",
                        message="Tool arguments failed schema validation.",
                        violations=violations,
                    )
                    new_evidence_ids.append(evidence_id)
                    messages.append(_tool_message(call, deps.evidence_by_id[evidence_id]["payload"]))
                    continue

                if (
                    name == "run_sql"
                    and requested_period is not None
                    and not sql_respects_period(
                        args.sql,  # type: ignore[attr-defined]
                        str(requested_period.get("date_from") or ""),
                        str(requested_period.get("date_to") or ""),
                    )
                ):
                    evidence_id, _ = _record_error(
                        name,
                        arguments=args.model_dump(mode="json"),
                        code="SQL_PERIOD_FILTER_REQUIRED",
                        message=(
                            "run_sql must filter invoice_date to the requested period using both "
                            f"date_from '{requested_period.get('date_from')}' and "
                            f"date_to '{requested_period.get('date_to')}'."
                        ),
                        hint=(
                            "Add WHERE invoice_date >= 'date_from'::date AND "
                            "invoice_date <= 'date_to'::date, or use a curated tool with date_from/date_to."
                        ),
                    )
                    new_evidence_ids.append(evidence_id)
                    messages.append(_tool_message(call, deps.evidence_by_id[evidence_id]["payload"]))
                    continue

                cache_key = (
                    f"{name}:"
                    + json.dumps(args.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
                )
                cached = tool_cache.get(cache_key)
                if cached is not None:
                    evidence_id, cached_payload = cached
                    if cache_key in seen_in_call:
                        reused_payload: dict[str, Any] = {
                            "ok": True,
                            "evidence_id": evidence_id,
                            "tool": name,
                            "meta": {"reused": True},
                            "message": (
                                f"Reuse existing evidence {evidence_id} from this run; "
                                "do not call this tool with the same arguments again."
                            ),
                        }
                    else:
                        reused_payload = copy.deepcopy(cached_payload)
                        reused_payload.setdefault("meta", {})["reused"] = True
                    seen_in_call.add(cache_key)
                    messages.append(_tool_message(call, reused_payload))
                    continue

                if name == "run_sql":
                    existing_sql_calls = sum(
                        1
                        for record in deps.evidence_by_id.values()
                        if record.get("tool_name") == "run_sql"
                    )
                    if existing_sql_calls >= max(0, int(deps.max_run_sql_calls)):
                        messages.append(
                            _tool_message(
                                call,
                                make_error_envelope(
                                    name,
                                    "SQL_CALL_LIMIT_REACHED",
                                    "The per-run run_sql call cap is reached. Use existing evidence and finish with complete_analysis.",
                                    hint="Do not call run_sql again; rely on curated tools/existing evidence.",
                                ),
                            )
                        )
                        continue

                started = time.perf_counter()
                try:
                    if name == "run_sql":
                        if deps.sql_executor is None:
                            raise ToolError(
                                "ANALYTICS_DB_UNAVAILABLE",
                                "Analytics database executor is not configured.",
                            )
                        raw_data = deps.sql_executor.run_sql(args.sql, args.purpose)  # type: ignore[attr-defined]
                        sql_hash = raw_data.get("sql_hash")
                        data = {key: value for key, value in raw_data.items() if key != "sql_hash"}
                        truncated = bool(raw_data.get("truncated"))
                        row_count = int(raw_data.get("returned_rows", len(raw_data.get("rows", []))))
                        elapsed_ms = int((time.perf_counter() - started) * 1000)
                    else:
                        tools = deps.tools
                        if tools is None:
                            from ...tools import AnalyticsTools

                            tools = AnalyticsTools(deps.sql_executor, deps.dataset_version)
                        data = tools.dispatch(name, args)
                        sql_hash = None
                        truncated = False
                        row_count = _row_count(data)
                        elapsed_ms = int((time.perf_counter() - started) * 1000)
                    evidence_id = _next_evidence_id(deps)
                    if isinstance(data, dict) and isinstance(data.get("scope"), dict):
                        scope = data["scope"]
                    elif requested_period is not None and name != "get_dataset_semantics":
                        scope = {
                            **deps.scope(),
                            "date_from": requested_period.get("date_from"),
                            "date_to": requested_period.get("date_to"),
                        }
                    else:
                        scope = deps.scope()
                    payload = {
                        "ok": True,
                        "evidence_id": evidence_id,
                        "tool": name,
                        "scope": scope,
                        "data": data,
                        "meta": {
                            "elapsed_ms": elapsed_ms,
                            "row_count": row_count,
                            "truncated": truncated,
                            "reused": False,
                            **({"sql_hash": sql_hash} if sql_hash else {}),
                        },
                    }
                    post = deps.runtime.evaluate_guardrail(
                        "tool_post", state, payload, context=context
                    )
                    if post.decision == "block":
                        raise RunFailure(
                            post.code or "GUARDRAIL_ERROR",
                            post.message or "Tool result blocked by guardrails.",
                        )
                    if post.decision != "allow":
                        evidence_id, _ = _record_error(
                            name,
                            arguments=args.model_dump(mode="json"),
                            code=post.code or "TOOL_POST_GUARDRAIL_FAILED",
                            message=post.message or "Tool result failed guardrails.",
                            violations=post.violations,
                            elapsed_ms=elapsed_ms,
                        )
                        new_evidence_ids.append(evidence_id)
                        messages.append(_tool_message(call, deps.evidence_by_id[evidence_id]["payload"]))
                        continue
                    evidence_id, stored_record = store_evidence(
                        deps,
                        tool_name=name,
                        arguments=args.model_dump(mode="json"),
                        payload=payload,
                        status="ok",
                        sql_hash=sql_hash,
                        row_count=row_count,
                        truncated=truncated,
                        elapsed_ms=elapsed_ms,
                        evidence_id=evidence_id,
                    )
                    tool_cache[cache_key] = (evidence_id, stored_record.get("payload") or payload)
                    seen_in_call.add(cache_key)
                    new_evidence_ids.append(evidence_id)
                    messages.append(_tool_message(call, deps.evidence_by_id[evidence_id]["payload"]))
                except RunFailure:
                    raise
                except ToolError as exc:
                    elapsed_ms = int((time.perf_counter() - started) * 1000)
                    evidence_id, _ = _record_error(
                        name,
                        arguments=args.model_dump(mode="json"),
                        code=exc.code,
                        message=exc.message,
                        hint=exc.hint,
                        elapsed_ms=elapsed_ms,
                    )
                    new_evidence_ids.append(evidence_id)
                    if exc.code == "SQL_POLICY_VIOLATION":
                        budget["policy_violations"] = int(budget.get("policy_violations", 0) or 0) + 1
                        deps.runtime.check_limits(
                            {**dict(state), "budget": budget}, "data_analyst", "data_analyst"
                        )
                    messages.append(_tool_message(call, deps.evidence_by_id[evidence_id]["payload"]))
                except Exception as exc:
                    elapsed_ms = int((time.perf_counter() - started) * 1000)
                    evidence_id, _ = _record_error(
                        name,
                        arguments=args.model_dump(mode="json"),
                        code="TOOL_EXECUTION_FAILED",
                        message="Tool execution failed.",
                        elapsed_ms=elapsed_ms,
                    )
                    new_evidence_ids.append(evidence_id)
                    messages.append(_tool_message(call, deps.evidence_by_id[evidence_id]["payload"]))

        raise RunFailure("BUDGET_EXHAUSTED", "Maximum Data Analyst steps reached before complete_analysis.")

    return wrap_node("data_analyst", _node, runtime=deps.runtime, agent_name="data_analyst")
