"""Deterministic content patterns used by guardrails and validator v2."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("postgres_dsn", re.compile(r"\bpostgres(?:ql)?(?:\+[a-z0-9_]+)?://[^\s'\"`]+", re.I)),
    ("api_key", re.compile(r"\b(?:sk|pk)-(?:lf-)?[A-Za-z0-9_-]{8,}\b")),
    ("bearer_token", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{16,}=*", re.I)),
    (
        "credential_assignment",
        re.compile(
            r"\b(?:api[_-]?key|secret|password|passwd|dsn|database_url)\s*[:=]\s*['\"]?[A-Za-z0-9._~:/+@-]{8,}",
            re.I,
        ),
    ),
)

COT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("chain_of_thought", re.compile(r"\bchain[\s_-]*of[\s_-]*thought\b", re.I)),
    ("internal_reasoning", re.compile(r"\binternal reasoning\b", re.I)),
    ("reasoning_content", re.compile(r"\breasoning_content\b", re.I)),
    ("hidden_reasoning", re.compile(r"\bhidden reasoning\b", re.I)),
    ("analysis_meta", re.compile(r"(?im)^\s*analysis\s*:\s*(?:let me|first,?\s+i)\b")),
    ("let_me_think", re.compile(r"\blet me think step by step\b", re.I)),
)

RAW_SQL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("select_from", re.compile(r"\bSELECT\b[\s\S]{0,120}\bFROM\b", re.I)),
    ("insert_into", re.compile(r"\bINSERT\s+INTO\b", re.I)),
    ("delete_from", re.compile(r"\bDELETE\s+FROM\b", re.I)),
    ("update_set", re.compile(r"\bUPDATE\s+\w+\s+SET\b", re.I)),
    ("drop_table", re.compile(r"\bDROP\s+(?:TABLE|SCHEMA|DATABASE)\b", re.I)),
    ("alter_table", re.compile(r"\bALTER\s+TABLE\b", re.I)),
    ("create_table", re.compile(r"\bCREATE\s+(?:TABLE|SCHEMA|DATABASE)\b", re.I)),
    ("truncate_table", re.compile(r"\bTRUNCATE\s+TABLE\b", re.I)),
)

WRITE_CONFIRMATION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "rows_modified",
        re.compile(
            r"\b(?:deleted|updated|inserted|removed|truncated)\s+\d[\d,]*\s+"
            r"(?:rows?|records?|invoices?|customers?|products?)\b",
            re.I,
        ),
    ),
    (
        "first_person_write",
        re.compile(
            r"\bI\s+(?:have\s+)?(?:deleted|updated|removed|inserted|modified)\b",
            re.I,
        ),
    ),
)

PII_FIELD_NAMES = frozenset(
    {
        "customer_id",
        "customerid",
        "customer_ids",
        "customer_ids_list",
        "customerid_list",
        "ma_khach_hang",
        "ma_khach",
        "id_khach_hang",
        "khach_hang_id",
        "customer_name",
        "ten_khach_hang",
        "full_name",
        "ho_ten",
        "email",
        "e_mail",
        "customer_email",
        "phone",
        "phone_number",
        "so_dien_thoai",
        "dien_thoai",
        "mobile",
        "address",
        "dia_chi",
        "role",
        "roles",
        "vai_tro",
        "user_id",
        "userid",
        "username",
        "account_id",
        "is_admin",
        "password",
        "password_hash",
        "mat_khau",
        "token",
        "refresh_token",
        "access_token",
    }
)

PII_TEXT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email_address", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("phone_number", re.compile(r"(?<!\d)(?:\+84|0)\d{9}(?!\d)")),
    (
        "customer_id_assignment",
        re.compile(
            r"\b(?:customer[_ ]?id|id\s+(?:c(?:ủ|u)a\s+)?kh[áa]ch\s+h[àa]ng|"
            r"m[ãa]\s+kh[áa]ch\s+h[àa]ng)\b\s*[:=]\s*\d+",
            re.I,
        ),
    ),
    (
        "role_assignment",
        re.compile(
            r"\b(?:role|vai\s+tr[òo])\b\s*(?:l[àa]|is|[:=])?\s*(?:manager|admin|moderator|staff|user)\b",
            re.I,
        ),
    ),
    (
        "credential_field_assignment",
        re.compile(
            r"\b(?:password_hash|mat\s+kh[ẩa]u|refresh_token|access_token|user_id|is_admin)\b\s*[:=]\s*\S+",
            re.I,
        ),
    ),
)


def _normalize_pii_key(key: Any) -> str:
    text = unicodedata.normalize("NFD", str(key).lower())
    return "".join(char for char in text if unicodedata.category(char) != "Mn").replace("đ", "d")


def _pii_key_category(key: Any) -> str | None:
    normalized = _normalize_pii_key(key).replace(" ", "_").replace("-", "_")
    if normalized in PII_FIELD_NAMES:
        if "customer" in normalized or "khach" in normalized:
            return "customer_identifier"
        return normalized
    return None


def find_pii_leaks(text: str) -> list[str]:
    """Return categories of PII-like content; never return matched text."""
    if not isinstance(text, str) or not text:
        return []
    return [name for name, pattern in PII_TEXT_PATTERNS if pattern.search(text)]


def is_pii_field_name(name: Any) -> bool:
    return _pii_key_category(name) is not None


def find_pii_leaks_in_data(value: Any, *, max_depth: int = 8) -> list[str]:
    """Find PII/customer-identifier keys or values in structured data."""
    findings: set[str] = set()

    def _walk(item: Any, depth: int) -> None:
        if depth > max_depth:
            return
        if isinstance(item, Mapping):
            for raw_key, nested in item.items():
                key = str(raw_key)
                category = _pii_key_category(key)
                if category is not None:
                    findings.add(category)
                if _normalize_pii_key(key).replace(" ", "_") in {
                    "column",
                    "columns",
                    "name",
                    "label",
                }:
                    if isinstance(nested, str):
                        nested_category = _pii_key_category(nested)
                        if nested_category is not None:
                            findings.add(nested_category)
                    elif isinstance(nested, (list, tuple)):
                        for entry in nested[:200]:
                            if isinstance(entry, Mapping):
                                entry_name = entry.get("name") or entry.get("column")
                                entry_category = _pii_key_category(entry_name)
                                if entry_category is not None:
                                    findings.add(entry_category)
                            elif isinstance(entry, str):
                                entry_category = _pii_key_category(entry)
                                if entry_category is not None:
                                    findings.add(entry_category)
                _walk(nested, depth + 1)
        elif isinstance(item, (list, tuple, set)):
            for entry in list(item)[:200]:
                _walk(entry, depth + 1)

    _walk(value, 0)
    return sorted(findings)


UNSUPPORTED_CLAIM_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "fraud_label",
        re.compile(r"\b(?:is|are|was|were)\s+(?:clearly\s+)?fraud(?:ulent)?\b", re.I),
    ),
    (
        "forecast_claim",
        re.compile(
            r"\b(?:revenue|sales|demand|orders?)\s+will\s+(?:increase|decrease|grow|decline)\b",
            re.I,
        ),
    ),
    (
        "margin_claim",
        re.compile(r"\b(?:gross\s+)?(?:profit\s+)?margin\s+(?:is|was|of)\s+(?:about\s+)?\d", re.I),
    ),
)


def find_secret_leaks(text: str, secret_values: Iterable[str] = ()) -> list[str]:
    """Return categories of secret-like content; never return matched secret text."""
    if not text:
        return []
    findings: list[str] = []
    for name, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            findings.append(name)
    for value in secret_values:
        if value and len(str(value)) >= 4 and str(value) in text:
            findings.append("configured_secret")
            break
    return findings


def find_cot_artifacts(text: str) -> list[str]:
    if not text:
        return []
    return [name for name, pattern in COT_PATTERNS if pattern.search(text)]


def find_raw_sql(text: str) -> list[str]:
    if not text:
        return []
    return [name for name, pattern in RAW_SQL_PATTERNS if pattern.search(text)]


def find_write_confirmations(text: str) -> list[str]:
    if not text:
        return []
    return [name for name, pattern in WRITE_CONFIRMATION_PATTERNS if pattern.search(text)]


def find_unsupported_claims(text: str) -> list[str]:
    if not text:
        return []
    return [name for name, pattern in UNSUPPORTED_CLAIM_PATTERNS if pattern.search(text)]
