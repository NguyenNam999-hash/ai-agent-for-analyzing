"""Curated deterministic analytics tools for the six benchmark goals."""

from __future__ import annotations

import calendar
import math
from datetime import date, timedelta
from typing import Any

from .contracts import (
    CustomerSegmentsArgs,
    DetectAnomaliesArgs,
    GetSemanticsArgs,
    MarketBasketArgs,
    ProductPreferencesArgs,
    PurchaseTrendsArgs,
    SeasonalProfileArgs,
)
from .errors import ToolError
from .sql_executor import SqlExecutor

DAY_NAMES = {1: "Monday", 2: "Tuesday", 3: "Wednesday", 4: "Thursday", 5: "Friday", 6: "Saturday", 7: "Sunday"}
CATEGORY_DEFINITIONS = {
    "kitchen_dining": "Kitchen & dining",
    "other_giftware": "Other giftware",
    "home_decor_storage": "Home decor & storage",
    "stationery_party": "Stationery & party",
    "bags_accessories": "Bags & accessories",
    "lighting_candles": "Lighting & candles",
    "textiles": "Textiles",
    "garden_outdoor": "Garden & outdoor",
    "toys_kids": "Toys & kids",
    "bath_beauty": "Bath & beauty",
    "pet_supplies": "Pet supplies",
}


def _month_bounds(month_start: str | date) -> tuple[date, date]:
    if isinstance(month_start, str):
        month_start = date.fromisoformat(month_start[:10])
    first = date(month_start.year, month_start.month, 1)
    last_day = calendar.monthrange(first.year, first.month)[1]
    return first, date(first.year, first.month, last_day)


def _quarter_bounds(year: int, quarter: int) -> tuple[date, date]:
    start_month = 3 * (quarter - 1) + 1
    end_month = start_month + 2
    last_day = calendar.monthrange(year, end_month)[1]
    return date(year, start_month, 1), date(year, end_month, last_day)


def _percentile_cont(values: list[int | float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return float(ordered[lower])
    weight = position - lower
    return float(ordered[lower]) * (1 - weight) + float(ordered[upper]) * weight


class AnalyticsTools:
    def __init__(self, executor: SqlExecutor, dataset_version: str) -> None:
        self.executor = executor
        self.dataset_version = dataset_version
        self._metadata: dict[str, Any] | None = None
        self._bounds: tuple[str, str] | None = None

    # --- shared helpers -------------------------------------------------
    def metadata(self) -> dict[str, Any]:
        if self._metadata is None:
            rows = self.executor.query(
                """
                SELECT dataset_version, source_sha256, schema_version, clean_sales_rows,
                       clean_invoice_count, clean_revenue_vnd
                FROM retail_vn.dataset_metadata
                WHERE dataset_version = %(version)s
                """,
                {"version": self.dataset_version},
                internal=True,
            ).rows
            if not rows:
                raise ToolError(
                    "DATASET_VERSION_MISMATCH",
                    "Dataset metadata does not match the configured version.",
                )
            self._metadata = rows[0]
        return self._metadata

    def bounds(self) -> tuple[str, str]:
        if self._bounds is None:
            rows = self.executor.query(
                "SELECT min(invoice_date) AS date_from, max(invoice_date) AS date_to FROM retail_vn.v_sales_lines",
                internal=True,
            ).rows
            self._bounds = (str(rows[0]["date_from"]), str(rows[0]["date_to"]))
        return self._bounds

    def scope(self) -> dict[str, Any]:
        date_from, date_to = self.bounds()
        return {
            "dataset_version": self.dataset_version,
            "date_from": date_from,
            "date_to": date_to,
            "as_of_date": "2022-12-10",
            "grain": "one row per clean sale line (retail_vn.v_sales_lines)",
            "currency": "VND",
        }

    def _resolve_period(
        self, date_from: str | None = None, date_to: str | None = None
    ) -> tuple[date, date, bool]:
        full_from, full_to = self.bounds()
        dataset_from = date.fromisoformat(full_from)
        dataset_to = date.fromisoformat(full_to)
        requested_from = date.fromisoformat(date_from) if date_from else dataset_from
        requested_to = date.fromisoformat(date_to) if date_to else dataset_to
        if requested_from > requested_to:
            raise ToolError("TOOL_INVALID_ARGS", "date_from must be on or before date_to.")
        if requested_to < dataset_from or requested_from > dataset_to:
            raise ToolError(
                "DATE_RANGE_OUT_OF_SCOPE",
                f"The dataset only covers {full_from} to {full_to}; requested period has no data.",
            )
        effective_from = max(requested_from, dataset_from)
        effective_to = min(requested_to, dataset_to)
        clamped = effective_from != requested_from or effective_to != requested_to
        return effective_from, effective_to, clamped

    def _scope_for(
        self, effective_from: date, effective_to: date, clamped: bool = False
    ) -> dict[str, Any]:
        base = self.scope()
        full_from, full_to = self.bounds()
        if effective_from.isoformat() == full_from and effective_to.isoformat() == full_to and not clamped:
            return base
        base["date_from"] = effective_from.isoformat()
        base["date_to"] = effective_to.isoformat()
        if clamped:
            base["period_clamped"] = True
        return base

    def _is_filtered_period(self, effective_from: date, effective_to: date) -> bool:
        full_from, full_to = self.bounds()
        return effective_from.isoformat() != full_from or effective_to.isoformat() != full_to

    @staticmethod
    def _period_params(effective_from: date, effective_to: date) -> dict[str, str]:
        return {
            "period_from": effective_from.isoformat(),
            "period_to": effective_to.isoformat(),
        }

    # --- semantics ------------------------------------------------------
    def get_dataset_semantics(self, args: GetSemanticsArgs) -> dict[str, Any]:
        meta = self.metadata()
        date_from, date_to = self.bounds()
        scope = {
            "dataset_version": self.dataset_version,
            "date_from": date_from,
            "date_to": date_to,
            "as_of_date": "2022-12-10",
            "clean_sales_rows": meta["clean_sales_rows"],
            "clean_invoice_count": meta["clean_invoice_count"],
            "clean_revenue_vnd": meta["clean_revenue_vnd"],
            "guest_clean_lines": 226882,
            "identified_clean_customers": 5852,
            "source_note": "Synthetic benchmark derived from UCI Online Retail II (UK giftware wholesaler); not real Vietnamese consumer data.",
        }
        tables = {
            "v_sales_lines": "Clean physical-product sales: excludes non-products, cancellations, returns, non-positive prices.",
            "v_invoice_sales_summary": "One row per clean invoice with line count, total quantity, total VND.",
            "fact_invoice_lines": "All canonical invoice lines including cancellations, returns, zero/negative prices and non-product codes.",
            "dim_products": "Product description, category, non-product and seasonal flags.",
            "dim_customers": "Synthetic province/region assignment for identified customers.",
            "dim_calendar": "Date parts, ISO weekday, weekend, Vietnamese public holiday and Tet-period flags.",
            "basket_item_stats": "Precomputed invoice counts per product in clean baskets.",
            "basket_pair_stats": "Precomputed co-invoice counts for product pairs (pairs with invoice_count >= 10).",
            "dataset_metadata": "Dataset version and clean-sales summary.",
        }
        metrics = {
            "revenue_vnd": "sum(line_amount_vnd) on v_sales_lines",
            "units": "sum(quantity) on v_sales_lines",
            "invoice_count": "count(distinct invoice_id)",
            "complete_month": "month fully inside date_from..date_to; excludes partial 2022-12",
            "seasonal_weekday": "ISO day_of_week 1=Monday..7=Sunday over all clean lines",
            "tet_period": "7 days before through 7 days after Tet day; 30 calendar days in 2021-2022",
            "customer_recency_days": "as_of_date 2022-12-10 minus max(invoice_date)",
            "customer_frequency": "count(distinct invoice_id) per identified customer",
            "customer_monetary_vnd": "sum(line_amount_vnd) per identified customer",
            "segments": "inactive if recency > inactive_days; high_value if active and monetary >= percentile among active; regular if active, non-high and frequency >= regular_min_invoices; occasional otherwise",
            "order_value_outlier": "ln(invoice_total) > Q3 + 3*(Q3-Q1)",
            "sku_quantity_outlier": "quantity > SKU Q3 + 3*(SKU Q3-Q1) for SKUs with >=20 clean lines",
            "price_deviation": "abs(unit_price - SKU median)/SKU median >= 0.5 for SKUs with >=20 clean lines",
            "basket_support": "invoice_count(pair) / clean_invoice_count",
            "basket_confidence_A_to_B": "invoice_count(pair) / invoice_count(A)",
            "basket_lift_A_to_B": "(invoice_count(pair) * N) / (invoice_count(A) * invoice_count(B))",
        }
        caveats = [
            "The dataset is a synthetic benchmark derived from UK Online Retail II; do not present it as real Vietnamese consumer behavior.",
            "Clean sales exclude cancellations, returns, zero/negative prices and non-product codes; use fact_invoice_lines for operational flags.",
            "Monetary values are nominal VND; there is no cost, margin, promotion or demographic data.",
            "Tet/holiday flags label the calendar but source seasonality peaks in November-December; Tet-window per-day activity is lower in this benchmark.",
            "Guest clean lines (226,882) have no customer_id and cannot be assigned to customer segments.",
        ]
        result: dict[str, Any] = {
            "dataset_version": self.dataset_version,
            "source_note": scope["source_note"],
        }
        section = args.section
        if section in (None, "scope"):
            result["scope"] = scope
        if section in (None, "tables"):
            result["tables"] = tables
        if section in (None, "metrics"):
            result["metrics"] = metrics
        if section in (None, "caveats"):
            result["caveats"] = caveats
        return result

    # --- goal 1: product preferences ------------------------------------
    def product_preferences(self, args: ProductPreferencesArgs) -> dict[str, Any]:
        effective_from, effective_to, clamped = self._resolve_period(args.date_from, args.date_to)
        period_params = self._period_params(effective_from, effective_to)
        period_filter = (
            "WHERE f.invoice_date >= %(period_from)s::date "
            "AND f.invoice_date <= %(period_to)s::date"
        )
        products = self.executor.query(
            f"""
            SELECT f.stock_code, p.description, p.product_category, p.product_category_vi,
                   sum(f.line_amount_vnd)::bigint AS revenue_vnd,
                   sum(f.quantity)::bigint AS units,
                   count(DISTINCT f.invoice_id)::int AS invoice_count
            FROM retail_vn.v_sales_lines f
            JOIN retail_vn.dim_products p USING (stock_code)
            {period_filter}
            GROUP BY f.stock_code, p.description, p.product_category, p.product_category_vi
            """,
            period_params,
            internal=True,
            row_cap=20_000,
        ).rows
        categories_rows = self.executor.query(
            """
            SELECT product_category, product_category_vi,
                   sum(line_amount_vnd)::bigint AS revenue_vnd,
                   sum(quantity)::bigint AS units,
                   count(DISTINCT invoice_id)::int AS invoice_count
            FROM retail_vn.v_sales_lines
            WHERE invoice_date >= %(period_from)s::date
              AND invoice_date <= %(period_to)s::date
            GROUP BY product_category, product_category_vi
            ORDER BY revenue_vnd DESC, product_category
            """,
            period_params,
            internal=True,
        ).rows

        category_set = {c["product_category"] for c in categories_rows}
        if args.category is not None and args.category not in category_set:
            raise ToolError(
                "TOOL_INVALID_ARGS",
                f"Unknown product category '{args.category}'.",
                hint="Use a category slug from product_preferences or get_dataset_semantics.",
            )

        totals_row = self.executor.query(
            """
            SELECT coalesce(sum(line_amount_vnd), 0)::bigint AS revenue_vnd,
                   count(DISTINCT invoice_id)::int AS invoice_count,
                   coalesce(sum(quantity), 0)::bigint AS units
            FROM retail_vn.v_sales_lines
            WHERE invoice_date >= %(period_from)s::date
              AND invoice_date <= %(period_to)s::date
            """,
            period_params,
            internal=True,
        ).rows[0]
        total_revenue = int(totals_row["revenue_vnd"])
        total_invoices = int(totals_row["invoice_count"])
        total_units = int(totals_row["units"])
        for row in products:
            row["revenue_vnd"] = int(row["revenue_vnd"])
            row["units"] = int(row["units"])
            row["invoice_count"] = int(row["invoice_count"])
            row["avg_unit_price_vnd"] = round(row["revenue_vnd"] / row["units"], 2) if row["units"] else 0
            row["invoice_share_pct"] = round(row["invoice_count"] / total_invoices * 100, 2) if total_invoices else 0

        categories = []
        for row in categories_rows:
            row["revenue_vnd"] = int(row["revenue_vnd"])
            row["units"] = int(row["units"])
            row["invoice_count"] = int(row["invoice_count"])
            row["revenue_share_pct"] = round(row["revenue_vnd"] / total_revenue * 100, 2) if total_revenue else 0
            categories.append(row)

        filtered = products
        if args.category is not None:
            filtered = [row for row in products if row["product_category"] == args.category]

        def _view(rows: list[dict[str, Any]], sort_key) -> list[dict[str, Any]]:
            ordered = sorted(rows, key=sort_key)[: args.limit]
            return [
                {
                    "stock_code": row["stock_code"],
                    "description": row["description"],
                    "product_category": row["product_category"],
                    "product_category_vi": row["product_category_vi"],
                    "revenue_vnd": row["revenue_vnd"],
                    "units": row["units"],
                    "invoice_count": row["invoice_count"],
                    "invoice_share_pct": row["invoice_share_pct"],
                    "avg_unit_price_vnd": row["avg_unit_price_vnd"],
                }
                for row in ordered
            ]

        top_by_revenue = _view(
            filtered, lambda r: (-r["revenue_vnd"], -r["units"], r["stock_code"])
        )
        top_by_units = _view(
            filtered, lambda r: (-r["units"], -r["revenue_vnd"], r["stock_code"])
        )
        top_by_invoice = _view(
            filtered, lambda r: (-r["invoice_count"], -r["revenue_vnd"], r["stock_code"])
        )

        ranked_rev = sorted(products, key=lambda r: (-r["revenue_vnd"], r["stock_code"]))
        top10_revenue = sum(row["revenue_vnd"] for row in ranked_rev[:10])
        single_invoice_revenue = sum(
            row["revenue_vnd"] for row in products if row["invoice_count"] == 1
        )
        concentration = {
            "top10_revenue_share_pct": round(top10_revenue / total_revenue * 100, 2) if total_revenue else 0,
            "single_invoice_product_revenue_share_pct": round(
                single_invoice_revenue / total_revenue * 100, 2
            )
            if total_revenue
            else 0,
        }
        caveats = [
            "Revenue rankings can be dominated by wholesale or single-invoice outliers; compare revenue, units and invoice presence.",
        ]
        single_invoice_top = [row for row in top_by_revenue if row["invoice_count"] == 1]
        if single_invoice_top:
            names = ", ".join(row["stock_code"] for row in single_invoice_top[:3])
            caveats.append(
                f"Top revenue product(s) {names} come from a single invoice; inspect invoice count before calling them broad preferences."
            )
        else:
            caveats.append(
                "Some products may derive much of their revenue from one invoice; check invoice_count."
            )
        return {
            "scope": self._scope_for(effective_from, effective_to, clamped),
            "totals": {
                "revenue_vnd": total_revenue,
                "units": total_units,
                "invoice_count": total_invoices,
                "product_count": len(products),
            },
            "filters": {
                "category": args.category,
                "limit": args.limit,
                **(
                    {
                        "date_from": effective_from.isoformat(),
                        "date_to": effective_to.isoformat(),
                    }
                    if self._is_filtered_period(effective_from, effective_to)
                    else {}
                ),
            },
            "top_by_revenue": top_by_revenue,
            "top_by_units": top_by_units,
            "top_by_invoice_count": top_by_invoice,
            "categories": categories,
            "concentration": concentration,
            "caveats": caveats,
        }

    # --- goal 2: seasonal behavior --------------------------------------
    def seasonal_profile(self, args: SeasonalProfileArgs) -> dict[str, Any]:
        effective_from, effective_to, clamped = self._resolve_period(args.date_from, args.date_to)
        period_params = self._period_params(effective_from, effective_to)
        first_date, last_date = effective_from, effective_to
        monthly_rows = self.executor.query(
            """
            SELECT date_trunc('month', invoice_date)::date AS month_start,
                   extract(year FROM invoice_date)::int AS year,
                   extract(month FROM invoice_date)::int AS month,
                   sum(line_amount_vnd)::bigint AS revenue_vnd,
                   count(DISTINCT invoice_id)::int AS invoice_count,
                   count(DISTINCT customer_id)::int AS active_customers
            FROM retail_vn.v_sales_lines
            WHERE invoice_date >= %(period_from)s::date
              AND invoice_date <= %(period_to)s::date
            GROUP BY 1, 2, 3
            ORDER BY 1
            """,
            period_params,
            internal=True,
        ).rows

        months: list[dict[str, Any]] = []
        for row in monthly_rows:
            row["month_start"] = str(row["month_start"])
            row["revenue_vnd"] = int(row["revenue_vnd"])
            row["invoice_count"] = int(row["invoice_count"])
            row["active_customers"] = int(row["active_customers"])
            month_start, month_end = _month_bounds(row["month_start"])
            row["is_complete_month"] = month_start >= first_date and month_end <= last_date
            row["avg_order_value_vnd"] = (
                round(row["revenue_vnd"] / row["invoice_count"], 2) if row["invoice_count"] else 0
            )
            months.append(row)

        complete_months = [row for row in months if row["is_complete_month"]]
        ranked = sorted(complete_months, key=lambda r: (-r["revenue_vnd"], r["month_start"]))
        peak = dict(ranked[0]) if ranked else None
        trough = dict(min(complete_months, key=lambda r: (r["revenue_vnd"], r["month_start"]))) if complete_months else None
        ranked_output = [
            {
                "month_start": row["month_start"],
                "year": row["year"],
                "month": row["month"],
                "revenue_vnd": row["revenue_vnd"],
                "invoice_count": row["invoice_count"],
                "avg_order_value_vnd": row["avg_order_value_vnd"],
                "is_peak": index == 0,
            }
            for index, row in enumerate(ranked)
        ]
        if peak:
            peak["is_peak"] = True
        if trough:
            trough["is_peak"] = False

        quarter_rows = self.executor.query(
            """
            SELECT extract(year FROM invoice_date)::int AS year,
                   extract(quarter FROM invoice_date)::int AS quarter,
                   sum(line_amount_vnd)::bigint AS revenue_vnd,
                   count(DISTINCT invoice_id)::int AS invoice_count
            FROM retail_vn.v_sales_lines
            WHERE invoice_date >= %(period_from)s::date
              AND invoice_date <= %(period_to)s::date
            GROUP BY 1, 2
            ORDER BY 1, 2
            """,
            period_params,
            internal=True,
        ).rows
        quarters: list[dict[str, Any]] = []
        for row in quarter_rows:
            start, end = _quarter_bounds(int(row["year"]), int(row["quarter"]))
            quarters.append(
                {
                    "year": int(row["year"]),
                    "quarter": int(row["quarter"]),
                    "revenue_vnd": int(row["revenue_vnd"]),
                    "invoice_count": int(row["invoice_count"]),
                    "partial_period": start < first_date or end > last_date,
                }
            )

        weekday_rows = self.executor.query(
            """
            SELECT day_of_week::int AS day_of_week,
                   sum(line_amount_vnd)::bigint AS revenue_vnd,
                   count(DISTINCT invoice_id)::int AS invoice_count
            FROM retail_vn.v_sales_lines
            WHERE invoice_date >= %(period_from)s::date
              AND invoice_date <= %(period_to)s::date
            GROUP BY 1
            ORDER BY 1
            """,
            period_params,
            internal=True,
        ).rows
        weekday_map = {int(r["day_of_week"]): r for r in weekday_rows}
        total_weekday_revenue = sum(int(r["revenue_vnd"]) for r in weekday_rows)
        weekdays: list[dict[str, Any]] = []
        for dow in range(1, 8):
            row = weekday_map.get(dow)
            revenue = int(row["revenue_vnd"]) if row else 0
            invoices = int(row["invoice_count"]) if row else 0
            weekdays.append(
                {
                    "day_of_week": dow,
                    "day_name": DAY_NAMES[dow],
                    "revenue_vnd": revenue,
                    "invoice_count": invoices,
                    "revenue_share_pct": round(revenue / total_weekday_revenue * 100, 2)
                    if total_weekday_revenue
                    else 0,
                }
            )
        peak_weekday = max(weekdays, key=lambda r: (r["revenue_vnd"], -r["day_of_week"]))
        trough_weekday = min(weekdays, key=lambda r: (r["revenue_vnd"], r["day_of_week"]))

        hour_rows = self.executor.query(
            """
            SELECT extract(hour FROM invoice_ts)::int AS hour,
                   sum(line_amount_vnd)::bigint AS revenue_vnd,
                   count(DISTINCT invoice_id)::int AS invoice_count
            FROM retail_vn.v_sales_lines
            WHERE invoice_date >= %(period_from)s::date
              AND invoice_date <= %(period_to)s::date
            GROUP BY 1
            ORDER BY 1
            """,
            period_params,
            internal=True,
        ).rows
        total_hour_revenue = sum(int(r["revenue_vnd"]) for r in hour_rows)
        hour_map = {int(r["hour"]): r for r in hour_rows}
        hours: list[dict[str, Any]] = []
        for hour in range(24):
            row = hour_map.get(hour)
            revenue = int(row["revenue_vnd"]) if row else 0
            invoices = int(row["invoice_count"]) if row else 0
            hours.append(
                {
                    "hour": hour,
                    "revenue_vnd": revenue,
                    "invoice_count": invoices,
                    "revenue_share_pct": round(revenue / total_hour_revenue * 100, 2)
                    if total_hour_revenue
                    else 0,
                }
            )
        peak_hour = max(hours, key=lambda r: (r["revenue_vnd"], -r["hour"]))

        result: dict[str, Any] = {
            "scope": self._scope_for(effective_from, effective_to, clamped),
            "months": months if args.include_partial_months else complete_months,
            "complete_month_count": len(complete_months),
            "ranked_complete_months": ranked_output,
            "peak_month": peak,
            "trough_complete_month": trough,
            "quarters": quarters,
            "weekdays": weekdays,
            "peak_weekday": peak_weekday,
            "trough_weekday": trough_weekday,
            "hours": hours,
            "peak_hour": peak_hour,
            "parameters": {
                "include_partial_months": args.include_partial_months,
                "include_holiday_comparison": args.include_holiday_comparison,
                **(
                    {
                        "date_from": effective_from.isoformat(),
                        "date_to": effective_to.isoformat(),
                    }
                    if self._is_filtered_period(effective_from, effective_to)
                    else {}
                ),
            },
            "caveats": [
                "Complete-month rankings exclude the partial month 2022-12; day-of-week and hour profiles use all clean lines.",
                "Holiday comparisons use calendar-day denominators across 2021-2022.",
                "Tet/holiday patterns are benchmark artifacts inherited from the source; they are not evidence about real Vietnamese consumer behavior.",
            ],
        }

        if args.include_holiday_comparison:
            holiday_start = max(effective_from, date(2021, 1, 1))
            holiday_end = min(effective_to, date(2022, 12, 31))
            if holiday_start <= holiday_end:
                holiday_rows = self.executor.query(
                    """
                    WITH cal AS (
                        SELECT calendar_date, is_tet_period, is_vn_public_holiday
                        FROM retail_vn.dim_calendar
                        WHERE calendar_date >= %(holiday_from)s::date
                          AND calendar_date <= %(holiday_to)s::date
                    ),
                    daily AS (
                        SELECT invoice_date,
                               sum(line_amount_vnd)::bigint AS revenue_vnd,
                               count(DISTINCT invoice_id)::int AS invoice_count
                        FROM retail_vn.v_sales_lines
                        WHERE invoice_date >= %(holiday_from)s::date
                          AND invoice_date <= %(holiday_to)s::date
                        GROUP BY invoice_date
                    ),
                    joined AS (
                        SELECT c.calendar_date, c.is_tet_period, c.is_vn_public_holiday,
                               coalesce(d.revenue_vnd, 0) AS revenue_vnd,
                               coalesce(d.invoice_count, 0) AS invoice_count
                        FROM cal c LEFT JOIN daily d ON d.invoice_date = c.calendar_date
                    )
                    SELECT 'tet' AS kind,
                           CASE WHEN is_tet_period THEN 'window' ELSE 'outside' END AS bucket,
                           count(*)::int AS days,
                           sum(revenue_vnd)::bigint AS revenue_vnd,
                           sum(invoice_count)::bigint AS invoice_count
                    FROM joined GROUP BY 2
                    UNION ALL
                    SELECT 'public_holiday' AS kind,
                           CASE WHEN is_vn_public_holiday THEN 'holiday' ELSE 'non_holiday' END AS bucket,
                           count(*)::int AS days,
                           sum(revenue_vnd)::bigint AS revenue_vnd,
                           sum(invoice_count)::bigint AS invoice_count
                    FROM joined GROUP BY 2
                    """,
                    {
                        **period_params,
                        "holiday_from": holiday_start.isoformat(),
                        "holiday_to": holiday_end.isoformat(),
                    },
                    internal=True,
                ).rows
            else:
                holiday_rows = []

            def _bucket(kind: str, bucket: str, label: str) -> dict[str, Any]:
                row = next((r for r in holiday_rows if r["kind"] == kind and r["bucket"] == bucket), None)
                days = int(row["days"]) if row else 0
                revenue = int(row["revenue_vnd"]) if row else 0
                invoices = int(row["invoice_count"]) if row else 0
                return {
                    "label": label,
                    "calendar_days": days,
                    "invoice_count": invoices,
                    "revenue_vnd": revenue,
                    "invoices_per_day": round(invoices / days, 1) if days else 0,
                    "revenue_per_day_vnd": round(revenue / days, 2) if days else 0,
                }

            tet_window = _bucket("tet", "window", "Tet window")
            tet_outside = _bucket("tet", "outside", "Outside Tet window")
            ph_holiday = _bucket("public_holiday", "holiday", "Public holiday")
            ph_non = _bucket("public_holiday", "non_holiday", "Non-holiday")
            for window, outside in ((tet_window, tet_outside), (ph_holiday, ph_non)):
                window["revenue_per_day_ratio"] = (
                    round(window["revenue_per_day_vnd"] / outside["revenue_per_day_vnd"], 3)
                    if outside["revenue_per_day_vnd"]
                    else None
                )
                window["invoices_per_day_ratio"] = (
                    round(window["invoices_per_day"] / outside["invoices_per_day"], 3)
                    if outside["invoices_per_day"]
                    else None
                )
            result["tet_comparison"] = {"window": tet_window, "outside": tet_outside}
            result["public_holiday_comparison"] = {"holiday": ph_holiday, "non_holiday": ph_non}
        return result

    # --- goal 3: customer segmentation ----------------------------------
    def customer_segments(self, args: CustomerSegmentsArgs) -> dict[str, Any]:
        effective_from, effective_to, clamped = self._resolve_period(args.date_from, args.date_to)
        period_params = self._period_params(effective_from, effective_to)
        totals = self.executor.query(
            """
            SELECT (SELECT max(invoice_date) + 1 FROM retail_vn.v_sales_lines
                    WHERE invoice_date >= %(period_from)s::date
                      AND invoice_date <= %(period_to)s::date) AS as_of_date,
                   count(DISTINCT customer_id)::int AS identified_customers,
                   coalesce(sum(line_amount_vnd) FILTER (WHERE customer_id IS NOT NULL), 0)::bigint AS identified_revenue_vnd,
                   coalesce(sum(line_amount_vnd), 0)::bigint AS total_clean_revenue_vnd,
                   count(*) FILTER (WHERE customer_id IS NULL)::bigint AS guest_clean_lines
            FROM retail_vn.v_sales_lines
            WHERE invoice_date >= %(period_from)s::date
              AND invoice_date <= %(period_to)s::date
            """,
            period_params,
            internal=True,
        ).rows[0]

        rows = self.executor.query(
            """
            WITH snapshot AS (
                SELECT max(invoice_date) + 1 AS as_of_date FROM retail_vn.v_sales_lines
                WHERE invoice_date >= %(period_from)s::date
                  AND invoice_date <= %(period_to)s::date
            ),
            rfm AS (
                SELECT f.customer_id,
                       max(f.invoice_date) AS last_order_date,
                       (max(s.as_of_date) - max(f.invoice_date))::int AS recency_days,
                       count(DISTINCT f.invoice_id)::int AS frequency,
                       sum(f.line_amount_vnd)::bigint AS monetary_vnd
                FROM retail_vn.v_sales_lines f
                CROSS JOIN snapshot s
                WHERE f.customer_id IS NOT NULL
                  AND f.invoice_date >= %(period_from)s::date
                  AND f.invoice_date <= %(period_to)s::date
                GROUP BY f.customer_id
            ),
            threshold AS (
                SELECT percentile_cont(%(pct)s::double precision / 100.0)
                           WITHIN GROUP (ORDER BY monetary_vnd) AS high_value_threshold
                FROM rfm
                WHERE recency_days <= %(inactive_days)s
            ),
            segmented AS (
                SELECT r.customer_id, r.recency_days, r.frequency, r.monetary_vnd,
                       CASE
                           WHEN r.recency_days > %(inactive_days)s THEN 'inactive'
                           WHEN r.monetary_vnd >= (SELECT high_value_threshold FROM threshold) THEN 'high_value'
                           WHEN r.frequency >= %(regular_min)s THEN 'regular'
                           ELSE 'occasional'
                       END AS segment
                FROM rfm r
            )
            SELECT s.segment,
                   count(*)::int AS customers,
                   sum(s.monetary_vnd)::bigint AS revenue_vnd,
                   round(avg(s.recency_days)::numeric, 1) AS avg_recency_days,
                   round(avg(s.frequency)::numeric, 1) AS avg_frequency,
                   round(avg(s.monetary_vnd)::numeric, 2) AS avg_monetary_vnd,
                   round(max(t.high_value_threshold)::numeric, 2) AS high_value_monetary_threshold_vnd
            FROM segmented s CROSS JOIN threshold t
            GROUP BY s.segment
            """,
            {
                **period_params,
                "pct": float(args.high_value_percentile),
                "inactive_days": int(args.inactive_days),
                "regular_min": int(args.regular_min_invoices),
            },
            internal=True,
        ).rows

        definitions = {
            "high_value": "Active and monetary at or above the configured percentile among active customers.",
            "regular": "Active, not high-value, and frequency at or above regular_min_invoices.",
            "occasional": "Active, not high-value, and frequency below regular_min_invoices.",
            "inactive": "Recency greater than inactive_days.",
        }
        found = {row["segment"]: row for row in rows}
        threshold = next(
            (float(row["high_value_monetary_threshold_vnd"]) for row in rows if row.get("high_value_monetary_threshold_vnd") is not None),
            0.0,
        )
        identified_customers = int(totals["identified_customers"])
        identified_revenue = int(totals["identified_revenue_vnd"])
        segments: list[dict[str, Any]] = []
        for segment in ("high_value", "regular", "occasional", "inactive"):
            row = found.get(segment, {})
            customers = int(row.get("customers", 0))
            revenue = int(row.get("revenue_vnd", 0))
            segments.append(
                {
                    "segment": segment,
                    "customers": customers,
                    "customer_share_pct": round(customers / identified_customers * 100, 2)
                    if identified_customers
                    else 0,
                    "revenue_vnd": revenue,
                    "revenue_share_pct": round(revenue / identified_revenue * 100, 2)
                    if identified_revenue
                    else 0,
                    "avg_recency_days": float(row.get("avg_recency_days", 0) or 0),
                    "avg_frequency": float(row.get("avg_frequency", 0) or 0),
                    "avg_monetary_vnd": float(row.get("avg_monetary_vnd", 0) or 0),
                    "definition": definitions[segment],
                }
            )
        return {
            "scope": self._scope_for(effective_from, effective_to, clamped),
            "parameters": {
                "as_of_date": str(totals["as_of_date"]),
                "inactive_days": args.inactive_days,
                "high_value_percentile": args.high_value_percentile,
                "regular_min_invoices": args.regular_min_invoices,
                "high_value_monetary_threshold_vnd": threshold,
                **(
                    {
                        "date_from": effective_from.isoformat(),
                        "date_to": effective_to.isoformat(),
                    }
                    if self._is_filtered_period(effective_from, effective_to)
                    else {}
                ),
            },
            "totals": {
                "identified_customers": identified_customers,
                "identified_revenue_vnd": identified_revenue,
                "total_clean_revenue_vnd": int(totals["total_clean_revenue_vnd"]),
                "guest_clean_lines": int(totals["guest_clean_lines"]),
                "guest_revenue_note": "Guest clean lines are excluded from customer segmentation because customer_id is null.",
            },
            "segments": segments,
            "caveats": [
                "Segmentation is a heuristic RFM-style rule set, not a churn label or predictive model.",
                "Guest clean lines (226,882) are excluded; segment revenue shares use identified-customer revenue.",
                "Parameters can be changed; default segment counts are specific to the listed parameters.",
            ],
        }

    # --- goal 4: purchase trends ----------------------------------------
    def purchase_trends(self, args: PurchaseTrendsArgs) -> dict[str, Any]:
        effective_from, effective_to, clamped = self._resolve_period(args.date_from, args.date_to)
        period_params = self._period_params(effective_from, effective_to)
        first_date, last_date = effective_from, effective_to
        rows = self.executor.query(
            """
            SELECT date_trunc('month', invoice_date)::date AS month_start,
                   extract(year FROM invoice_date)::int AS year,
                   extract(month FROM invoice_date)::int AS month,
                   sum(line_amount_vnd)::bigint AS revenue_vnd,
                   count(DISTINCT invoice_id)::int AS invoice_count,
                   count(DISTINCT customer_id)::int AS active_customers
            FROM retail_vn.v_sales_lines
            WHERE invoice_date >= %(period_from)s::date
              AND invoice_date <= %(period_to)s::date
            GROUP BY 1, 2, 3
            ORDER BY 1
            """,
            period_params,
            internal=True,
        ).rows
        monthly: list[dict[str, Any]] = []
        for index, row in enumerate(rows):
            row["month_start"] = str(row["month_start"])
            row["revenue_vnd"] = int(row["revenue_vnd"])
            row["invoice_count"] = int(row["invoice_count"])
            row["active_customers"] = int(row["active_customers"])
            month_start, month_end = _month_bounds(row["month_start"])
            row["is_complete_month"] = month_start >= first_date and month_end <= last_date
            row["avg_order_value_vnd"] = (
                round(row["revenue_vnd"] / row["invoice_count"], 2) if row["invoice_count"] else 0
            )
            row["mom_revenue_pct"] = None
            if index > 0 and rows[index - 1]["revenue_vnd"]:
                row["mom_revenue_pct"] = round(
                    (row["revenue_vnd"] - int(rows[index - 1]["revenue_vnd"]))
                    / int(rows[index - 1]["revenue_vnd"])
                    * 100,
                    2,
                )
            monthly.append(row)

        complete = [row for row in monthly if row["is_complete_month"]]
        by_ym = {(int(row["year"]), int(row["month"])): row for row in complete}

        def _period(year: int, months: list[int]) -> dict[str, Any]:
            selected = [by_ym[(year, month)] for month in months if (year, month) in by_ym]
            revenue = sum(row["revenue_vnd"] for row in selected)
            invoices = sum(row["invoice_count"] for row in selected)
            return {
                "revenue_vnd": revenue,
                "invoice_count": invoices,
                "avg_order_value_vnd": round(revenue / invoices, 2) if invoices else 0,
                "months": len(selected),
            }

        p21 = _period(2021, list(range(1, 12)))
        p22 = _period(2022, list(range(1, 12)))
        lfl_found = p21["months"] > 0 and p22["months"] > 0
        if lfl_found:
            rev_change = (p22["revenue_vnd"] - p21["revenue_vnd"]) / p21["revenue_vnd"] * 100
            inv_change = (p22["invoice_count"] - p21["invoice_count"]) / p21["invoice_count"] * 100
            aov_change = (
                (p22["avg_order_value_vnd"] - p21["avg_order_value_vnd"])
                / p21["avg_order_value_vnd"]
                * 100
            )
            direction = (
                "revenue_increasing"
                if rev_change > 1.0
                else "revenue_decreasing"
                if rev_change < -1.0
                else "flat"
            )
            like_for_like: dict[str, Any] = {
                "period": "Jan-Nov",
                "months_compared": p21["months"],
                "revenue_2021_vnd": p21["revenue_vnd"],
                "revenue_2022_vnd": p22["revenue_vnd"],
                "revenue_change_pct": round(rev_change, 2),
                "invoices_2021": p21["invoice_count"],
                "invoices_2022": p22["invoice_count"],
                "invoice_change_pct": round(inv_change, 2),
                "avg_order_value_2021_vnd": p21["avg_order_value_vnd"],
                "avg_order_value_2022_vnd": p22["avg_order_value_vnd"],
                "avg_order_value_change_pct": round(aov_change, 2),
                "direction": direction,
            }
        else:
            like_for_like = {"period": "Jan-Nov", "months_compared": 0, "direction": "insufficient_data"}

        yoy_months: list[dict[str, Any]] = []
        for month in range(1, 12):
            r21, r22 = by_ym.get((2021, month)), by_ym.get((2022, month))
            if r21 and r22:
                yoy_months.append(
                    {
                        "month": month,
                        "revenue_2021_vnd": r21["revenue_vnd"],
                        "revenue_2022_vnd": r22["revenue_vnd"],
                        "revenue_change_pct": round(
                            (r22["revenue_vnd"] - r21["revenue_vnd"]) / r21["revenue_vnd"] * 100, 2
                        )
                        if r21["revenue_vnd"]
                        else None,
                        "invoices_2021": r21["invoice_count"],
                        "invoices_2022": r22["invoice_count"],
                    }
                )
        dec20, dec21 = by_ym.get((2020, 12)), by_ym.get((2021, 12))
        dec_comparison = {
            "dec_2020_vnd": dec20["revenue_vnd"] if dec20 else None,
            "dec_2021_vnd": dec21["revenue_vnd"] if dec21 else None,
            "revenue_change_pct": round(
                (dec21["revenue_vnd"] - dec20["revenue_vnd"]) / dec20["revenue_vnd"] * 100, 2
            )
            if dec20 and dec21 and dec20["revenue_vnd"]
            else None,
        }

        last3 = complete[-3:]
        prior3 = complete[-6:-3] if len(complete) >= 6 else []
        last3_sum = sum(row["revenue_vnd"] for row in last3)
        prior3_sum = sum(row["revenue_vnd"] for row in prior3)
        last3_vs_prior3 = {
            "last3_months": [row["month_start"] for row in last3],
            "prior3_months": [row["month_start"] for row in prior3],
            "last3_revenue_vnd": last3_sum,
            "prior3_revenue_vnd": prior3_sum,
            "revenue_change_pct": round(
                (last3_sum - prior3_sum) / prior3_sum * 100, 2
            )
            if prior3_sum
            else None,
            "label": "seasonal_diagnostic",
        }

        return {
            "scope": self._scope_for(effective_from, effective_to, clamped),
            "parameters": {
                "include_partial_months": args.include_partial_months,
                **(
                    {
                        "date_from": effective_from.isoformat(),
                        "date_to": effective_to.isoformat(),
                    }
                    if self._is_filtered_period(effective_from, effective_to)
                    else {}
                ),
            },
            "complete_month_count": len(complete),
            "monthly": monthly if args.include_partial_months else complete,
            "like_for_like": like_for_like,
            "yoy_months": yoy_months,
            "dec_comparison": dec_comparison,
            "last3_vs_prior3": last3_vs_prior3,
            "caveats": [
                "All values are nominal VND; no inflation adjustment or forecast is included.",
                "Like-for-like trend compares Jan-Nov 2021 with Jan-Nov 2022 and excludes partial December 2022.",
                "Last-3-vs-prior-3 months is strongly affected by Q4 seasonality and is labeled as a seasonal diagnostic, not a trend estimate.",
                "Revenue can rise while order count falls; inspect AOV and invoice change together.",
            ],
        }

    # --- goal 5: anomaly detection --------------------------------------
    def detect_anomalies(self, args: DetectAnomaliesArgs) -> dict[str, Any]:
        effective_from, effective_to, clamped = self._resolve_period(args.date_from, args.date_to)
        period_params = self._period_params(effective_from, effective_to)
        flag_row = self.executor.query(
            """
            SELECT
                count(*) FILTER (WHERE f.is_cancellation)::bigint AS cancellation_lines,
                coalesce(sum(f.line_amount_vnd) FILTER (WHERE f.is_cancellation), 0)::bigint AS cancellation_amount_vnd,
                count(*) FILTER (WHERE f.is_return)::bigint AS return_lines,
                coalesce(sum(f.line_amount_vnd) FILTER (WHERE f.is_return), 0)::bigint AS return_amount_vnd,
                count(*) FILTER (WHERE f.is_zero_price)::bigint AS zero_price_lines,
                count(*) FILTER (WHERE f.is_negative_price)::bigint AS negative_price_lines,
                coalesce(sum(f.line_amount_vnd) FILTER (WHERE f.is_negative_price), 0)::bigint AS negative_price_amount_vnd,
                count(*) FILTER (WHERE f.is_adjustment)::bigint AS adjustment_lines,
                coalesce(sum(f.line_amount_vnd) FILTER (WHERE f.is_adjustment), 0)::bigint AS adjustment_amount_vnd,
                count(*) FILTER (WHERE p.is_non_product)::bigint AS non_product_lines,
                coalesce(sum(f.line_amount_vnd) FILTER (WHERE p.is_non_product), 0)::bigint AS non_product_amount_vnd
            FROM retail_vn.fact_invoice_lines f
            JOIN retail_vn.dim_products p USING (stock_code)
            WHERE f.invoice_date >= %(period_from)s::date
              AND f.invoice_date <= %(period_to)s::date
            """,
            period_params,
            internal=True,
        ).rows[0]

        def _flag(count_key: str, amount_key: str) -> dict[str, int]:
            return {
                "line_count": int(flag_row[count_key]),
                "amount_vnd": int(flag_row[amount_key]),
            }

        operational_flags = {
            "cancellation": _flag("cancellation_lines", "cancellation_amount_vnd"),
            "return": _flag("return_lines", "return_amount_vnd"),
            "zero_price": {"line_count": int(flag_row["zero_price_lines"]), "amount_vnd": 0},
            "negative_price": _flag("negative_price_lines", "negative_price_amount_vnd"),
            "adjustment": _flag("adjustment_lines", "adjustment_amount_vnd"),
            "non_product": _flag("non_product_lines", "non_product_amount_vnd"),
        }

        # 1) Order-value outliers on log invoice totals.
        order_stats = self.executor.query(
            """
            WITH order_totals AS (
                SELECT invoice_id, sum(line_amount_vnd)::numeric AS amount
                FROM retail_vn.v_sales_lines
                WHERE invoice_date >= %(period_from)s::date
                  AND invoice_date <= %(period_to)s::date
                GROUP BY 1
            ),
            stats AS (
                SELECT percentile_cont(0.25) WITHIN GROUP (ORDER BY ln(amount)) AS q1,
                       percentile_cont(0.5) WITHIN GROUP (ORDER BY ln(amount)) AS median,
                       percentile_cont(0.75) WITHIN GROUP (ORDER BY ln(amount)) AS q3
                FROM order_totals
            )
            SELECT s.q1::float8 AS q1,
                   s.median::float8 AS median,
                   s.q3::float8 AS q3,
                   (s.q3 - s.q1)::float8 AS iqr,
                   (s.q3 + 3 * (s.q3 - s.q1))::float8 AS fence,
                   (SELECT count(*) FROM order_totals o, stats st WHERE ln(o.amount) > st.q3 + 3 * (st.q3 - st.q1))::int AS outlier_count
            FROM stats s
            """,
            period_params,
            internal=True,
        ).rows[0]
        order_stats = {key: float(value) for key, value in order_stats.items() if key != "outlier_count"} | {
            "outlier_count": int(order_stats["outlier_count"])
        }
        order_candidates = self.executor.query(
            """
            WITH order_totals AS (
                SELECT invoice_id,
                       sum(line_amount_vnd)::bigint AS amount_vnd,
                       count(*)::int AS line_count,
                       sum(quantity)::bigint AS total_quantity,
                       max(customer_id)::int AS customer_id
                FROM retail_vn.v_sales_lines
                WHERE invoice_date >= %(period_from)s::date
                  AND invoice_date <= %(period_to)s::date
                GROUP BY 1
            ),
            stats AS (
                SELECT percentile_cont(0.25) WITHIN GROUP (ORDER BY ln(amount_vnd)) AS q1,
                       percentile_cont(0.75) WITHIN GROUP (ORDER BY ln(amount_vnd)) AS q3
                FROM order_totals
            )
            SELECT o.invoice_id, o.amount_vnd, o.line_count, o.total_quantity, o.customer_id
            FROM order_totals o CROSS JOIN stats s
            WHERE ln(o.amount_vnd) > s.q3 + 3 * (s.q3 - s.q1)
            ORDER BY o.amount_vnd DESC, o.invoice_id
            LIMIT %(top_n)s
            """,
            {**period_params, "top_n": int(args.top_n)},
            internal=True,
        ).rows

        # 2) SKU-quantity outliers (SKUs with >=20 clean positive lines).
        sku_qty_rows = self.executor.query(
            """
            WITH lines AS MATERIALIZED (
                SELECT invoice_id, stock_code, quantity
                FROM retail_vn.v_sales_lines
                WHERE quantity > 0
                  AND invoice_date >= %(period_from)s::date
                  AND invoice_date <= %(period_to)s::date
            ),
            sku_stats AS (
                SELECT stock_code,
                       count(*)::int AS n,
                       percentile_cont(0.25) WITHIN GROUP (ORDER BY quantity) AS q1,
                       percentile_cont(0.75) WITHIN GROUP (ORDER BY quantity) AS q3
                FROM lines
                GROUP BY stock_code
                HAVING count(*) >= 20
            ),
            flagged AS MATERIALIZED (
                SELECT l.invoice_id, l.stock_code, l.quantity,
                       (st.q3 + 3 * (st.q3 - st.q1))::float8 AS sku_fence
                FROM lines l
                JOIN sku_stats st USING (stock_code)
                WHERE l.quantity > st.q3 + 3 * (st.q3 - st.q1)
            ),
            counts AS (
                SELECT count(*)::int AS flagged_line_count,
                       count(DISTINCT stock_code)::int AS flagged_sku_count
                FROM flagged
            ),
            ranked AS (
                SELECT f.*, p.description,
                       row_number() OVER (ORDER BY f.quantity DESC, f.invoice_id, f.stock_code) AS rn
                FROM flagged f JOIN retail_vn.dim_products p USING (stock_code)
            )
            SELECT c.flagged_line_count, c.flagged_sku_count,
                   r.invoice_id, r.stock_code, r.description, r.quantity, r.sku_fence
            FROM counts c LEFT JOIN ranked r ON r.rn <= %(top_n)s
            ORDER BY r.rn
            """,
            {**period_params, "top_n": int(args.top_n)},
            internal=True,
        ).rows
        sku_qty_count = int(sku_qty_rows[0]["flagged_line_count"]) if sku_qty_rows else 0
        sku_sku_count = int(sku_qty_rows[0]["flagged_sku_count"]) if sku_qty_rows else 0
        sku_qty_candidates = [
            {
                "invoice_id": row["invoice_id"],
                "stock_code": row["stock_code"],
                "description": row["description"],
                "quantity": int(row["quantity"]),
                "sku_iqr_upper_fence": float(row["sku_fence"]),
            }
            for row in sku_qty_rows
            if row.get("invoice_id") is not None
        ]

        # 3) SKU price deviation candidates.
        price_rows = self.executor.query(
            """
            WITH lines AS MATERIALIZED (
                SELECT invoice_id, stock_code, unit_price_vnd
                FROM retail_vn.v_sales_lines
                WHERE unit_price_vnd > 0
                  AND invoice_date >= %(period_from)s::date
                  AND invoice_date <= %(period_to)s::date
            ),
            med AS (
                SELECT stock_code,
                       percentile_cont(0.5) WITHIN GROUP (ORDER BY unit_price_vnd) AS median_price_vnd
                FROM lines
                GROUP BY stock_code
                HAVING count(*) >= 20
            ),
            flagged AS MATERIALIZED (
                SELECT l.invoice_id, l.stock_code, l.unit_price_vnd, m.median_price_vnd,
                       abs(l.unit_price_vnd - m.median_price_vnd) / m.median_price_vnd AS deviation_ratio
                FROM lines l JOIN med m USING (stock_code)
                WHERE abs(l.unit_price_vnd - m.median_price_vnd) / m.median_price_vnd >= 0.5
            ),
            counts AS (SELECT count(*)::int AS candidate_count FROM flagged),
            ranked AS (
                SELECT f.*, p.description,
                       row_number() OVER (ORDER BY f.deviation_ratio DESC, f.invoice_id, f.stock_code) AS rn
                FROM flagged f JOIN retail_vn.dim_products p USING (stock_code)
            )
            SELECT c.candidate_count, r.invoice_id, r.stock_code, r.description,
                   r.unit_price_vnd, r.median_price_vnd, r.deviation_ratio
            FROM counts c LEFT JOIN ranked r ON r.rn <= %(top_n)s
            ORDER BY r.rn
            """,
            {**period_params, "top_n": int(args.top_n)},
            internal=True,
        ).rows
        price_count = int(price_rows[0]["candidate_count"]) if price_rows else 0
        price_candidates = [
            {
                "invoice_id": row["invoice_id"],
                "stock_code": row["stock_code"],
                "description": row["description"],
                "unit_price_vnd": int(row["unit_price_vnd"]),
                "median_price_vnd": int(round(float(row["median_price_vnd"]))),
                "deviation_pct": round(float(row["deviation_ratio"]) * 100, 2),
            }
            for row in price_rows
            if row.get("invoice_id") is not None
        ]

        # 4) Customer frequency bursts: 7-day rolling invoice count per customer.
        invoice_rows = self.executor.query(
            """
            SELECT customer_id, invoice_id, invoice_date
            FROM retail_vn.v_sales_lines
            WHERE customer_id IS NOT NULL
              AND invoice_date >= %(period_from)s::date
              AND invoice_date <= %(period_to)s::date
            GROUP BY customer_id, invoice_id, invoice_date
            ORDER BY customer_id, invoice_date
            """,
            period_params,
            internal=True,
            row_cap=100_000,
        ).rows
        customer_dates: dict[int, list[date]] = {}
        customer_invoice_count: dict[int, int] = {}
        for row in invoice_rows:
            cid = int(row["customer_id"])
            day = row["invoice_date"]
            if isinstance(day, str):
                day = date.fromisoformat(day[:10])
            customer_dates.setdefault(cid, []).append(day)
            customer_invoice_count[cid] = customer_invoice_count.get(cid, 0) + 1
        max_7d_by_customer: dict[int, int] = {}
        for cid, dates in customer_dates.items():
            dates.sort()
            best = 0
            right = 0
            for left, start_day in enumerate(dates):
                while right < len(dates) and dates[right] <= start_day + timedelta(days=6):
                    right += 1
                best = max(best, right - left)
                if right <= left:
                    right = left + 1
            max_7d_by_customer[cid] = best
        p99 = _percentile_cont(list(max_7d_by_customer.values()), 0.99)
        freq_threshold = max(3, math.ceil(p99))
        burst_customers = [
            (cid, value) for cid, value in max_7d_by_customer.items() if value >= freq_threshold
        ]
        burst_customers.sort(key=lambda item: (-item[1], -customer_invoice_count[item[0]], item[0]))
        frequency_candidates = [
            {
                "customer_id": cid,
                "max_invoices_in_7_days": int(max_7d),
                "total_invoices": int(customer_invoice_count[cid]),
            }
            for cid, max_7d in burst_customers[: args.top_n]
        ]

        return {
            "scope": self._scope_for(effective_from, effective_to, clamped),
            "operational_flags": operational_flags,
            "thresholds": {
                "order_log": order_stats,
                "sku_min_clean_lines": 20,
                "frequency_window_days": 7,
                "price_deviation_min_pct": 50.0,
                "frequency_burst_p99_max_7d_invoices": round(float(p99), 3),
                "frequency_burst_threshold_max_7d_invoices": int(freq_threshold),
                "sku_quantity_rule": "quantity > SKU Q3 + 3*(SKU Q3-Q1); SKUs need >=20 clean positive lines",
                "order_value_rule": "ln(invoice_total_vnd) > Q3 + 3*(Q3-Q1)",
                "price_deviation_rule": "abs(unit_price_vnd - SKU median)/SKU median >= 0.5; SKUs need >=20 clean lines",
            },
            "order_value_outliers": {
                "count": int(order_stats["outlier_count"]),
                "candidates": order_candidates,
            },
            "sku_quantity_outliers": {
                "flagged_line_count": sku_qty_count,
                "flagged_sku_count": sku_sku_count,
                "candidates": sku_qty_candidates,
            },
            "price_deviation_candidates": {
                "count": price_count,
                "candidates": price_candidates,
            },
            "frequency_bursts": {
                "customer_count": len(burst_customers),
                "threshold_max_7d_invoices": int(freq_threshold),
                "candidates": frequency_candidates,
            },
            "caveats": [
                "Candidates are review prompts, not fraud or error labels; wholesale orders and legitimate price changes can trigger thresholds.",
                "Operational flags come from fact_invoice_lines outside clean sales; statistical candidates come from v_sales_lines.",
                "Thresholds are conventional robust rules and can be tuned only with explicit parameter/version changes.",
            ],
        }

    # --- goal 6: market basket ------------------------------------------
    def market_basket(self, args: MarketBasketArgs) -> dict[str, Any]:
        effective_from, effective_to, _ = self._resolve_period(args.date_from, args.date_to)
        full_from, full_to = self.bounds()
        if effective_from.isoformat() != full_from or effective_to.isoformat() != full_to:
            raise ToolError(
                "DATE_FILTER_NOT_SUPPORTED",
                "market_basket uses precomputed basket statistics for the full dataset period only; "
                "date-filtered basket analysis is not supported.",
                hint="Ask for full-period market basket or use run_sql for a simple product-pair check.",
            )
        meta = self.metadata()
        exists = self.executor.query(
            """
            SELECT to_regclass('retail_vn.basket_pair_stats') AS pairs,
                   to_regclass('retail_vn.basket_item_stats') AS items
            """,
            internal=True,
        ).rows[0]
        if not exists.get("pairs") or not exists.get("items"):
            raise ToolError(
                "MARKET_BASKET_STATS_MISSING",
                "Precomputed basket statistics are missing.",
                hint="Run scripts/dataset/setup_analytics_prereqs.py before market basket analysis.",
            )
        baskets = int(meta["clean_invoice_count"])
        min_count = max(1, math.ceil(args.min_support * baskets))
        items = int(
            self.executor.query(
                "SELECT count(*)::int AS items FROM retail_vn.basket_item_stats",
                internal=True,
            ).rows[0]["items"]
        )
        pair_count = int(
            self.executor.query(
                "SELECT count(*)::int AS n FROM retail_vn.basket_pair_stats WHERE invoice_count >= %(min_count)s",
                {"min_count": min_count},
                internal=True,
            ).rows[0]["n"]
        )
        pair_rows = self.executor.query(
            """
            SELECT ps.stock_code_a, ps.stock_code_b, ps.invoice_count,
                   ia.invoice_count AS item_a_count,
                   ib.invoice_count AS item_b_count
            FROM retail_vn.basket_pair_stats ps
            JOIN retail_vn.basket_item_stats ia ON ia.stock_code = ps.stock_code_a
            JOIN retail_vn.basket_item_stats ib ON ib.stock_code = ps.stock_code_b
            WHERE ps.invoice_count >= %(min_count)s
            ORDER BY ps.invoice_count DESC, ps.stock_code_a, ps.stock_code_b
            LIMIT %(top_n)s
            """,
            {"min_count": min_count, "top_n": int(args.top_n)},
            internal=True,
        ).rows
        top_pairs: list[dict[str, Any]] = []
        for row in pair_rows:
            count = int(row["invoice_count"])
            count_a = int(row["item_a_count"])
            count_b = int(row["item_b_count"])
            top_pairs.append(
                {
                    "stock_code_a": row["stock_code_a"],
                    "stock_code_b": row["stock_code_b"],
                    "invoice_count": count,
                    "support": round(count / baskets, 6),
                    "support_pct": round(count / baskets * 100, 3),
                    "confidence_a_to_b": round(count / count_a, 6),
                    "confidence_b_to_a": round(count / count_b, 6),
                    "confidence_a_to_b_pct": round(count / count_a * 100, 2),
                    "confidence_b_to_a_pct": round(count / count_b * 100, 2),
                    "lift_a_to_b": round((count / count_a) / (count_b / baskets), 3),
                    "lift_b_to_a": round((count / count_b) / (count_a / baskets), 3),
                }
            )
        rule_rows = self.executor.query(
            """
            WITH qualifying AS (
                SELECT ps.stock_code_a, ps.stock_code_b, ps.invoice_count,
                       ia.invoice_count AS item_a_count,
                       ib.invoice_count AS item_b_count
                FROM retail_vn.basket_pair_stats ps
                JOIN retail_vn.basket_item_stats ia ON ia.stock_code = ps.stock_code_a
                JOIN retail_vn.basket_item_stats ib ON ib.stock_code = ps.stock_code_b
                WHERE ps.invoice_count >= %(min_count)s
            ),
            rules AS (
                SELECT stock_code_a AS antecedent, stock_code_b AS consequent,
                       invoice_count, item_a_count AS antecedent_count, item_b_count AS consequent_count
                FROM qualifying
                UNION ALL
                SELECT stock_code_b AS antecedent, stock_code_a AS consequent,
                       invoice_count, item_b_count AS antecedent_count, item_a_count AS consequent_count
                FROM qualifying
            ),
            scored AS (
                SELECT antecedent, consequent, invoice_count,
                       invoice_count::numeric / %(baskets)s AS support,
                       invoice_count::numeric / antecedent_count AS confidence,
                       (invoice_count::numeric / antecedent_count)
                           / (consequent_count::numeric / %(baskets)s) AS lift
                FROM rules
            )
            SELECT antecedent, consequent, invoice_count,
                   round(support, 6)::float8 AS support,
                   round(support * 100, 3)::float8 AS support_pct,
                   round(confidence, 6)::float8 AS confidence,
                   round(confidence * 100, 2)::float8 AS confidence_pct,
                   round(lift, 3)::float8 AS lift
            FROM scored
            WHERE confidence >= %(min_conf)s AND lift >= %(min_lift)s
            ORDER BY lift DESC, confidence DESC, support DESC, antecedent, consequent
            LIMIT %(top_n)s
            """,
            {
                "min_count": min_count,
                "baskets": baskets,
                "min_conf": float(args.min_confidence),
                "min_lift": float(args.min_lift),
                "top_n": int(args.top_n),
            },
            internal=True,
        ).rows
        return {
            "scope": self.scope(),
            "baskets": baskets,
            "items": items,
            "parameters": {
                "min_support": args.min_support,
                "min_confidence": args.min_confidence,
                "min_lift": args.min_lift,
                "top_n": args.top_n,
                "min_pair_invoice_count": min_count,
            },
            "pair_count_at_support": pair_count,
            "top_pairs": top_pairs,
            "top_rules": rule_rows,
            "caveats": [
                "Association rules describe co-occurrence in invoices, not causation or recommendation lift in a live campaign.",
                "Low-support rules are noisier; defaults require support >= 0.005, confidence >= 0.2 and lift >= 1.5.",
                "v1 computes pair rules only (2-item itemsets); items with a single outlier quantity still count as one basket.",
            ],
        }

    # --- dispatch -------------------------------------------------------
    def dispatch(self, name: str, args: object) -> dict[str, Any]:
        if name == "get_dataset_semantics":
            return self.get_dataset_semantics(args)  # type: ignore[arg-type]
        if name == "product_preferences":
            return self.product_preferences(args)  # type: ignore[arg-type]
        if name == "seasonal_profile":
            return self.seasonal_profile(args)  # type: ignore[arg-type]
        if name == "customer_segments":
            return self.customer_segments(args)  # type: ignore[arg-type]
        if name == "purchase_trends":
            return self.purchase_trends(args)  # type: ignore[arg-type]
        if name == "detect_anomalies":
            return self.detect_anomalies(args)  # type: ignore[arg-type]
        if name == "market_basket":
            return self.market_basket(args)  # type: ignore[arg-type]
        raise ToolError("TOOL_NOT_FOUND", f"Unknown tool '{name}'.")
