"""Content redaction helpers for traces and events."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Literal

from ..guardrails.patterns import PII_TEXT_PATTERNS, SECRET_PATTERNS

ContentMode = Literal["metadata", "redacted", "full"]

REASONING_KEYS = frozenset(
    {
        "reasoning_content",
        "reasoning",
        "hidden_reasoning",
        "chain_of_thought",
        "chain-of-thought",
        "internal_reasoning",
    }
)
SENSITIVE_KEYS = frozenset(
    {
        "api_key",
        "api-key",
        "secret",
        "secret_key",
        "password",
        "passwd",
        "dsn",
        "database_url",
        "token",
        "access_token",
        "refresh_token",
        "customer_id",
        "customer_ids",
        "customerid",
        "email",
        "customer_email",
        "phone",
        "phone_number",
        "so_dien_thoai",
        "dien_thoai",
        "address",
        "dia_chi",
        "customer_name",
        "ten_khach_hang",
        "ma_khach_hang",
        "id_khach_hang",
        "user_id",
        "username",
        "account_id",
        "role",
        "roles",
        "vai_tro",
        "is_admin",
        "password",
        "password_hash",
        "mat_khau",
        "refresh_token",
        "access_token",
    }
)


def redact_text(
    text: Any,
    secret_values: Iterable[str] = (),
    *,
    max_length: int = 4000,
) -> str:
    if text is None:
        return ""
    value = text if isinstance(text, str) else str(text)
    for name, pattern in SECRET_PATTERNS:
        value = pattern.sub(f"[REDACTED:{name}]", value)
    for name, pattern in PII_TEXT_PATTERNS:
        value = pattern.sub(f"[REDACTED:{name}]", value)
    for secret in secret_values:
        secret_text = str(secret) if secret is not None else ""
        if len(secret_text) >= 4:
            value = value.replace(secret_text, "[REDACTED]")
    if max_length > 0 and len(value) > max_length:
        suffix = "...[truncated]"
        if max_length <= len(suffix):
            value = suffix[:max_length]
        else:
            value = value[: max_length - len(suffix)] + suffix
    return value


def sanitize_payload(
    payload: Any,
    *,
    mode: ContentMode = "redacted",
    secret_values: Iterable[str] = (),
    max_length: int | None = None,
    max_depth: int = 5,
) -> Any:
    """Strip secrets/reasoning and bound trace content. metadata mode returns None."""
    if mode == "metadata":
        return None
    secrets = tuple(str(value) for value in secret_values if value is not None)
    if max_length is None:
        max_length = 2000 if mode == "redacted" else 8000

    def _sanitize(value: Any, depth: int) -> Any:
        if depth > max_depth:
            return "[TRUNCATED]"
        if value is None or isinstance(value, (bool, int, float)):
            return value
        if isinstance(value, bytes):
            value = value.decode("utf-8", errors="replace")
        if isinstance(value, str):
            return redact_text(value, secrets, max_length=max_length)
        if isinstance(value, Mapping):
            cleaned: dict[str, Any] = {}
            for index, (key, item) in enumerate(value.items()):
                if index >= 50:
                    cleaned["[TRUNCATED]"] = True
                    break
                key_text = str(key)
                lowered = key_text.lower()
                if lowered in REASONING_KEYS:
                    continue
                if lowered in SENSITIVE_KEYS and item is not None:
                    cleaned[key_text] = "[REDACTED]"
                    continue
                cleaned[key_text] = _sanitize(item, depth + 1)
            return cleaned
        if isinstance(value, (list, tuple, set)):
            items = list(value)
            cleaned_items = [_sanitize(item, depth + 1) for item in items[:50]]
            if len(items) > 50:
                cleaned_items.append("[TRUNCATED]")
            return cleaned_items
        return redact_text(value, secrets, max_length=max_length)

    return _sanitize(payload, 0)
