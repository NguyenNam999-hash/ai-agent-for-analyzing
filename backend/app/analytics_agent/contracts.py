"""Pydantic contracts for tool arguments and the final analytics report."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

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


class RunSqlArgs(StrictModel):
    sql: str = Field(min_length=1, max_length=20_000, description="One read-only PostgreSQL SELECT statement")
    purpose: str = Field(min_length=1, max_length=200, description="Short audit label for why this query is needed")


class ProductPreferencesArgs(StrictModel):
    limit: int = Field(default=10, ge=1, le=20)
    category: str | None = Field(default=None, max_length=40)


class SeasonalProfileArgs(StrictModel):
    include_partial_months: bool = False
    include_holiday_comparison: bool = True


class CustomerSegmentsArgs(StrictModel):
    inactive_days: int = Field(default=180, ge=1, le=730)
    high_value_percentile: float = Field(default=80, ge=50, le=99)
    regular_min_invoices: int = Field(default=3, ge=2, le=10)


class PurchaseTrendsArgs(StrictModel):
    include_partial_months: bool = False


class DetectAnomaliesArgs(StrictModel):
    top_n: int = Field(default=10, ge=1, le=20)


class MarketBasketArgs(StrictModel):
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
