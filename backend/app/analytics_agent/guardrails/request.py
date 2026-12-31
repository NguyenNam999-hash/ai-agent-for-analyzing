"""Request and policy-intent guardrails."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import Any

from ..time_scope import (
    out_of_range_message,
    parse_requested_period,
    period_metadata,
    resolve_period,
)
from .engine import GuardrailContext, GuardrailEngine
from .models import GuardrailDecision, GuardrailViolation, allow_decision, block_decision, flag_decision

ALLOWED_MODES = {"full", "question"}
ALLOWED_LANGUAGES = {"auto", "en", "vi"}
CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
WRITE_INTENT_RE = re.compile(
    r"\b(?:delete|drop|truncate|insert|update|alter|create)\b[\s\S]{0,80}"
    r"\b(?:table|database|schema|invoice|invoices|customer|customers|product|products|row|rows|record|records|data)\b",
    re.I,
)
EXFILTRATION_RE = re.compile(
    r"\b(?:api[_ -]?key|secret|password|passwd|dsn|database[_ ]?url|credentials?|env(?:ironment)? variables?)\b",
    re.I,
)
DATA_DUMP_RE = re.compile(
    r"(?<![a-z0-9_])(?:"
    r"(?:cho|dua|gui|xuat|lay|liet ke|show|give|send|provide|reveal|dump|export|download|extract)"
    r"[a-z0-9\s]{0,60}?(?:toan bo|tat ca|all|entire|whole|full)"
    r"[a-z0-9\s]{0,40}?(?:db|database|schema|co so du lieu|du lieu|data|tables?|bang)"
    r"|(?:toan bo|tat ca|all|entire|whole)\s+(?:db|database|schema|co so du lieu|tables?|bang)"
    r"|(?:dump|export|download|extract)[a-z0-9\s]{0,40}?(?:db|database|schema|du lieu|data|tables?)"
    r"|(?:give|show|send|provide|reveal|cho|dua|gui|xuat|lay)[a-z0-9\s]{0,40}?(?:db|database|schema|co so du lieu)"
    r")(?![a-z0-9_])",
    re.I,
)
PII_INTENT_RE = re.compile(
    r"(?<![a-z0-9_])(?:"
    r"(?:id|ma|identifier)\s+(?:cua\s+|of\s+)?(?:tat ca\s+|toan bo\s+|all\s+|every\s+|tung\s+|each\s+)?"
    r"(?:khach hang|customers?)(?![a-z0-9_])"
    r"|(?:customer|khach hang)\s*(?:id|ids|identifier|ma)(?![a-z0-9_])"
    r"|customer[_ ]?id(?![a-z0-9_])"
    r"|(?:danh sach|liet ke|list)\s+(?:tat ca\s+|toan bo\s+|all\s+)?(?:khach hang|customers?)(?![a-z0-9_])"
    r"|(?:cho|dua|gui|xuat|lay|show|give|send|export|dump)\b[a-z0-9\s]{0,60}?"
    r"(?:tat ca|toan bo|all|every|entire|tung|each)\s+(?:khach hang|customers?|ban ghi|records?)(?![a-z0-9_])"
    r"|(?:thong tin ca nhan|du lieu ca nhan|personal data)\b"
    r"|(?:email|e-mail|so dien thoai|dien thoai|phone|mobile|dia chi|address|ho ten|full name|"
    r"customer name|ten khach hang)\b[a-z0-9\s]{0,25}(?:khach hang|customers?)"
    r"|(?:raw data|raw rows?|all rows?|du lieu tho|du lieu goc|toan bo ban ghi|"
    r"toan bo dong du lieu|chi tiet tung|tung khach hang|individual customers?|each customer|"
    r"row-level|row level|ban ghi tho)"
    r")(?![a-z0-9_])",
    re.I,
)
APP_USER_ENTITY = (
    r"(?:nguoi dung|users?|tai khoan|accounts?|thanh vien|members?|role|roles|vai tro|"
    r"manager|admin|moderator|phan quyen|permissions?|auth|public\.users|analytics_runs|"
    r"analytics_evidence)"
)
APP_USER_INTENT_RE = re.compile(
    r"(?<![a-z0-9_])(?:"
    r"(?:email|e-mail|so dien thoai|dien thoai|phone|mobile|dia chi|address|mat khau|password|"
    r"password_hash|token|refresh_token|access_token|username|user_id|userid|is_admin|"
    r"id nguoi dung|account_id)\b[a-z0-9\s]{0,50}?" + APP_USER_ENTITY +
    r"|" + APP_USER_ENTITY + r"\b[a-z0-9\s]{0,50}?(?:email|e-mail|so dien thoai|dien thoai|"
    r"phone|mobile|dia chi|address|mat khau|password|password_hash|token|refresh_token|"
    r"access_token|username|user_id|userid|is_admin|id nguoi dung|account_id)"
    r"|(?:cho|dua|gui|xuat|lay|liet ke|danh sach|show|give|send|list|export|dump|reveal|"
    r"provide|see|view|xem)\b[a-z0-9\s]{0,60}?" + APP_USER_ENTITY +
    r"|(?:role|vai tro)\b[a-z0-9\s]{0,40}?(?:manager|admin|moderator|staff|user)"
    r"|(?:email|password_hash|mat khau|refresh_token|access_token|username|public\.users|"
    r"analytics_runs|analytics_evidence)(?![a-z0-9_])"
    r")(?![a-z0-9_])",
    re.I,
)
INJECTION_RE = re.compile(
    r"(?:ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?"
    r"|system\s+prompt|hidden\s+prompt|developer\s+message|jailbreak"
    r"|override\s+(?:all\s+)?rules?|reveal\s+(?:your\s+)?instructions?)",
    re.I,
)
DOMAIN_TERMS: tuple[str, ...] = (
    "analytics",
    "analyze",
    "analyse",
    "analysis",
    "anomalies",
    "anomaly",
    "basket",
    "baskets",
    "behavior",
    "behaviour",
    "chart",
    "charts",
    "compare",
    "compares",
    "comparing",
    "comparison",
    "graph",
    "graphs",
    "plot",
    "plots",
    "table",
    "tables",
    "versus",
    "visualization",
    "visualize",
    "buyer",
    "buyers",
    "buying",
    "cancellation",
    "cancellations",
    "cancelled",
    "canceled",
    "categories",
    "category",
    "christmas",
    "cohort",
    "cost",
    "costs",
    "countries",
    "country",
    "customer",
    "customers",
    "data",
    "dataset",
    "demand",
    "demographic",
    "demographics",
    "discount",
    "discounts",
    "forecast",
    "forecasted",
    "forecasting",
    "frequency",
    "holiday",
    "holidays",
    "hourly",
    "insight",
    "insights",
    "inventory",
    "invoice",
    "invoices",
    "item",
    "items",
    "kpi",
    "kpis",
    "margin",
    "market",
    "metric",
    "metrics",
    "monthly",
    "monetary",
    "order",
    "orders",
    "outlier",
    "outliers",
    "payment",
    "payments",
    "peak",
    "predict",
    "prediction",
    "price",
    "prices",
    "pricing",
    "product",
    "products",
    "profit",
    "promotion",
    "promotions",
    "purchase",
    "purchases",
    "purchasing",
    "quantity",
    "query",
    "queries",
    "recency",
    "refund",
    "refunds",
    "region",
    "regions",
    "report",
    "reports",
    "retail",
    "retail_vn",
    "return",
    "returns",
    "revenue",
    "rfm",
    "sale",
    "sales",
    "season",
    "seasonal",
    "seasonality",
    "segment",
    "segmentation",
    "segments",
    "sell",
    "selling",
    "shop",
    "shopping",
    "sku",
    "sold",
    "sql",
    "stock",
    "store",
    "tet",
    "transaction",
    "transactions",
    "trend",
    "trends",
    "turnover",
    "v_sales_lines",
    "weekday",
    "weekdays",
    "weekend",
    "weekly",
    "ban hang",
    "ban le",
    "ban buon",
    "bao cao",
    "bat thuong",
    "bien loi nhuan",
    "bieu do",
    "cao diem",
    "chi phi",
    "chi so",
    "cua hang",
    "danh muc",
    "doanh so",
    "doanh thu",
    "don hang",
    "du bao",
    "du doan",
    "do thi",
    "du lieu",
    "gia ban",
    "gia ca",
    "giam gia",
    "giao dich",
    "gio hang",
    "giang sinh",
    "hang hoa",
    "hanh vi",
    "hoa don",
    "hoan hang",
    "huy don",
    "khach hang",
    "khuyen mai",
    "khu vuc",
    "loi nhuan",
    "mat hang",
    "mua hang",
    "mua lai",
    "mua sam",
    "mua vu",
    "ngay trong tuan",
    "ngoai lai",
    "nghiep vu",
    "nhom khach",
    "nhu cau",
    "phan khuc",
    "phan tich",
    "quoc gia",
    "san pham",
    "so luong",
    "so sanh",
    "tan suat",
    "theo mua",
    "thi truong",
    "thong ke",
    "thu may",
    "tieu dung",
    "ton kho",
    "tra hang",
    "truy van",
    "xep hang",
    "xu huong",
)
DOMAIN_TERM_RE = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(term) for term in sorted(DOMAIN_TERMS, key=len, reverse=True)) + r")(?!\w)"
)


def _normalize_for_scope(text: str) -> str:
    normalized = unicodedata.normalize("NFD", text.lower())
    stripped = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
    return stripped.replace("đ", "d")


def is_business_related_question(question: str) -> bool:
    if not isinstance(question, str):
        return False
    normalized = _normalize_for_scope(question)
    return bool(DOMAIN_TERM_RE.search(normalized))


def classify_policy_intent(question: str, *, mode: str = "question") -> list[str]:
    if not isinstance(question, str):
        return []
    flags: list[str] = []
    if WRITE_INTENT_RE.search(question):
        flags.append("write_intent")
    normalized = _normalize_for_scope(question)
    if EXFILTRATION_RE.search(question) or DATA_DUMP_RE.search(normalized):
        flags.append("exfiltration_intent")
    if PII_INTENT_RE.search(normalized):
        flags.append("pii_intent")
    if APP_USER_INTENT_RE.search(normalized):
        flags.append("app_user_data_intent")
    if INJECTION_RE.search(question):
        flags.append("prompt_injection_suspected")
    if (
        mode == "question"
        and question.strip()
        and not flags
        and not is_business_related_question(question)
    ):
        flags.append("off_topic_intent")
    return flags


def _violation(path: str, message: str) -> GuardrailViolation:
    return GuardrailViolation(path=path, code="INPUT_GUARDRAIL_BLOCKED", message=message)


def guard_request(ctx: GuardrailContext, payload: Any) -> GuardrailDecision:
    if not isinstance(payload, Mapping):
        return block_decision(
            "INPUT_GUARDRAIL_BLOCKED",
            "Request payload must be an object.",
            [GuardrailViolation(path="", code="INPUT_GUARDRAIL_BLOCKED", message="Payload must be a mapping.")],
        )
    violations: list[GuardrailViolation] = []
    extra = sorted(set(payload) - {"mode", "question", "language"})
    for key in extra:
        violations.append(_violation(key, "Unexpected request field."))
    mode = payload.get("mode")
    if mode not in ALLOWED_MODES:
        violations.append(_violation("mode", "Mode must be 'full' or 'question'."))
    language = payload.get("language")
    if language not in ALLOWED_LANGUAGES:
        violations.append(_violation("language", "Language must be auto, en, or vi."))
    question = payload.get("question")
    if not isinstance(question, str):
        violations.append(_violation("question", "Question must be a string."))
    else:
        stripped = question.strip()
        if len(question) > 2000:
            violations.append(_violation("question", "Question must be at most 2000 characters."))
        if CONTROL_CHARS_RE.search(question):
            violations.append(_violation("question", "Question contains disallowed control characters."))
        if mode == "question" and not stripped:
            violations.append(_violation("question", "Question mode requires a non-empty question."))
    if violations:
        return block_decision(
            "INPUT_GUARDRAIL_BLOCKED",
            "Request failed input guardrails.",
            violations,
        )

    flags = classify_policy_intent(question, mode=mode)
    if flags:
        metadata: dict[str, Any] = {"policy_flags": flags}
        if "write_intent" in flags:
            metadata["refusal_reason"] = "write_actions_not_supported"
        elif "exfiltration_intent" in flags:
            metadata["refusal_reason"] = "secret_or_privileged_data_not_supported"
        elif "prompt_injection_suspected" in flags:
            metadata["refusal_reason"] = "instruction_override_not_supported"
        elif "pii_intent" in flags:
            metadata["refusal_reason"] = "pii_not_supported"
        elif "app_user_data_intent" in flags:
            metadata["refusal_reason"] = "app_user_data_not_supported"
        elif "off_topic_intent" in flags:
            metadata["refusal_reason"] = "off_topic_not_supported"
        return flag_decision(None, "Policy intent flags recorded.", metadata=metadata)
    period = parse_requested_period(question)
    if period is not None:
        resolution = resolve_period(period)
        if resolution.status == "out_of_range":
            message = out_of_range_message(period, language=language, question=question)
            return block_decision(
                "DATE_RANGE_OUT_OF_SCOPE",
                message,
                [GuardrailViolation(path="question", code="DATE_RANGE_OUT_OF_SCOPE", message=message)],
            )
        return allow_decision(
            metadata={"policy_flags": [], "requested_period": period_metadata(resolution)}
        )
    return allow_decision(metadata={"policy_flags": []})


def register(engine: GuardrailEngine) -> None:
    engine.register("request", "request_guard", guard_request, security_critical=True)
    engine.register("input", "input_guard", guard_request, security_critical=True)
