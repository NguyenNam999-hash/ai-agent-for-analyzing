"""Deterministic date-range parsing and dataset scope checks for questions."""

from __future__ import annotations

import calendar
import re
import unicodedata
from dataclasses import dataclass
from datetime import date

DATASET_DATE_FROM = date(2020, 12, 1)
DATASET_DATE_TO = date(2022, 12, 9)

_MONTH_RANGE_RE = re.compile(
    r"\bthang\s*(\d{1,2})\s*(?:-|–|—|den|toi|to|through)\s*(?:thang\s*)?(\d{1,2})"
    r"(?:\s*(?:,?\s*(?:nam|of|in)?\s*)?(20\d{2}))?\b"
)
_MONTH_LIST_RE = re.compile(
    r"\bthang\s*((?:\d{1,2}\s*(?:,|va|and)\s*)+\d{1,2})"
    r"(?:\s*(?:,?\s*(?:nam|of|in)?\s*)?(20\d{2}))?\b"
)
_SINGLE_MONTH_RE = re.compile(
    r"\b(?:thang|month)\s*(\d{1,2})\s*(?:nam|of|in|/)?\s*(20\d{2})\b"
)
_EN_MONTH_RANGE_RE = re.compile(
    r"\bmonths?\s*(\d{1,2})\s*(?:-|–|to|through)\s*(\d{1,2})"
    r"(?:\s*(?:of|in)?\s*(20\d{2}))?\b"
)
_QUARTER_RE = re.compile(
    r"\b(?:quy|quarter|q)\s*([1-4])\s*(?:(?:[/-]|nam|of)\s*)?(20\d{2})\b"
)
_YEAR_RE = re.compile(r"\b(?:nam|year)\s*(20\d{2})\b")
_ANY_YEAR_RE = re.compile(r"\b(20\d{2})\b")

_DATE_TOKEN = r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})"
_EXPLICIT_RANGE_RE = re.compile(
    rf"(?P<a>{_DATE_TOKEN})\s*(?:den|toi|to|through|->|\.\.|–|—|-)\s*"
    rf"(?:(?:het\s+)?ngay\s+)?(?P<b>{_DATE_TOKEN})"
)


@dataclass(frozen=True)
class DatePeriod:
    date_from: date
    date_to: date

    def as_dict(self) -> dict[str, str]:
        return {"date_from": self.date_from.isoformat(), "date_to": self.date_to.isoformat()}


@dataclass(frozen=True)
class PeriodResolution:
    status: str
    requested: DatePeriod
    effective: DatePeriod
    clamped: bool


def _ascii_lower(text: str) -> str:
    normalized = unicodedata.normalize("NFD", text.lower())
    stripped = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
    return stripped.replace("đ", "d")


def _month_period(year: int, start_month: int, end_month: int) -> DatePeriod | None:
    if not (1 <= start_month <= 12 and 1 <= end_month <= 12 and start_month <= end_month):
        return None
    last_day = calendar.monthrange(year, end_month)[1]
    try:
        return DatePeriod(date(year, start_month, 1), date(year, end_month, last_day))
    except ValueError:
        return None


def _unique_year(text: str) -> int | None:
    years = {int(match) for match in _ANY_YEAR_RE.findall(text)}
    return next(iter(years)) if len(years) == 1 else None


def _parse_date_token(token: str) -> date | None:
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", token):
            year, month, day = (int(part) for part in token.split("-"))
        else:
            day_s, month_s, year_s = token.split("/")
            day, month, year = int(day_s), int(month_s), int(year_s)
        return date(year, month, day)
    except (TypeError, ValueError):
        return None


def parse_requested_period(question: str) -> DatePeriod | None:
    """Parse the first explicit date/quarter/month/year range in a question."""
    if not isinstance(question, str) or not question.strip():
        return None
    text = _ascii_lower(question)

    explicit = _EXPLICIT_RANGE_RE.search(text)
    if explicit:
        first = _parse_date_token(explicit.group("a"))
        second = _parse_date_token(explicit.group("b"))
        if first and second and first <= second:
            return DatePeriod(first, second)

    quarter = _QUARTER_RE.search(text)
    if quarter:
        q = int(quarter.group(1))
        year = int(quarter.group(2))
        start_month = 3 * (q - 1) + 1
        period = _month_period(year, start_month, start_month + 2)
        if period:
            return period

    month_range = _MONTH_RANGE_RE.search(text)
    if month_range:
        year_s = month_range.group(3) or _unique_year(text)
        if year_s:
            period = _month_period(int(year_s), int(month_range.group(1)), int(month_range.group(2)))
            if period:
                return period

    month_list = _MONTH_LIST_RE.search(text)
    if month_list:
        year_s = month_list.group(2) or _unique_year(text)
        months = [int(part) for part in re.findall(r"\d{1,2}", month_list.group(1))]
        if year_s and months:
            period = _month_period(int(year_s), min(months), max(months))
            if period:
                return period

    en_range = _EN_MONTH_RANGE_RE.search(text)
    if en_range:
        year_s = en_range.group(3) or _unique_year(text)
        if year_s:
            period = _month_period(int(year_s), int(en_range.group(1)), int(en_range.group(2)))
            if period:
                return period

    single_month = _SINGLE_MONTH_RE.search(text)
    if single_month:
        period = _month_period(int(single_month.group(2)), int(single_month.group(1)), int(single_month.group(1)))
        if period:
            return period

    year_match = _YEAR_RE.search(text)
    if year_match:
        year = int(year_match.group(1))
        try:
            return DatePeriod(date(year, 1, 1), date(year, 12, 31))
        except ValueError:
            return None
    return None


def resolve_period(
    period: DatePeriod,
    *,
    dataset_from: date = DATASET_DATE_FROM,
    dataset_to: date = DATASET_DATE_TO,
) -> PeriodResolution:
    if period.date_to < dataset_from or period.date_from > dataset_to:
        return PeriodResolution("out_of_range", period, period, False)
    effective_from = max(period.date_from, dataset_from)
    effective_to = min(period.date_to, dataset_to)
    clamped = effective_from != period.date_from or effective_to != period.date_to
    status = "partial" if clamped else "in_range"
    return PeriodResolution(status, period, DatePeriod(effective_from, effective_to), clamped)


def period_metadata(resolution: PeriodResolution) -> dict[str, object]:
    return {
        "date_from": resolution.effective.date_from.isoformat(),
        "date_to": resolution.effective.date_to.isoformat(),
        "requested_from": resolution.requested.date_from.isoformat(),
        "requested_to": resolution.requested.date_to.isoformat(),
        "clamped": resolution.clamped,
    }


def looks_vietnamese(text: str) -> bool:
    return bool(re.search(r"[ăâđêôơưáàảãạắằẳẵặấầẩẫậéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ]", text, re.I))


def out_of_range_message(
    period: DatePeriod,
    *,
    language: str | None,
    question: str = "",
    dataset_from: date = DATASET_DATE_FROM,
    dataset_to: date = DATASET_DATE_TO,
) -> str:
    vietnamese = language == "vi" or (language not in ("en", "vi") and looks_vietnamese(question))
    if vietnamese:
        return (
            f"Dataset chỉ có dữ liệu từ {dataset_from.isoformat()} đến {dataset_to.isoformat()}; "
            f"khoảng thời gian {period.date_from.isoformat()}..{period.date_to.isoformat()} không có dữ liệu."
        )
    return (
        f"The dataset only covers {dataset_from.isoformat()} to {dataset_to.isoformat()}; "
        f"the requested period {period.date_from.isoformat()}..{period.date_to.isoformat()} has no data."
    )


def sql_respects_period(sql: str, date_from: str, date_to: str) -> bool:
    if not isinstance(sql, str):
        return False
    lowered = sql.lower()
    return "invoice_date" in lowered and date_from in sql and date_to in sql
