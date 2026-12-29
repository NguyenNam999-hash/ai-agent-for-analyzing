"""Frozen v1 runtime harness: loop, tools, budgets, validation and repair.

This module is the `AGENT_ORCHESTRATOR=legacy_loop` rollback path. It is
frozen for the rollback window: do not add new features here; v2 changes go
through the LangGraph graph/nodes and guardrail modules.
"""

from __future__ import annotations

import copy
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import ValidationError

from .contracts import (
    TOOL_ARG_MODELS,
    FinalizeReportArgs,
    ReportDocument,
)
from .errors import RunFailure, ToolError
from .model_gateway import ModelClient, ModelConfig, ModelResponse, TokenUsage
from .prompts import SYSTEM_PROMPT_V1, build_user_message
from .renderer import render_report
from .sql_executor import SqlExecutor
from .tool_schemas import build_tool_schemas
from .tools import AnalyticsTools
from .validator import Violation, validate_report

logger = logging.getLogger("app.analytics_agent")

CURATED_TOOLS = frozenset(
    {
        "product_preferences",
        "seasonal_profile",
        "customer_segments",
        "purchase_trends",
        "detect_anomalies",
        "market_basket",
    }
)


@dataclass(slots=True)
class HarnessLimits:
    max_steps: int = 24
    max_tool_calls: int = 30
    max_repairs: int = 2
    timeout_seconds: int = 180
    max_input_tokens: int = 200_000
    max_result_bytes: int = 65_536
    cost_limit_usd: float = 0.05
    max_policy_violations: int = 3


@dataclass(slots=True)
class HarnessHooks:
    persist_evidence: Callable[[dict[str, Any]], None] | None = None
    update_progress: Callable[[dict[str, Any]], None] | None = None
    is_cancelled: Callable[[], bool] | None = None


@dataclass(slots=True)
class HarnessResult:
    report: ReportDocument
    report_json: dict[str, Any]
    rendered: dict[str, Any]
    markdown: str
    evidence: list[dict[str, Any]]
    step_count: int
    tool_call_count: int
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    cost_usd: float


@dataclass
class _State:
    evidence: list[dict[str, Any]] = field(default_factory=list)
    evidence_by_id: dict[str, dict[str, Any]] = field(default_factory=dict)
    reuse_cache: dict[str, dict[str, Any]] = field(default_factory=dict)
    step_count: int = 0
    tool_call_count: int = 0
    repairs: int = 0
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    policy_violations: int = 0
    started_at: float = field(default_factory=time.monotonic)

    def progress(self) -> dict[str, Any]:
        return {
            "step_count": self.step_count,
            "tool_call_count": self.tool_call_count,
            "input_tokens": self.input_tokens,
            "cached_input_tokens": self.cached_input_tokens,
            "output_tokens": self.output_tokens,
            "cost_usd": round(self.cost_usd, 8),
        }


class AnalyticsHarness:
    def __init__(
        self,
        *,
        model_client: ModelClient,
        model_config: ModelConfig,
        sql_executor: SqlExecutor,
        dataset_version: str,
        as_of_date: str = "2022-12-10",
        limits: HarnessLimits | None = None,
    ) -> None:
        self.model_client = model_client
        self.model_config = model_config
        self.tools = AnalyticsTools(sql_executor, dataset_version)
        self.sql_executor = sql_executor
        self.dataset_version = dataset_version
        self.as_of_date = as_of_date
        self.limits = limits or HarnessLimits()
        self.tool_schemas = build_tool_schemas()

    def _cancelled(self, hooks: HarnessHooks) -> bool:
        return bool(hooks.is_cancelled and hooks.is_cancelled())

    def _progress(self, hooks: HarnessHooks, state: _State) -> None:
        if hooks.update_progress:
            hooks.update_progress(state.progress())

    def _store_evidence(
        self, hooks: HarnessHooks, state: _State, record: dict[str, Any]
    ) -> None:
        state.evidence.append(record)
        state.evidence_by_id[record["id"]] = record
        if hooks.persist_evidence:
            hooks.persist_evidence(record)

    def _error_evidence(
        self,
        *,
        tool_name: str,
        arguments: dict[str, Any],
        error: ToolError,
        elapsed_ms: int,
    ) -> dict[str, Any]:
        return {
            "id": "",
            "tool_name": tool_name,
            "arguments": arguments,
            "status": "error",
            "error_code": error.code,
            "sql_hash": None,
            "payload": error.to_envelope(tool_name),
            "row_count": 0,
            "truncated": False,
            "elapsed_ms": elapsed_ms,
        }

    def _execute_tool(
        self,
        *,
        tool_name: str,
        raw_arguments: Any,
        hooks: HarnessHooks,
        state: _State,
        session_id: str,
    ) -> dict[str, Any]:
        if state.tool_call_count >= self.limits.max_tool_calls:
            raise RunFailure("BUDGET_EXHAUSTED", "Maximum tool calls reached before final report.")
        state.tool_call_count += 1
        self._progress(hooks, state)

        # Parse and validate arguments.
        try:
            if isinstance(raw_arguments, str):
                parsed_args = json.loads(raw_arguments) if raw_arguments.strip() else {}
            elif isinstance(raw_arguments, dict):
                parsed_args = raw_arguments
            else:
                raise ValueError("arguments must be JSON object")
            if not isinstance(parsed_args, dict):
                raise ValueError("arguments must be JSON object")
        except Exception as exc:
            error = ToolError("TOOL_INVALID_ARGS", f"Tool arguments must be a JSON object: {exc}")
            record = self._error_evidence(
                tool_name=tool_name, arguments={}, error=error, elapsed_ms=0
            )
            return self._persist_new_error(record, hooks, state, session_id)

        model_cls = TOOL_ARG_MODELS.get(tool_name)
        if model_cls is None:
            error = ToolError("TOOL_NOT_FOUND", f"Unknown tool '{tool_name}'.")
            record = self._error_evidence(
                tool_name=tool_name,
                arguments=parsed_args,
                error=error,
                elapsed_ms=0,
            )
            return self._persist_new_error(record, hooks, state, session_id)
        try:
            args = model_cls.model_validate(parsed_args)
        except ValidationError as exc:
            fields = "; ".join(
                f"{'.'.join(str(p) for p in err.get('loc', ()))}: {err.get('msg')}"
                for err in exc.errors()[:8]
            )
            error = ToolError("TOOL_INVALID_ARGS", f"Invalid arguments: {fields}")
            record = self._error_evidence(
                tool_name=tool_name,
                arguments=parsed_args,
                error=error,
                elapsed_ms=0,
            )
            return self._persist_new_error(record, hooks, state, session_id)

        cache_key = f"{tool_name}:{json.dumps(args.model_dump(), sort_keys=True, ensure_ascii=False)}"
        cached = state.reuse_cache.get(cache_key)
        if cached is not None:
            reused = copy.deepcopy(cached)
            reused["payload"].setdefault("meta", {})["reused"] = True
            if tool_name in CURATED_TOOLS or tool_name == "run_sql":
                # Same evidence id remains valid for report claims.
                return reused["payload"]
            return reused["payload"]

        started = time.perf_counter()
        if hooks.persist_evidence:
            pass
        try:
            if tool_name == "run_sql":
                data = self.sql_executor.run_sql(args.sql, args.purpose)  # type: ignore[union-attr]
                sql_hash = data.get("sql_hash")
                truncated = bool(data.get("truncated"))
                row_count = int(data.get("returned_rows", len(data.get("rows", []))))
                elapsed = int(time.perf_counter() - started)
                data = {k: v for k, v in data.items() if k != "sql_hash"}
                meta = {
                    "elapsed_ms": elapsed,
                    "row_count": row_count,
                    "truncated": truncated,
                    "reused": False,
                    **({"sql_hash": sql_hash} if sql_hash else {}),
                }
            else:
                data = self.tools.dispatch(tool_name, args)
                elapsed = int((time.perf_counter() - started) * 1000)
                sql_hash = None
                truncated = False
                row_count = self._row_count(data)
                meta = {
                    "elapsed_ms": elapsed,
                    "row_count": row_count,
                    "truncated": truncated,
                    "reused": False,
                }
            seq = len(state.evidence) + 1
            evidence_id = f"ev_{seq:04d}"
            scope = self.tools.scope() if tool_name not in ("get_dataset_semantics",) else {
                "dataset_version": self.dataset_version,
                "as_of_date": self.as_of_date,
            }
            payload = {
                "ok": True,
                "evidence_id": evidence_id,
                "tool": tool_name,
                "scope": scope,
                "data": data,
                "meta": meta,
            }
            serialized = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
            if len(serialized) > self.limits.max_result_bytes:
                raise ToolError(
                    "SQL_RESULT_TOO_LARGE",
                    "Tool result exceeds the configured payload limit.",
                    hint="Request a smaller limit/top_n or aggregate more.",
                )
            record = {
                "id": evidence_id,
                "seq": seq,
                "tool_name": tool_name,
                "arguments": args.model_dump(mode="json"),
                "status": "ok",
                "error_code": None,
                "sql_hash": sql_hash,
                "payload": payload,
                "row_count": row_count,
                "truncated": truncated,
                "elapsed_ms": elapsed,
            }
            self._store_evidence(hooks, state, record)
            state.reuse_cache[cache_key] = copy.deepcopy(record)
            return payload
        except ToolError as error:
            elapsed = int((time.perf_counter() - started) * 1000)
            if error.code == "SQL_POLICY_VIOLATION":
                state.policy_violations += 1
                if state.policy_violations >= self.limits.max_policy_violations:
                    raise RunFailure(
                        "POLICY_VIOLATION_LIMIT",
                        "Too many SQL policy violations in one run.",
                    ) from error
            record = self._error_evidence(
                tool_name=tool_name,
                arguments=args.model_dump(mode="json"),
                error=error,
                elapsed_ms=elapsed,
            )
            self._persist_new_error_record(record, hooks, state, cache_key=cache_key)
            return record["payload"]
        except RunFailure:
            raise
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("analytics_tool_unexpected_error", extra={"tool": tool_name})
            error = ToolError("TOOL_EXECUTION_FAILED", "Tool execution failed unexpectedly.")
            record = self._error_evidence(
                tool_name=tool_name,
                arguments=args.model_dump(mode="json"),
                error=error,
                elapsed_ms=int((time.perf_counter() - started) * 1000),
            )
            return self._persist_new_error_record(record, hooks, state, cache_key=cache_key)["payload"]

    def _persist_new_error(
        self,
        record: dict[str, Any],
        hooks: HarnessHooks,
        state: _State,
        session_id: str,
    ) -> dict[str, Any]:
        return self._persist_new_error_record(record, hooks, state, cache_key=None)["payload"]

    def _persist_new_error_record(
        self,
        record: dict[str, Any],
        hooks: HarnessHooks,
        state: _State,
        *,
        cache_key: str | None,
    ) -> dict[str, Any]:
        seq = len(state.evidence) + 1
        evidence_id = f"ev_{seq:04d}"
        record["id"] = evidence_id
        record["seq"] = seq
        payload = record["payload"]
        payload["evidence_id"] = evidence_id
        if cache_key:
            state.reuse_cache[cache_key] = copy.deepcopy(record)
        self._store_evidence(hooks, state, record)
        return record

    @staticmethod
    def _row_count(data: Any) -> int:
        if isinstance(data, dict):
            for key in ("rows", "top_by_revenue", "segments", "monthly", "months"):
                if isinstance(data.get(key), list):
                    return len(data[key])
            if "count" in data and isinstance(data["count"], int):
                return data["count"]
        return 1

    def run(
        self,
        *,
        run_id: str,
        mode: str,
        question: str,
        language: str,
        focus: str | None = None,
        hooks: HarnessHooks | None = None,
    ) -> HarnessResult:
        hooks = hooks or HarnessHooks()
        state = _State()
        session_id = run_id
        user_message = build_user_message(
            mode=mode,
            question=question,
            language=language,
            dataset_version=self.dataset_version,
            focus=focus,
        )
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT_V1},
            {"role": "user", "content": user_message},
        ]
        reminded = False

        def bump_usage(response_usage: TokenUsage) -> None:
            state.input_tokens += response_usage.input_tokens
            state.cached_input_tokens += response_usage.cached_input_tokens
            state.output_tokens += response_usage.output_tokens
            state.cost_usd += response_usage.cost_usd
            if state.input_tokens > self.limits.max_input_tokens:
                raise RunFailure("TOKEN_BUDGET_EXCEEDED", "Input token budget exceeded.")
            if state.cost_usd > self.limits.cost_limit_usd:
                raise RunFailure("COST_BUDGET_EXCEEDED", "Run cost budget exceeded.")

        for _ in range(self.limits.max_steps):
            if self._cancelled(hooks):
                raise RunFailure("CANCELLED", "Run was cancelled.")
            if time.monotonic() - state.started_at > self.limits.timeout_seconds:
                raise RunFailure("RUN_TIMEOUT", "Run exceeded its wall-clock budget.")
            if state.input_tokens >= self.limits.max_input_tokens:
                raise RunFailure("TOKEN_BUDGET_EXCEEDED", "Input token budget exceeded.")
            if state.cost_usd >= self.limits.cost_limit_usd:
                raise RunFailure("COST_BUDGET_EXCEEDED", "Run cost budget exceeded.")

            try:
                response: ModelResponse = self.model_client.complete(
                    messages=messages,
                    tools=self.tool_schemas,
                    config=self.model_config,
                    session_id=session_id,
                )
            except Exception as exc:
                if isinstance(exc, RunFailure):
                    raise
                code = getattr(exc, "code", "MODEL_ERROR")
                message = getattr(exc, "message", "Model call failed.")
                raise RunFailure(str(code), str(message)[:300]) from exc

            state.step_count += 1
            bump_usage(response.usage)
            self._progress(hooks, state)

            if response.finish_reason == "length":
                raise RunFailure("MODEL_OUTPUT_TRUNCATED", "Model response hit the output token limit.")
            if self._cancelled(hooks):
                raise RunFailure("CANCELLED", "Run was cancelled.")

            if not response.tool_calls:
                if not reminded:
                    reminded = True
                    messages.append({"role": "assistant", "content": response.content or ""})
                    messages.append(
                        {
                            "role": "user",
                            "content": "Use the provided tools to continue and finish with finalize_report. Do not answer with plain text.",
                        }
                    )
                    continue
                raise RunFailure("NO_TOOL_CALL", "Model returned plain text without a tool call.")

            assistant_tool_calls = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.arguments_raw},
                }
                for call in response.tool_calls
            ]
            messages.append(
                {
                    "role": "assistant",
                    "content": response.content or "",
                    "tool_calls": assistant_tool_calls,
                }
            )

            multi_call = len(response.tool_calls) > 1
            for call in response.tool_calls:
                if call.name == "finalize_report":
                    if multi_call:
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call.id,
                                "content": json.dumps(
                                    {
                                        "ok": False,
                                        "tool": "finalize_report",
                                        "error": {
                                            "code": "FINALIZE_MUST_BE_ALONE",
                                            "message": "finalize_report must be the only tool call in its turn.",
                                            "retryable": False,
                                            "hint": "Call finalize_report alone after processing other tools.",
                                        },
                                    }
                                ),
                            }
                        )
                        continue
                    state.tool_call_count += 1
                    self._progress(hooks, state)
                    if state.tool_call_count > self.limits.max_tool_calls:
                        raise RunFailure("BUDGET_EXHAUSTED", "Maximum tool calls reached before final report.")
                    try:
                        parsed_args = json.loads(call.arguments_raw) if call.arguments_raw.strip() else {}
                        if not isinstance(parsed_args, dict):
                            raise ValueError("arguments must be an object")
                        validated_args = FinalizeReportArgs.model_validate(parsed_args)
                        raw_report = validated_args.report
                    except ValidationError as exc:
                        violations = [
                            {
                                "path": ".".join(str(p) for p in err.get("loc", ())),
                                "code": "REPORT_SCHEMA_INVALID",
                                "message": str(err.get("msg")),
                            }
                            for err in exc.errors()[:20]
                        ]
                        logger.warning(
                            "analytics_finalize_schema_invalid: %s",
                            json.dumps(violations[:10], ensure_ascii=False),
                        )
                        state.repairs += 1
                        if state.repairs > self.limits.max_repairs:
                            raise RunFailure(
                                "REPORT_VALIDATION_FAILED",
                                "Report failed schema validation after repair budget.",
                            ) from exc
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call.id,
                                "content": json.dumps(
                                    {
                                        "ok": False,
                                        "tool": "finalize_report",
                                        "error": {
                                            "code": "REPORT_VALIDATION_FAILED",
                                            "message": "The report failed schema validation.",
                                            "retryable": False,
                                            "hint": "Fix the violations and call finalize_report again.",
                                            "violations": violations,
                                        },
                                    }
                                ),
                            }
                        )
                        continue
                    except Exception as exc:
                        state.repairs += 1
                        if state.repairs > self.limits.max_repairs:
                            raise RunFailure(
                                "REPORT_VALIDATION_FAILED",
                                "Report arguments could not be parsed after repair budget.",
                            ) from exc
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call.id,
                                "content": json.dumps(
                                    {
                                        "ok": False,
                                        "tool": "finalize_report",
                                        "error": {
                                            "code": "REPORT_SCHEMA_INVALID",
                                            "message": f"Could not parse report arguments: {exc}",
                                            "retryable": False,
                                            "hint": "Call finalize_report with a valid report object.",
                                        },
                                    }
                                ),
                            }
                        )
                        continue

                    document, violations = validate_report(
                        raw_report,
                        run_mode=mode,
                        language=language,
                        dataset_version=self.dataset_version,
                        as_of_date=self.as_of_date,
                        evidence_by_id=state.evidence_by_id,
                    )
                    if violations:
                        state.repairs += 1
                        if state.repairs > self.limits.max_repairs:
                            raise RunFailure(
                                "REPORT_VALIDATION_FAILED",
                                "Report failed validation after repair budget.",
                            )
                        violations_payload = [v.to_dict() for v in violations[:30]]
                        logger.warning(
                            "analytics_finalize_validation_invalid: %s",
                            json.dumps(violations_payload[:10], ensure_ascii=False),
                        )
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call.id,
                                "content": json.dumps(
                                    {
                                        "ok": False,
                                        "tool": "finalize_report",
                                        "error": {
                                            "code": "REPORT_VALIDATION_FAILED",
                                            "message": f"Report has {len(violations)} validation violation(s).",
                                            "retryable": False,
                                            "hint": "Fix every violation using evidence from this run and call finalize_report again.",
                                            "violations": violations_payload,
                                        },
                                    },
                                    ensure_ascii=False,
                                ),
                            }
                        )
                        self._progress(hooks, state)
                        continue
                    assert document is not None
                    rendered, markdown = render_report(document, state.evidence_by_id)
                    return HarnessResult(
                        report=document,
                        report_json=document.model_dump(mode="json"),
                        rendered=rendered,
                        markdown=markdown,
                        evidence=state.evidence,
                        step_count=state.step_count,
                        tool_call_count=state.tool_call_count,
                        input_tokens=state.input_tokens,
                        cached_input_tokens=state.cached_input_tokens,
                        output_tokens=state.output_tokens,
                        cost_usd=round(state.cost_usd, 8),
                    )

                payload = self._execute_tool(
                    tool_name=call.name,
                    raw_arguments=call.arguments_raw,
                    hooks=hooks,
                    state=state,
                    session_id=session_id,
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": json.dumps(payload, ensure_ascii=False, default=str),
                    }
                )

        raise RunFailure("BUDGET_EXHAUSTED", "Maximum steps reached before final report.")
