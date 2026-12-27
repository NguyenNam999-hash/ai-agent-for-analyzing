"""LangGraph state schema, initial-state builder and bounded reducers."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any, TypedDict

from ..contracts import (
    RunBudgetState,
    RunPlanState,
    RunRequestState,
    RunState,
    RunVersionsState,
)

MAX_ROUTE_HISTORY = 100
MAX_GUARDRAIL_EVENTS = 100
MAX_EVIDENCE_REFS = 200


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def merge_evidence_refs(existing: Any, new: Any) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for item in [*_as_list(existing), *_as_list(new)]:
        text = str(item)
        if text not in seen:
            seen.add(text)
            merged.append(text)
    return merged[-MAX_EVIDENCE_REFS:]


def _append_bounded(existing: Any, new: Any, max_items: int) -> list[Any]:
    combined = [*_as_list(existing), *_as_list(new)]
    return combined[-max_items:]


def append_route_history(existing: Any, new: Any) -> list[dict[str, Any]]:
    return _append_bounded(existing, new, MAX_ROUTE_HISTORY)


def append_guardrail_events(existing: Any, new: Any) -> list[dict[str, Any]]:
    return _append_bounded(existing, new, MAX_GUARDRAIL_EVENTS)


class GraphState(TypedDict, total=False):
    request: dict[str, Any]
    versions: dict[str, Any]
    budget: dict[str, Any]
    plan: dict[str, Any]
    evidence_refs: Annotated[list[str], merge_evidence_refs]
    graph_steps: int
    current_node: str
    analysis: dict[str, Any] | None
    insights: dict[str, Any] | None
    draft_report: dict[str, Any] | None
    quality_review: dict[str, Any] | None
    validator_approved: bool
    validation_violations: list[dict[str, Any]]
    rendered: dict[str, Any] | None
    report_markdown: str | None
    guardrail_events: Annotated[list[dict[str, Any]], append_guardrail_events]
    route_history: Annotated[list[dict[str, Any]], append_route_history]
    final_status: str | None
    error_code: str | None
    error_message: str | None


def _model_dict(value: Any, model_cls: type) -> dict[str, Any]:
    if isinstance(value, model_cls):
        return value.model_dump(mode="json")
    if isinstance(value, Mapping):
        return model_cls.model_validate(dict(value)).model_dump(mode="json")
    return model_cls().model_dump(mode="json")


def initial_state(
    *,
    run_id: str,
    user_id: str,
    mode: str,
    question: str,
    language: str,
    dataset_version: str,
    as_of_date: str,
    versions: Any = None,
    budget: Any = None,
    plan: Any = None,
) -> GraphState:
    request = RunRequestState(
        run_id=run_id,
        user_id=user_id,
        mode=mode,
        question=question,
        language=language,
        dataset_version=dataset_version,
        as_of_date=as_of_date,
    )
    run_state = RunState(
        request=request,
        versions=RunVersionsState.model_validate(versions) if isinstance(versions, Mapping) else (versions or RunVersionsState()),
        budget=RunBudgetState.model_validate(budget) if isinstance(budget, Mapping) else (budget or RunBudgetState()),
        plan=RunPlanState.model_validate(plan) if isinstance(plan, Mapping) else (plan or RunPlanState()),
    )
    return state_from_run_state(run_state)


def state_from_run_state(run_state: RunState) -> GraphState:
    return run_state.model_dump(mode="json")  # type: ignore[return-value]


def state_to_run_state(state: Mapping[str, Any] | RunState) -> RunState:
    if isinstance(state, RunState):
        return state
    return RunState.model_validate(dict(state))
