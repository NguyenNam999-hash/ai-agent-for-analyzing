"""Tool-call allowlist, argument, and SQL policy guardrails."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from ..contracts import AGENT_TOOL_ALLOWLIST, V2_TOOL_ARG_MODELS
from ..errors import ToolError
from ..sql_executor import validate_sql_policy
from ._util import field
from .engine import GuardrailContext, GuardrailEngine
from .models import (
    GuardrailDecision,
    GuardrailViolation,
    allow_decision,
    block_decision,
    repair_decision,
)


def guard_tool_pre(ctx: GuardrailContext, payload: Any) -> GuardrailDecision:
    agent = field(payload, "agent", ctx.agent)
    tool = field(payload, "tool", None) or field(payload, "name", None) or field(payload, "tool_name", None)
    args = field(payload, "args", {})
    if args is None:
        args = {}
    if agent != "data_analyst":
        return block_decision(
            "TOOL_NOT_ALLOWED_FOR_AGENT",
            "Only the Data Analyst Agent may call data tools.",
            [
                GuardrailViolation(
                    path="agent",
                    code="TOOL_NOT_ALLOWED_FOR_AGENT",
                    message=f"Agent '{agent}' has no tool access.",
                )
            ],
            metadata={"agent": agent, "tool": tool},
        )
    if not isinstance(tool, str) or tool not in V2_TOOL_ARG_MODELS:
        return block_decision(
            "TOOL_NOT_FOUND",
            "Tool is not registered.",
            [
                GuardrailViolation(
                    path="tool",
                    code="TOOL_NOT_FOUND",
                    message=f"Unknown tool '{tool}'.",
                )
            ],
            metadata={"agent": agent, "tool": tool},
        )
    if tool not in AGENT_TOOL_ALLOWLIST["data_analyst"]:
        return block_decision(
            "TOOL_NOT_ALLOWED_FOR_AGENT",
            "Tool is not allowed for the Data Analyst Agent.",
            [
                GuardrailViolation(
                    path="tool",
                    code="TOOL_NOT_ALLOWED_FOR_AGENT",
                    message=f"Tool '{tool}' is not allowed.",
                )
            ],
            metadata={"agent": agent, "tool": tool},
        )
    model_cls = V2_TOOL_ARG_MODELS[tool]
    try:
        validated = model_cls.model_validate(args)
    except ValidationError as exc:
        violations = [
            GuardrailViolation(
                path=".".join(str(part) for part in error.get("loc", ())) or "args",
                code="TOOL_INVALID_ARGS",
                message=str(error.get("msg", "Invalid argument.")),
            )
            for error in exc.errors()[:10]
        ]
        return repair_decision(
            "TOOL_INVALID_ARGS",
            "Tool arguments failed schema validation.",
            violations,
            metadata={"agent": agent, "tool": tool},
        )
    if tool == "run_sql":
        try:
            validate_sql_policy(validated.sql)  # type: ignore[attr-defined]
        except ToolError as exc:
            return repair_decision(
                exc.code,
                exc.message,
                [
                    GuardrailViolation(
                        path="sql",
                        code=exc.code,
                        message=exc.message,
                        hint=exc.hint,
                    )
                ],
                metadata={
                    "agent": agent,
                    "tool": tool,
                    "retryable": exc.retryable,
                },
            )
    return allow_decision(metadata={"agent": agent, "tool": tool})


def guard_tool_post(ctx: GuardrailContext, payload: Any) -> GuardrailDecision:
    from .evidence import guard_tool_result

    return guard_tool_result(ctx, payload)


def register(engine: GuardrailEngine) -> None:
    engine.register("tool_pre", "tool_pre", guard_tool_pre, security_critical=True)
    engine.register("tool_post", "tool_post", guard_tool_post, security_critical=True)
