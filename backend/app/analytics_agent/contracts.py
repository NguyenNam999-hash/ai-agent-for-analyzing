"""Pydantic contracts for tool arguments and the final analytics report."""

from __future__ import annotations

import json
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

GOAL_KEYS = (
    "product_preferences",
    "seasonal_behavior",
    "customer_segmentation",
    "purchase_trends",
    "anomaly_detection",
    "market_basket",
)
GOAL_STATUSES = ("ok", "partial", "insufficient_data", "not_supported", "not_requested")
DEFAULT_FULL_QUESTION = (
    "Analyze purchasing behavior for all six goals using the retail_vn benchmark. "
    "Follow the report contract and state data limitations."
)
CHART_TYPES = ("bar", "line", "pie", "hbar")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Claim(StrictModel):
    evidence_id: str = Field(pattern=r"^ev_\d{4,}$")
    path: str = Field(min_length=1, max_length=300, description="JSON Pointer into evidence payload, e.g. /data/total_revenue_vnd")


class Finding(StrictModel):
    text: str = Field(min_length=1, max_length=500)
    claims: list[Claim] = Field(min_length=1, max_length=12)


class TableSpec(StrictModel):
    evidence_id: str = Field(pattern=r"^ev_\d{4,}$")
    path: str = Field(min_length=1, max_length=300, description="JSON Pointer to an array of objects in evidence data, e.g. /data/categories")
    caption: str = Field(min_length=1, max_length=200)


class ChartSpec(StrictModel):
    type: Literal["bar", "line", "pie", "hbar"]
    title: str = Field(min_length=1, max_length=160)
    evidence_id: str = Field(pattern=r"^ev_\d{4,}$")
    path: str = Field(min_length=1, max_length=300)
    label_field: str | None = Field(default=None, max_length=80)
    value_fields: list[str] | None = Field(default=None, max_length=3)


class GoalReport(StrictModel):
    status: Literal["ok", "partial", "insufficient_data", "not_supported", "not_requested"]
    summary: str = Field(default="", max_length=300)
    findings: list[Finding] = Field(default_factory=list, max_length=20)
    tables: list[TableSpec] = Field(default_factory=list, max_length=2)
    charts: list[ChartSpec] = Field(default_factory=list, max_length=2)
    limitations: list[str] = Field(default_factory=list, max_length=5)


class Goals(StrictModel):
    product_preferences: GoalReport
    seasonal_behavior: GoalReport
    customer_segmentation: GoalReport
    purchase_trends: GoalReport
    anomaly_detection: GoalReport
    market_basket: GoalReport


class ReportDocument(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    mode: Literal["full", "question"]
    language: Literal["en", "vi"]
    dataset_version: str
    as_of_date: str = Field(min_length=10, max_length=10)
    executive_summary: list[Finding] = Field(min_length=1, max_length=8)
    goals: Goals
    methodology_notes: list[str] = Field(default_factory=list, max_length=8)
    limitations: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("limitations", "methodology_notes")
    @classmethod
    def _string_lengths(cls, values: list[str]) -> list[str]:
        for value in values:
            if len(value) > 400:
                raise ValueError("Each note must be at most 400 characters.")
        return values


# --- Tool arguments -------------------------------------------------------


class GetSemanticsArgs(StrictModel):
    section: Literal["scope", "tables", "metrics", "caveats"] | None = None


class DateRangeFields(StrictModel):
    date_from: str | None = Field(
        default=None,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Optional inclusive invoice_date lower bound (YYYY-MM-DD).",
    )
    date_to: str | None = Field(
        default=None,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Optional inclusive invoice_date upper bound (YYYY-MM-DD).",
    )

    @model_validator(mode="after")
    def _validate_date_order(self) -> "DateRangeFields":
        if self.date_from and self.date_to:
            try:
                start = date.fromisoformat(self.date_from)
                end = date.fromisoformat(self.date_to)
            except ValueError as exc:
                raise ValueError("date_from and date_to must be valid YYYY-MM-DD dates.") from exc
            if start > end:
                raise ValueError("date_from must be on or before date_to.")
        return self


class RunSqlArgs(StrictModel):
    sql: str = Field(min_length=1, max_length=20_000, description="One read-only PostgreSQL SELECT statement")
    purpose: str = Field(min_length=1, max_length=200, description="Short audit label for why this query is needed")


class ProductPreferencesArgs(DateRangeFields):
    limit: int = Field(default=10, ge=1, le=20)
    category: str | None = Field(default=None, max_length=40)


class SeasonalProfileArgs(DateRangeFields):
    include_partial_months: bool = False
    include_holiday_comparison: bool = True


class CustomerSegmentsArgs(DateRangeFields):
    inactive_days: int = Field(default=180, ge=1, le=730)
    high_value_percentile: float = Field(default=80, ge=50, le=99)
    regular_min_invoices: int = Field(default=3, ge=2, le=10)


class PurchaseTrendsArgs(DateRangeFields):
    include_partial_months: bool = False


class DetectAnomaliesArgs(DateRangeFields):
    top_n: int = Field(default=10, ge=1, le=20)


class MarketBasketArgs(DateRangeFields):
    min_support: float = Field(default=0.005, ge=0.001, le=0.1)
    min_confidence: float = Field(default=0.2, ge=0.05, le=1.0)
    min_lift: float = Field(default=1.5, ge=1.0, le=20.0)
    top_n: int = Field(default=20, ge=1, le=50)


class FinalizeReportArgs(StrictModel):
    report: ReportDocument

    @field_validator("report", mode="before")
    @classmethod
    def _coerce_json_string_report(cls, value: object) -> object:
        if isinstance(value, str):
            try:
                return json.loads(value)
            except Exception:
                return value
        return value


TOOL_ARG_MODELS: dict[str, type[StrictModel]] = {
    "get_dataset_semantics": GetSemanticsArgs,
    "run_sql": RunSqlArgs,
    "product_preferences": ProductPreferencesArgs,
    "seasonal_profile": SeasonalProfileArgs,
    "customer_segments": CustomerSegmentsArgs,
    "purchase_trends": PurchaseTrendsArgs,
    "detect_anomalies": DetectAnomaliesArgs,
    "market_basket": MarketBasketArgs,
    "finalize_report": FinalizeReportArgs,
}

# --- v2 multi-agent contracts --------------------------------------------


AgentName = Literal[
    "data_analyst",
    "insight_generator",
    "report_generator",
    "quality_checker",
]
GoalKey = Literal[
    "product_preferences",
    "seasonal_behavior",
    "customer_segmentation",
    "purchase_trends",
    "anomaly_detection",
    "market_basket",
]
GoalStatus = Literal["ok", "partial", "insufficient_data", "not_supported", "not_requested"]
RunStage = Literal[
    "queued",
    "input_guard",
    "data_analyst",
    "evidence_gate",
    "insight_generator",
    "insight_guard",
    "report_generator",
    "quality_checker",
    "deterministic_validator",
    "renderer",
    "finalize",
    "policy_refusal",
    "completed",
    "failed",
    "cancelled",
]
RouteNode = Literal[
    "input_guard",
    "policy_refusal",
    "data_analyst",
    "evidence_gate",
    "insight_generator",
    "insight_guard",
    "report_generator",
    "quality_checker",
    "deterministic_validator",
    "renderer",
    "finalize",
    "fail",
]
QualityRoute = Literal["report_generator", "insight_generator", "data_analyst"]
EvidenceId = Annotated[str, Field(pattern=r"^ev_\d{4,}$")]

COMPLETE_ANALYSIS_TOOL = "complete_analysis"
AGENT_TOOL_ALLOWLIST: dict[AgentName, frozenset[str]] = {
    "data_analyst": frozenset(
        {
            "get_dataset_semantics",
            "run_sql",
            "product_preferences",
            "seasonal_profile",
            "customer_segments",
            "purchase_trends",
            "detect_anomalies",
            "market_basket",
            COMPLETE_ANALYSIS_TOOL,
        }
    ),
    "insight_generator": frozenset(),
    "report_generator": frozenset(),
    "quality_checker": frozenset(),
}
REPAIR_ROUTE_ALLOWLIST = frozenset({"report_generator", "insight_generator", "data_analyst"})


class AnalysisGoalStatuses(StrictModel):
    product_preferences: GoalStatus
    seasonal_behavior: GoalStatus
    customer_segmentation: GoalStatus
    purchase_trends: GoalStatus
    anomaly_detection: GoalStatus
    market_basket: GoalStatus


class AnalysisGoalEvidence(StrictModel):
    product_preferences: list[EvidenceId] = Field(default_factory=list, max_length=50)
    seasonal_behavior: list[EvidenceId] = Field(default_factory=list, max_length=50)
    customer_segmentation: list[EvidenceId] = Field(default_factory=list, max_length=50)
    purchase_trends: list[EvidenceId] = Field(default_factory=list, max_length=50)
    anomaly_detection: list[EvidenceId] = Field(default_factory=list, max_length=50)
    market_basket: list[EvidenceId] = Field(default_factory=list, max_length=50)


class AnalysisComplete(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    goal_status: AnalysisGoalStatuses
    goal_evidence: AnalysisGoalEvidence = Field(default_factory=AnalysisGoalEvidence)
    used_evidence_ids: list[EvidenceId] = Field(default_factory=list, max_length=200)
    unavailable_reasons: dict[GoalKey, str] = Field(default_factory=dict, max_length=6)
    followup_requests: list[str] = Field(default_factory=list, max_length=5)

    @field_validator("unavailable_reasons")
    @classmethod
    def _reason_lengths(cls, values: dict[str, str]) -> dict[str, str]:
        for value in values.values():
            if len(value) > 400:
                raise ValueError("Each unavailable reason must be at most 400 characters.")
        return values

    @field_validator("followup_requests")
    @classmethod
    def _followup_lengths(cls, values: list[str]) -> list[str]:
        for value in values:
            if not value.strip() or len(value) > 300:
                raise ValueError("Each followup request must be 1-300 characters.")
        return values


class GoalInsight(GoalReport):
    pass


class InsightGoals(StrictModel):
    product_preferences: GoalInsight
    seasonal_behavior: GoalInsight
    customer_segmentation: GoalInsight
    purchase_trends: GoalInsight
    anomaly_detection: GoalInsight
    market_basket: GoalInsight


class EvidenceRequest(StrictModel):
    goal: GoalKey
    question: str = Field(min_length=1, max_length=300)
    reason: str = Field(min_length=1, max_length=300)


class InsightSet(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    goal_insights: InsightGoals
    executive_summary: list[Finding] = Field(min_length=1, max_length=8)
    methodology_notes: list[str] = Field(default_factory=list, max_length=8)
    limitations: list[str] = Field(default_factory=list, max_length=8)
    needs_more_evidence: list[EvidenceRequest] = Field(default_factory=list, max_length=5)

    @field_validator("limitations", "methodology_notes")
    @classmethod
    def _string_lengths(cls, values: list[str]) -> list[str]:
        for value in values:
            if len(value) > 400:
                raise ValueError("Each note must be at most 400 characters.")
        return values


class QualityIssue(StrictModel):
    id: str = Field(pattern=r"^q_\d{3,}$")
    severity: Literal["minor", "major", "critical"]
    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,63}$")
    goal: GoalKey | None = None
    path: str = Field(default="", max_length=300)
    message: str = Field(min_length=1, max_length=500)
    suggested_route: QualityRoute | None = None

    @model_validator(mode="after")
    def _require_route_for_major(self) -> "QualityIssue":
        if self.severity in ("major", "critical") and self.suggested_route is None:
            raise ValueError("major/critical quality issues require suggested_route")
        return self


class QualityReview(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    verdict: Literal["pass", "revise", "block"]
    score: int = Field(ge=0, le=100)
    summary: str = Field(min_length=1, max_length=1000)
    issues: list[QualityIssue] = Field(default_factory=list, max_length=20)


class RunRequestState(StrictModel):
    run_id: str = Field(min_length=1, max_length=64)
    user_id: str = Field(min_length=1, max_length=64)
    mode: Literal["full", "question"]
    question: str = Field(min_length=1, max_length=2000)
    language: Literal["en", "vi"]
    dataset_version: str = Field(min_length=1, max_length=64)
    as_of_date: str = Field(min_length=10, max_length=10)


class RunVersionsState(StrictModel):
    graph_version: str = "graph-v2"
    agents_version: str = "agents-v2"
    guardrails_version: str = "guardrails-v2"
    prompt_version: str = "prompt-v2"
    tools_version: str = "tools-v1"
    report_schema_version: Literal["1.0"] = "1.0"
    agent_models: dict[str, str] = Field(default_factory=dict)


class RunBudgetState(StrictModel):
    model_turns: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)
    started_at: float | None = Field(default=None, ge=0)
    agent_turn_counts: dict[AgentName, int] = Field(default_factory=dict)
    per_agent_usage: dict[str, dict[str, int | float]] = Field(default_factory=dict)
    repair_count: int = Field(default=0, ge=0)
    schema_retry_count: int = Field(default=0, ge=0)
    followup_count: int = Field(default=0, ge=0)
    policy_violations: int = Field(default=0, ge=0)


class RequestedPeriod(StrictModel):
    date_from: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    date_to: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    requested_from: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    requested_to: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    clamped: bool = False


class RunPlanState(StrictModel):
    goals: list[GoalKey] = Field(default_factory=list, max_length=6)
    focus: str | None = Field(default=None, max_length=2000)
    policy_flags: list[str] = Field(default_factory=list, max_length=20)
    requested_period: RequestedPeriod | None = None


class RouteRecord(StrictModel):
    from_node: RouteNode
    to_node: RouteNode
    reason_code: str = Field(min_length=1, max_length=64)


class RunState(StrictModel):
    request: RunRequestState
    versions: RunVersionsState = Field(default_factory=RunVersionsState)
    budget: RunBudgetState = Field(default_factory=RunBudgetState)
    plan: RunPlanState = Field(default_factory=RunPlanState)
    evidence_refs: list[EvidenceId] = Field(default_factory=list, max_length=200)
    current_node: RunStage = "input_guard"
    analysis: AnalysisComplete | None = None
    insights: InsightSet | None = None
    draft_report: ReportDocument | None = None
    quality_review: QualityReview | None = None
    validator_approved: bool = False
    validation_violations: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    rendered: dict[str, Any] | None = None
    report_markdown: str | None = None
    guardrail_events: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    route_history: list[RouteRecord] = Field(default_factory=list, max_length=100)
    final_status: Literal["completed", "failed", "cancelled"] | None = None
    error_code: str | None = Field(default=None, max_length=64)
    error_message: str | None = Field(default=None, max_length=500)


V2_TOOL_ARG_MODELS: dict[str, type[StrictModel]] = {
    **TOOL_ARG_MODELS,
    COMPLETE_ANALYSIS_TOOL: AnalysisComplete,
}
