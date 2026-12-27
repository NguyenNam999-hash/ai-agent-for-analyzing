"""Deterministic content patterns used by guardrails and validator v2."""

from __future__ import annotations

import re
from collections.abc import Iterable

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
