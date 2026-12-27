"""LangGraph StateGraph builder for the v2 multi-agent workflow."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from langgraph.graph import END, START, StateGraph

from ..guardrails.graph import ROUTE_ALLOWLIST
from .nodes import (
    NodeDeps,
    make_data_analyst_node,
    make_evidence_gate_node,
    make_finalize_node,
    make_input_guard_node,
    make_insight_generator_node,
    make_policy_refusal_node,
    make_quality_checker_node,
    make_renderer_node,
    make_report_generator_node,
    make_validator_node,
)
from .routing import routers_with_limits
from .state import GraphState

ORCHESTRATOR_LEGACY = "legacy_loop"
ORCHESTRATOR_V2 = "langgraph_multi_agent"
DEFAULT_RECURSION_LIMIT = 60


def resolve_orchestrator(settings: Any | None) -> str:
    if settings is None:
        return ORCHESTRATOR_V2
    if isinstance(settings, Mapping):
        mode = settings.get("agent_orchestrator")
    else:
        mode = getattr(settings, "agent_orchestrator", None)
    if not mode:
        return ORCHESTRATOR_V2
    if mode not in (ORCHESTRATOR_LEGACY, ORCHESTRATOR_V2):
        raise ValueError(f"Unknown AGENT_ORCHESTRATOR value: {mode!r}")
    return str(mode)


def _fail_node(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "final_status": "failed",
        "current_node": "failed",
        "error_code": state.get("error_code") or "RUN_FAILED",
        "error_message": state.get("error_message") or "Run terminated by deterministic graph policy.",
    }


def build_graph(
    deps: NodeDeps,
    *,
    checkpointer: Any = None,
    recursion_limit: int = DEFAULT_RECURSION_LIMIT,
) -> Any:
    builder = StateGraph(GraphState)
    nodes = {
        "input_guard": make_input_guard_node(deps),
        "policy_refusal": make_policy_refusal_node(deps),
        "data_analyst": make_data_analyst_node(deps),
        "evidence_gate": make_evidence_gate_node(deps),
        "insight_generator": make_insight_generator_node(deps),
        "report_generator": make_report_generator_node(deps),
        "quality_checker": make_quality_checker_node(deps),
        "deterministic_validator": make_validator_node(deps),
        "renderer": make_renderer_node(deps),
        "finalize": make_finalize_node(deps),
        "fail": _fail_node,
    }
    for name, node in nodes.items():
        builder.add_node(name, node)

    builder.add_edge(START, "input_guard")
    routers = routers_with_limits(getattr(deps.runtime.hooks, "limits", None))
    for source, router in routers.items():
        allowed_targets = ROUTE_ALLOWLIST.get(source, frozenset())
        mapping = {
            target: target
            for target in allowed_targets
            if target in nodes
        }
        builder.add_conditional_edges(source, router, mapping)
    builder.add_edge("finalize", END)
    builder.add_edge("fail", END)

    compiled = builder.compile(checkpointer=checkpointer)
    config: dict[str, Any] = {"recursion_limit": recursion_limit}
    tracer = getattr(deps.runtime.hooks, "tracer", None)
    callbacks: list[Any] = []
    if tracer is not None and hasattr(tracer, "graph_callbacks"):
        try:
            callbacks = list(tracer.graph_callbacks())
        except Exception:
            callbacks = []
    if callbacks:
        config["callbacks"] = callbacks
    if hasattr(compiled, "with_config"):
        compiled = compiled.with_config(config)
    return compiled
