from datetime import date

import pytest

from app.analytics_agent.time_scope import (
    DatePeriod,
    out_of_range_message,
    parse_requested_period,
    resolve_period,
    sql_respects_period,
)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        (
            "hành vi mùa vụ quý 2 năm 2020 kèm biểu đồ",
            DatePeriod(date(2020, 4, 1), date(2020, 6, 30)),
        ),
        ("Q2 2021", DatePeriod(date(2021, 4, 1), date(2021, 6, 30))),
        (
            "So sánh tháng 1–11 năm 2022 với năm 2021 kèm biểu đồ",
            DatePeriod(date(2022, 1, 1), date(2022, 11, 30)),
        ),
        (
            "tháng 4, 5 và 6 năm 2020",
            DatePeriod(date(2020, 4, 1), date(2020, 6, 30)),
        ),
        (
            "từ ngày 01/04/2020 đến hết ngày 30/06/2020",
            DatePeriod(date(2020, 4, 1), date(2020, 6, 30)),
        ),
        (
            "Doanh thu năm 2021",
            DatePeriod(date(2021, 1, 1), date(2021, 12, 31)),
        ),
        ("Which category leads revenue?", None),
        ("Thời tiết hôm nay thế nào?", None),
    ],
)
def test_parse_requested_period(question, expected):
    assert parse_requested_period(question) == expected


def test_out_of_range_period_is_detected_for_q2_2020():
    period = DatePeriod(date(2020, 4, 1), date(2020, 6, 30))
    resolution = resolve_period(period)
    assert resolution.status == "out_of_range"
    message = out_of_range_message(period, language="vi")
    assert "2020-12-01" in message and "2022-12-09" in message
    assert "không có dữ liệu" in message


def test_partial_period_is_clamped_to_dataset_bounds():
    period = DatePeriod(date(2022, 1, 1), date(2022, 12, 31))
    resolution = resolve_period(period)
    assert resolution.status == "partial"
    assert resolution.clamped is True
    assert resolution.effective == DatePeriod(date(2022, 1, 1), date(2022, 12, 9))


def test_sql_period_filter_requires_invoice_date_and_both_bounds():
    assert sql_respects_period(
        "SELECT 1 FROM retail_vn.v_sales_lines WHERE invoice_date >= '2021-04-01' AND invoice_date <= '2021-06-30'",
        "2021-04-01",
        "2021-06-30",
    )
    assert not sql_respects_period("SELECT count(*) FROM retail_vn.v_sales_lines", "2021-04-01", "2021-06-30")
    assert not sql_respects_period(
        "SELECT 1 FROM retail_vn.v_sales_lines WHERE invoice_date >= '2021-04-01'",
        "2021-04-01",
        "2021-06-30",
    )
