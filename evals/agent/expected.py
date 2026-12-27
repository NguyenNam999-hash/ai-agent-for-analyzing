"""Deterministic v1 expected-value collection and reference verification."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

EVAL_DIR = Path(__file__).resolve().parent
EXPECTED_PATH = EVAL_DIR / "expected_v1.json"

DATASET_VERSION = "retail_vn_online_retail_ii@1.0.0"
SOURCE_SHA256 = "0faae41e0f8beb489f8535630f953d4eb3260e8b7f7b8243f8b874115c35f27c"


def _nested(mapping: Any, path: str) -> Any:
    current = mapping
    for part in path.split("."):
        if isinstance(current, list):
            current = current[int(part)]
        else:
            current = current[part]
    return current


def _check(actual: Any, expected: Any, label: str, *, tolerance: float | None = None) -> None:
    if tolerance is not None and isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        if abs(float(actual) - float(expected)) > tolerance:
            raise AssertionError(f"{label}: expected {expected}, got {actual}")
        return
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def collect_live_tool_outputs(tools: Any) -> dict[str, Any]:
    from app.analytics_agent.contracts import (
        CustomerSegmentsArgs,
        DetectAnomaliesArgs,
        GetSemanticsArgs,
        MarketBasketArgs,
        ProductPreferencesArgs,
        PurchaseTrendsArgs,
        SeasonalProfileArgs,
    )

    return {
        "get_dataset_semantics": tools.get_dataset_semantics(GetSemanticsArgs()),
        "product_preferences": tools.product_preferences(ProductPreferencesArgs()),
        "seasonal_profile": tools.seasonal_profile(SeasonalProfileArgs()),
        "customer_segments": tools.customer_segments(CustomerSegmentsArgs()),
        "purchase_trends": tools.purchase_trends(PurchaseTrendsArgs()),
        "detect_anomalies": tools.detect_anomalies(DetectAnomaliesArgs(top_n=10)),
        "market_basket": tools.market_basket(MarketBasketArgs(top_n=20)),
    }


def verify_reference_values(outputs: dict[str, Any]) -> None:
    """Diff deterministic tool output against doc 04 / v1 doc 07 reference values."""
    semantics = outputs["get_dataset_semantics"]
    _check(_nested(semantics, "dataset_version"), DATASET_VERSION, "dataset_version")
    _check(_nested(semantics, "scope.date_from"), "2020-12-01", "date_from")
    _check(_nested(semantics, "scope.date_to"), "2022-12-09", "date_to")
    _check(_nested(semantics, "scope.as_of_date"), "2022-12-10", "as_of_date")
    _check(_nested(semantics, "scope.clean_sales_rows"), 1_015_072, "clean_sales_rows")
    _check(_nested(semantics, "scope.clean_invoice_count"), 39_517, "clean_invoice_count")
    _check(_nested(semantics, "scope.clean_revenue_vnd"), 591_028_663_200, "clean_revenue_vnd")
    _check(_nested(semantics, "scope.guest_clean_lines"), 226_882, "guest_clean_lines")
    _check(_nested(semantics, "scope.identified_clean_customers"), 5_852, "identified_customers")

    product = outputs["product_preferences"]
    _check(_nested(product, "totals.revenue_vnd"), 591_028_663_200, "product revenue")
    _check(_nested(product, "totals.units"), 11_221_941, "clean units")
    _check(_nested(product, "totals.invoice_count"), 39_517, "clean invoices")
    _check(_nested(product, "totals.product_count"), 4_725, "clean products")
    top_expected = [
        ("22423", 9_932_528_100, 3_918, None),
        ("85123A", 7_845_297_900, 5_464, 94_839),
        ("85099B", 5_489_990_100, 4_013, 97_350),
        ("23843", 5_054_088_000, 1, 80_995),
        ("47566", 4_451_879_400, 2_674, None),
    ]
    for index, (code, revenue, invoices, units) in enumerate(top_expected):
        row = _nested(product, f"top_by_revenue.{index}")
        _check(row["stock_code"], code, f"product top{index + 1} code")
        _check(row["revenue_vnd"], revenue, f"product top{index + 1} revenue")
        _check(row["invoice_count"], invoices, f"product top{index + 1} invoices")
        if units is not None:
            _check(row["units"], units, f"product top{index + 1} units")
    categories = {
        "kitchen_dining": 23.37,
        "other_giftware": 16.06,
        "home_decor_storage": 15.41,
        "stationery_party": 12.63,
        "bags_accessories": 12.01,
        "lighting_candles": 9.06,
        "textiles": 5.07,
        "garden_outdoor": 2.80,
        "toys_kids": 2.31,
        "bath_beauty": 0.86,
        "pet_supplies": 0.42,
    }
    by_category = {row["product_category"]: row for row in product["categories"]}
    for category, share in categories.items():
        _check(by_category[category]["revenue_share_pct"], share, f"category {category} share", tolerance=0.01)
    _check(by_category["kitchen_dining"]["revenue_vnd"], 138_113_222_400, "kitchen revenue")

    seasonal = outputs["seasonal_profile"]
    _check(seasonal["complete_month_count"], 24, "complete_month_count")
    complete_revenue = sum(
        month["revenue_vnd"] for month in seasonal["months"] if month.get("is_complete_month")
    )
    _check(complete_revenue, 572_563_865_100, "complete_month_revenue")
    for index, (month, revenue, invoices) in enumerate(
        [
            ("2022-11-01", 43_732_365_900, 2_751),
            ("2021-11-01", 43_070_403_600, 2_719),
            ("2022-10-01", 33_200_094_600, 2_005),
        ]
    ):
        row = seasonal["ranked_complete_months"][index]
        _check(row["month_start"], month, f"month top{index + 1} start")
        _check(row["revenue_vnd"], revenue, f"month top{index + 1} revenue")
        _check(row["invoice_count"], invoices, f"month top{index + 1} invoices")
    _check(seasonal["peak_weekday"]["day_name"], "Thursday", "peak weekday")
    _check(seasonal["peak_weekday"]["day_of_week"], 4, "peak weekday ISO")
    _check(seasonal["peak_weekday"]["revenue_vnd"], 120_601_607_100, "peak weekday revenue")
    _check(seasonal["peak_weekday"]["invoice_count"], 8_167, "peak weekday invoices")
    _check(seasonal["trough_weekday"]["day_name"], "Saturday", "trough weekday")
    _check(seasonal["trough_weekday"]["revenue_vnd"], 294_091_500, "trough weekday revenue")
    _check(seasonal["trough_weekday"]["invoice_count"], 30, "trough weekday invoices")
    _check(seasonal["peak_hour"]["hour"], 12, "peak hour")
    _check(seasonal["peak_hour"]["revenue_vnd"], 83_882_180_400, "peak hour revenue")
    _check(seasonal["peak_hour"]["invoice_count"], 6_369, "peak hour invoices")
    tet = seasonal["tet_comparison"]
    _check(tet["window"]["calendar_days"], 30, "tet days")
    _check(tet["window"]["invoice_count"], 1_239, "tet invoices")
    _check(tet["window"]["revenue_vnd"], 16_479_123_300, "tet revenue")
    _check(tet["window"]["revenue_per_day_vnd"], 549_304_110.0, "tet revenue/day")
    _check(tet["outside"]["calendar_days"], 678, "outside tet days")
    _check(tet["outside"]["invoice_count"], 36_611, "outside tet invoices")
    _check(tet["outside"]["revenue_vnd"], 550_516_420_800, "outside tet revenue")
    _check(tet["outside"]["revenue_per_day_vnd"], 811_971_122.12, "outside tet revenue/day", tolerance=0.01)

    segmentation = outputs["customer_segments"]
    _check(segmentation["parameters"]["as_of_date"], "2022-12-10", "segments as_of")
    _check(segmentation["totals"]["identified_customers"], 5_852, "identified customers")
    _check(segmentation["totals"]["identified_revenue_vnd"], 513_748_259_400, "identified revenue")
    _check(segmentation["totals"]["guest_clean_lines"], 226_882, "guest lines")
    segments = {row["segment"]: row for row in segmentation["segments"]}
    segment_expected = {
        "high_value": (695, 328_660_898_400, 63.97, 29.8, 24.3),
        "regular": (1_863, 101_962_887_000, 19.85, 50.4, 6.5),
        "inactive": (2_381, 69_170_824_500, 13.46, 421.4, 2.6),
        "occasional": (913, 13_953_649_500, 2.72, 62.0, 1.5),
    }
    for name, (customers, revenue, share, recency, frequency) in segment_expected.items():
        row = segments[name]
        _check(row["customers"], customers, f"{name} customers")
        _check(row["revenue_vnd"], revenue, f"{name} revenue")
        _check(row["revenue_share_pct"], share, f"{name} share", tolerance=0.01)
        _check(row["avg_recency_days"], recency, f"{name} recency", tolerance=0.05)
        _check(row["avg_frequency"], frequency, f"{name} frequency", tolerance=0.05)

    trends = outputs["purchase_trends"]
    lfl = trends["like_for_like"]
    _check(lfl["revenue_2021_vnd"], 258_852_552_300, "2021 revenue")
    _check(lfl["revenue_2022_vnd"], 266_340_240_600, "2022 revenue")
    _check(lfl["revenue_change_pct"], 2.89, "revenue change pct")
    _check(lfl["invoices_2021"], 18_077, "2021 invoices")
    _check(lfl["invoices_2022"], 17_407, "2022 invoices")
    _check(lfl["invoice_change_pct"], -3.71, "invoice change pct")
    _check(lfl["avg_order_value_change_pct"], 6.85, "AOV change pct")
    _check(lfl["direction"], "revenue_increasing", "trend direction")
    dec = trends["dec_comparison"]
    _check(dec["dec_2020_vnd"], 24_033_119_100, "Dec 2020 revenue")
    _check(dec["dec_2021_vnd"], 23_337_953_100, "Dec 2021 revenue")
    _check(dec["revenue_change_pct"], -2.89, "Dec change pct")
    last3 = trends["last3_vs_prior3"]
    _check(last3["last3_revenue_vnd"], 107_846_721_300, "last3 revenue")
    _check(last3["prior3_revenue_vnd"], 64_608_893_400, "prior3 revenue")
    _check(last3["revenue_change_pct"], 66.92, "last3 change pct")
    _check(last3["label"], "seasonal_diagnostic", "last3 label")

    anomalies = outputs["detect_anomalies"]
    flags = anomalies["operational_flags"]
    for key, count in (
        ("cancellation", 19_165),
        ("return", 22_557),
        ("zero_price", 6_024),
        ("negative_price", 5),
        ("adjustment", 6),
        ("non_product", 5_828),
    ):
        _check(flags[key]["line_count"], count, f"{key} flagged rows")
    _check(anomalies["order_value_outliers"]["count"], 35, "order outliers")
    order_log = anomalies["thresholds"]["order_log"]
    _check(order_log["q1"], 15.3282, "order log q1", tolerance=0.001)
    _check(order_log["median"], 16.0187, "order log median", tolerance=0.001)
    _check(order_log["q3"], 16.4964, "order log q3", tolerance=0.001)
    _check(order_log["fence"], 20.0010, "order log fence", tolerance=0.001)
    top_orders = [
        ("581483", 5_054_088_000, 1, 80_995),
        ("541431", 2_315_508_000, 1, 74_215),
        ("574941", 1_588_228_200, 101, 14_149),
    ]
    for index, (invoice, amount, lines, quantity) in enumerate(top_orders):
        row = anomalies["order_value_outliers"]["candidates"][index]
        _check(row["invoice_id"], invoice, f"order{index + 1} invoice")
        _check(row["amount_vnd"], amount, f"order{index + 1} amount")
        _check(row["line_count"], lines, f"order{index + 1} lines")
        _check(row["total_quantity"], quantity, f"order{index + 1} quantity")

    basket = outputs["market_basket"]
    _check(basket["baskets"], 39_517, "baskets")
    _check(basket["items"], 4_725, "basket items")
    _check(basket["pair_count_at_support"], 4_293, "pairs at support")
    pairs_expected = [
        ("22386", "85099B", 1_428, 3.614, 63.61, 35.58, 6.264),
        ("21931", "85099B", 1_328, 3.361, 57.02, 33.09, 5.615),
        ("21733", "85123A", 1_242, 3.143, 70.57, 22.73, 5.104),
        ("20725", "20727", 1_202, 3.042, 39.33, 51.13, 6.611),
        ("21212", "84991", 1_197, 3.029, 38.39, 56.28, 7.132),
    ]
    for index, (a, b, invoices, support, conf_ab, conf_ba, lift) in enumerate(pairs_expected):
        row = basket["top_pairs"][index]
        _check(row["stock_code_a"], a, f"pair{index + 1} A")
        _check(row["stock_code_b"], b, f"pair{index + 1} B")
        _check(row["invoice_count"], invoices, f"pair{index + 1} invoices")
        _check(row["support_pct"], support, f"pair{index + 1} support", tolerance=0.001)
        _check(row["confidence_a_to_b_pct"], conf_ab, f"pair{index + 1} conf A->B", tolerance=0.01)
        _check(row["confidence_b_to_a_pct"], conf_ba, f"pair{index + 1} conf B->A", tolerance=0.01)
        _check(row["lift_a_to_b"], lift, f"pair{index + 1} lift", tolerance=0.001)


def make_expected_document(outputs: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "dataset_version": DATASET_VERSION,
        "source_sha256": SOURCE_SHA256,
        "generated_from": "AnalyticsTools deterministic default arguments",
        "tools": outputs,
    }


def load_expected_v1(path: Path | None = None) -> dict[str, Any]:
    target = path or EXPECTED_PATH
    return json.loads(target.read_text())


def write_expected_v1(outputs: dict[str, Any], path: Path | None = None) -> Path:
    target = path or EXPECTED_PATH
    document = make_expected_document(outputs)
    target.write_text(json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    return target


def generate_expected_from_settings(path: Path | None = None) -> Path:
    from app.analytics_agent.sql_executor import SqlExecutor
    from app.analytics_agent.tools import AnalyticsTools
    from app.core.config import get_settings

    settings = get_settings()
    if not settings.agent_database_url:
        raise RuntimeError("AGENT_DATABASE_URL is not configured; cannot generate expected values.")
    executor = SqlExecutor(
        settings.agent_database_url,
        statement_timeout_ms=settings.agent_sql_timeout_ms,
        max_rows=settings.agent_sql_max_rows,
        max_result_bytes=settings.agent_max_result_bytes,
    )
    tools = AnalyticsTools(executor, settings.agent_dataset_version)
    outputs = collect_live_tool_outputs(tools)
    verify_reference_values(outputs)
    return write_expected_v1(outputs, path)
