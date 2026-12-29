"""Structured operational alerts for failed runs, budgets and trace exports."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

ALERT_CODES = frozenset(
    {
        "RUN_TIMEOUT",
        "COST_BUDGET_EXCEEDED",
        "COST_BUDGET_WARNING",
        "RUN_TIMEOUT_WARNING",
        "TOKEN_BUDGET_EXCEEDED",
        "BUDGET_EXHAUSTED",
        "POLICY_VIOLATION_LIMIT",
        "MODEL_TIMEOUT",
        "MODEL_TRANSPORT_ERROR",
        "MODEL_HTTP_ERROR",
        "MODEL_RATE_LIMITED",
        "MODEL_OUTPUT_TRUNCATED",
        "GUARDRAIL_ERROR",
        "GUARDRAIL_SECRET_LEAK_BLOCKED",
        "CHECKPOINTER_ERROR",
        "WORKER_RESTARTED",
        "TRACE_START_FAILED",
        "TRACE_FINISH_FAILED",
        "TRACE_FLUSH_FAILED",
    }
)


def is_alert_code(code: str | None) -> bool:
    return bool(code and code in ALERT_CODES)


def emit_alert(
    logger: logging.Logger,
    code: str,
    *,
    level: int = logging.WARNING,
    run_id: str | None = None,
    fields: Mapping[str, Any] | None = None,
) -> None:
    """Emit one structured alert log record without raw error text or secrets."""
    extra: dict[str, Any] = {"alert_code": code}
    if run_id is not None:
        extra["run_id"] = str(run_id)
    for key, value in (fields or {}).items():
        if key in ("alert_code", "run_id", "message") or value is None:
            continue
        if isinstance(value, (str, int, float, bool)):
            extra[key] = value
    try:
        logger.log(level, "analytics_alert", extra=extra)
    except Exception:
        pass
