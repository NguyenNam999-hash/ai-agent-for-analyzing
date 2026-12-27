"""Model pre-call and post-call guardrails."""

from __future__ import annotations

from typing import Any

from ..contracts import AGENT_TOOL_ALLOWLIST
from ._util import field, tool_names_from
from .engine import GuardrailContext, GuardrailEngine
from .models import (
    GuardrailDecision,
    GuardrailViolation,
    allow_decision,
    block_decision,
    repair_decision,
)
from .patterns import find_cot_artifacts, find_secret_leaks


def guard_model_pre(ctx: GuardrailContext, payload: Any) -> GuardrailDecision:
    agent = field(payload, "agent", None)
    if not isinstance(agent, str) or agent not in AGENT_TOOL_ALLOWLIST:
        return block_decision(
            "MODEL_NOT_ALLOWED",
            "Agent is not allowed to call a model.",
            [GuardrailViolation(path="agent", code="MODEL_NOT_ALLOWED", message="Unknown or disallowed agent.")],
        )
    model_alias = field(payload, "model_alias", None) or field(payload, "model", None)
    if ctx.allowed_model_aliases is not None and model_alias is not None:
        allowed = ctx.allowed_model_aliases.get(agent, frozenset())
        if model_alias not in allowed:
            return block_decision(
                "MODEL_NOT_ALLOWED",
                "Model alias is not allowed for this agent.",
                [
                    GuardrailViolation(
                        path="model_alias",
                        code="MODEL_NOT_ALLOWED",
                        message=f"Model alias '{model_alias}' is not allowed for agent '{agent}'.",
                    )
                ],
            )
    disallowed = [
        name for name in tool_names_from(payload) if name not in AGENT_TOOL_ALLOWLIST[agent]  # type: ignore[index]
    ]
    if disallowed:
        return block_decision(
            "TOOL_NOT_ALLOWED_FOR_AGENT",
            "Agent is not allowed to receive these tools.",
            [
                GuardrailViolation(
                    path="tools",
                    code="TOOL_NOT_ALLOWED_FOR_AGENT",
                    message=f"Tool '{name}' is not allowed for agent '{agent}'.",
                )
                for name in disallowed
            ],
            metadata={"disallowed_tools": disallowed},
        )
    return allow_decision(metadata={"agent": agent})


def guard_model_post(ctx: GuardrailContext, payload: Any) -> GuardrailDecision:
    agent = field(payload, "agent", ctx.agent)
    if not isinstance(agent, str) or agent not in AGENT_TOOL_ALLOWLIST:
        return block_decision(
            "MODEL_NOT_ALLOWED",
            "Agent is not allowed to receive model output.",
            [GuardrailViolation(path="agent", code="MODEL_NOT_ALLOWED", message="Unknown or disallowed agent.")],
        )
    if field(payload, "finish_reason", None) == "length":
        return repair_decision(
            "MODEL_OUTPUT_TRUNCATED",
            "Model output hit the output token limit.",
            [
                GuardrailViolation(
                    path="finish_reason",
                    code="MODEL_OUTPUT_TRUNCATED",
                    message="Model output was truncated (finish_reason=length).",
                    hint="Increase the per-agent output cap or shorten the response contract.",
                )
            ],
            metadata={"agent": agent},
        )
    disallowed = [
        name for name in tool_names_from(payload) if name not in AGENT_TOOL_ALLOWLIST[agent]  # type: ignore[index]
    ]
    if disallowed:
        return repair_decision(
            "TOOL_NOT_ALLOWED_FOR_AGENT",
            "Model returned a tool call outside the agent allowlist.",
            [
                GuardrailViolation(
                    path="tool_calls",
                    code="TOOL_NOT_ALLOWED_FOR_AGENT",
                    message=f"Tool '{name}' is not allowed for agent '{agent}'.",
                    hint="Use only the tools supplied to this agent.",
                )
                for name in disallowed
            ],
            metadata={"disallowed_tools": disallowed},
        )
    content = field(payload, "content", None)
    text = content if isinstance(content, str) else ""
    if find_secret_leaks(text, ctx.secret_values):
        return block_decision(
            "GUARDRAIL_SECRET_LEAK_BLOCKED",
            "Model output contains secret-like content.",
            [
                GuardrailViolation(
                    path="content",
                    code="GUARDRAIL_SECRET_LEAK_BLOCKED",
                    message="Secret or credential-like token detected in model output.",
                )
            ],
            metadata={"agent": agent},
        )
    if find_cot_artifacts(text):
        return repair_decision(
            "GUARDRAIL_MODEL_OUTPUT_BLOCKED",
            "Model output contains chain-of-thought/meta-reasoning artifacts.",
            [
                GuardrailViolation(
                    path="content",
                    code="GUARDRAIL_MODEL_OUTPUT_BLOCKED",
                    message="Reasoning artifact detected in model output.",
                    hint="Return only the requested structured output/tool calls, without reasoning text.",
                )
            ],
            metadata={"agent": agent},
        )
    return allow_decision(metadata={"agent": agent})


def register(engine: GuardrailEngine) -> None:
    engine.register("model_pre", "model_pre", guard_model_pre, security_critical=True)
    engine.register("model_post", "model_post", guard_model_post, security_critical=True)
