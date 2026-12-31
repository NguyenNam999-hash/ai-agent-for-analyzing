"""OpenAI-compatible tool schemas generated from Pydantic argument models."""

from __future__ import annotations

from .contracts import COMPLETE_ANALYSIS_TOOL, TOOL_ARG_MODELS, V2_TOOL_ARG_MODELS

TOOL_ORDER = (
    "get_dataset_semantics",
    "run_sql",
    "product_preferences",
    "seasonal_profile",
    "customer_segments",
    "purchase_trends",
    "detect_anomalies",
    "market_basket",
    "finalize_report",
)

TOOL_DESCRIPTIONS = {
    "get_dataset_semantics": (
        "Return dataset version, scope, table grain, metric definitions and benchmark caveats. "
        "Call this if metric definitions or supported fields are unclear."
    ),
    "run_sql": (
        "Execute exactly ONE read-only PostgreSQL SELECT (including WITH ... SELECT) over the retail_vn schema. "
        "Use for follow-up questions not covered by curated tools. Returns at most 200 rows as columns + positional rows. "
        "Writes, multiple statements, other schemas, locking clauses and dangerous functions are rejected. "
        "PII/row-level identifiers are rejected: customer_id/PII columns may only appear inside count(...), "
        "SELECT * over sensitive relations is rejected, and JSON/array row-packing functions are rejected; "
        "app/auth/user/account/role data is outside allowed relations and rejected. "
        "Return aggregate analytics only. Prefer curated tools for the six core goals."
    ),
    "product_preferences": (
        "Curated clean-sales ranking: top products by revenue, units and invoice count; category revenue shares; "
        "single-invoice outlier caveats. Use for product preferences."
    ),
    "seasonal_profile": (
        "Curated seasonality profile: monthly revenue/invoices/active customers (complete months flagged), ranked months, "
        "weekday and hour profiles, and Tet/public-holiday calendar-day comparisons. Use for seasonal behavior."
    ),
    "customer_segments": (
        "Curated RFM-style segmentation of identified customers into high_value, regular, occasional and inactive. "
        "Returns counts, revenue, shares, average recency/frequency, thresholds and guest-exclusion caveat. "
        "Use for customer segmentation."
    ),
    "purchase_trends": (
        "Curated monthly revenue/invoice/AOV trends for complete months, MoM, Jan-Nov YoY like-for-like comparison, "
        "Dec comparison and last-3-vs-prior-3 seasonal diagnostic. Use for purchase trends."
    ),
    "detect_anomalies": (
        "Curated anomaly review: operational flags from all invoice lines plus statistical candidates for large orders, "
        "SKU-quantity outliers, SKU price deviations and 7-day customer frequency bursts. Candidates are not fraud labels. "
        "Use for anomaly detection."
    ),
    "market_basket": (
        "Curated market-basket pair rules from precomputed clean-basket statistics: top pairs and directed rules with "
        "support, confidence and lift. Use for market basket analysis."
    ),
    "finalize_report": (
        "Submit the final structured ReportDocument. Call this ALONE in its turn, after all analysis tools. "
        "The validator checks schema, six goal keys, evidence references and numeric grounding. "
        "If rejected, fix the listed violations and call finalize_report again."
    ),
}


V2_DATA_ANALYST_TOOL_ORDER = (
    "get_dataset_semantics",
    "run_sql",
    "product_preferences",
    "seasonal_profile",
    "customer_segments",
    "purchase_trends",
    "detect_anomalies",
    "market_basket",
    COMPLETE_ANALYSIS_TOOL,
)

COMPLETE_ANALYSIS_DESCRIPTION = (
    "Submit AnalysisComplete and finish the Data Analyst stage. Call this ALONE in its turn, "
    "after all data tools. Include all six goal statuses and successful evidence ids per goal; "
    "the graph routes to insight generation or bounded follow-up."
)


def build_tool_schemas() -> list[dict]:
    tools: list[dict] = []
    for name in TOOL_ORDER:
        model = TOOL_ARG_MODELS[name]
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": TOOL_DESCRIPTIONS[name],
                    "parameters": model.model_json_schema(),
                },
            }
        )
    return tools


def build_data_analyst_tool_schemas() -> list[dict]:
    tools: list[dict] = []
    for name in V2_DATA_ANALYST_TOOL_ORDER:
        model = V2_TOOL_ARG_MODELS[name]
        description = (
            COMPLETE_ANALYSIS_DESCRIPTION
            if name == COMPLETE_ANALYSIS_TOOL
            else TOOL_DESCRIPTIONS[name]
        )
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": model.model_json_schema(),
                },
            }
        )
    return tools
