import pytest

from app.analytics_agent.contracts import (
    CustomerSegmentsArgs,
    DetectAnomaliesArgs,
    MarketBasketArgs,
    ProductPreferencesArgs,
    PurchaseTrendsArgs,
    SeasonalProfileArgs,
)
from app.analytics_agent.errors import ToolError
from app.analytics_agent.sql_executor import SqlExecutor
from app.analytics_agent.tools import AnalyticsTools
from app.core.config import get_settings


@pytest.fixture(scope="module")
def tools():
    settings = get_settings()
    if not settings.agent_database_url:
        pytest.skip("AGENT_DATABASE_URL is not configured")
    executor = SqlExecutor(
        settings.agent_database_url,
        statement_timeout_ms=settings.agent_sql_timeout_ms,
        max_rows=settings.agent_sql_max_rows,
        max_result_bytes=settings.agent_max_result_bytes,
    )
    instance = AnalyticsTools(executor, settings.agent_dataset_version)
    try:
        instance.metadata()
    except ToolError as exc:
        pytest.skip(f"Analytics DB not available: {exc.code}")
    return instance


def test_product_preferences_baseline(tools):
    data = tools.product_preferences(ProductPreferencesArgs())
    assert data["totals"]["revenue_vnd"] == 591_028_663_200
    assert data["top_by_revenue"][0]["stock_code"] == "22423"
    assert data["top_by_revenue"][0]["revenue_vnd"] == 9_932_528_100
    assert data["top_by_revenue"][3]["stock_code"] == "23843"
    assert data["top_by_revenue"][3]["invoice_count"] == 1
    assert data["categories"][0]["product_category"] == "kitchen_dining"
    assert data["categories"][0]["revenue_share_pct"] == 23.37
    assert round(sum(c["revenue_vnd"] for c in data["categories"])) == 591_028_663_200
    assert any("23843" in caveat for caveat in data["caveats"])


def test_seasonal_profile_baseline(tools):
    data = tools.seasonal_profile(SeasonalProfileArgs())
    assert data["complete_month_count"] == 24
    assert data["peak_month"]["month_start"] == "2022-11-01"
    assert data["peak_month"]["revenue_vnd"] == 43_732_365_900
    assert data["peak_weekday"]["day_of_week"] == 4
    assert data["peak_weekday"]["day_name"] == "Thursday"
    assert data["trough_weekday"]["day_of_week"] == 6
    assert data["trough_weekday"]["invoice_count"] == 30
    assert data["peak_hour"]["hour"] == 12
    tet = data["tet_comparison"]
    assert tet["window"]["calendar_days"] == 30
    assert tet["outside"]["calendar_days"] == 678
    assert tet["window"]["invoice_count"] == 1239
    assert tet["window"]["revenue_per_day_vnd"] == 549_304_110.0
    assert tet["window"]["revenue_per_day_ratio"] == 0.677


def test_customer_segments_baseline(tools):
    data = tools.customer_segments(CustomerSegmentsArgs())
    assert data["parameters"]["as_of_date"] == "2022-12-10"
    segments = {row["segment"]: row for row in data["segments"]}
    assert segments["high_value"]["customers"] == 695
    assert segments["high_value"]["revenue_vnd"] == 328_660_898_400
    assert segments["regular"]["customers"] == 1863
    assert segments["inactive"]["customers"] == 2381
    assert segments["occasional"]["customers"] == 913
    assert segments["high_value"]["revenue_share_pct"] == 63.97
    assert sum(row["customers"] for row in data["segments"]) == 5852
    assert data["totals"]["guest_clean_lines"] == 226882


def test_purchase_trends_baseline(tools):
    data = tools.purchase_trends(PurchaseTrendsArgs())
    assert data["complete_month_count"] == 24
    lfl = data["like_for_like"]
    assert lfl["revenue_change_pct"] == 2.89
    assert lfl["invoice_change_pct"] == -3.71
    assert lfl["avg_order_value_change_pct"] == 6.85
    assert lfl["direction"] == "revenue_increasing"
    assert data["dec_comparison"]["revenue_change_pct"] == -2.89
    assert data["last3_vs_prior3"]["revenue_change_pct"] == 66.92
    assert data["last3_vs_prior3"]["label"] == "seasonal_diagnostic"


def test_detect_anomalies_baseline(tools):
    data = tools.detect_anomalies(DetectAnomaliesArgs(top_n=3))
    flags = data["operational_flags"]
    assert flags["cancellation"]["line_count"] == 19165
    assert flags["return"]["line_count"] == 22557
    assert flags["zero_price"]["line_count"] == 6024
    assert flags["negative_price"]["line_count"] == 5
    assert flags["adjustment"]["line_count"] == 6
    assert flags["non_product"]["line_count"] == 5828
    assert data["order_value_outliers"]["count"] == 35
    top = data["order_value_outliers"]["candidates"][0]
    assert top["invoice_id"] == "581483"
    assert top["amount_vnd"] == 5_054_088_000
    assert top["total_quantity"] == 80995
    assert data["frequency_bursts"]["threshold_max_7d_invoices"] >= 3
    assert data["thresholds"]["frequency_window_days"] == 7
    assert data["thresholds"]["sku_min_clean_lines"] == 20


def test_market_basket_baseline(tools):
    data = tools.market_basket(MarketBasketArgs(top_n=5))
    assert data["baskets"] == 39517
    assert data["items"] == 4725
    assert data["pair_count_at_support"] == 4293
    top = data["top_pairs"][0]
    assert (top["stock_code_a"], top["stock_code_b"]) == ("22386", "85099B")
    assert top["invoice_count"] == 1428
    assert top["support_pct"] == 3.614
    assert top["confidence_a_to_b_pct"] == 63.61
    assert top["lift_a_to_b"] == 6.264
