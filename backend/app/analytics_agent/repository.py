"""Repository helpers for sanitized append-only analytics run events."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.models.analytics import AnalyticsRun, AnalyticsRunEvent

from .guardrails.patterns import find_cot_artifacts
from .observability.redaction import REASONING_KEYS, redact_text, sanitize_payload

EVENT_FORBIDDEN_KEYS = frozenset(
    {
        *REASONING_KEYS,
        "prompt",
        "prompts",
        "system_prompt",
        "user_prompt",
        "messages",
        "raw_messages",
        "completion",
        "hidden_reasoning",
    }
)
MAX_EVENT_PAYLOAD_LENGTH = 1000
MAX_EVENT_PAYLOAD_DEPTH = 4


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat().replace("+00:00", "Z")


def _strip_forbidden(value: Any) -> Any:
    if isinstance(value, Mapping):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            if key_text.lower() in EVENT_FORBIDDEN_KEYS:
                continue
            cleaned[key_text] = _strip_forbidden(item)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [_strip_forbidden(item) for item in value]
    return value


def sanitize_event_payload(
    payload: Any,
    *,
    secret_values: Iterable[str] = (),
) -> dict[str, Any]:
    """Bound event details and strip prompts, reasoning, secrets and DSNs."""
    if not payload:
        return {}
    cleaned = sanitize_payload(
        payload,
        mode="redacted",
        secret_values=secret_values,
        max_length=MAX_EVENT_PAYLOAD_LENGTH,
        max_depth=MAX_EVENT_PAYLOAD_DEPTH,
    )
    if not isinstance(cleaned, Mapping):
        cleaned = {"value": cleaned}
    cleaned = _strip_forbidden(cleaned)
    try:
        serialized = json.dumps(cleaned, ensure_ascii=False, default=str, sort_keys=True)
    except Exception:
        return {"redacted": True}
    if find_cot_artifacts(serialized):
        return {"redacted": True}
    if len(serialized) > 4000:
        return {"redacted": True, "reason": "payload_too_large"}
    return dict(cleaned)


def _bounded_text(value: Any, limit: int, secret_values: Iterable[str] = ()) -> str | None:
    if value is None:
        return None
    cleaned = redact_text(value, secret_values, max_length=limit)
    return cleaned[:limit] if cleaned else None


def append_run_event(
    db: Session,
    run_id: uuid.UUID | str,
    event: Mapping[str, Any],
    *,
    secret_values: Iterable[str] = (),
) -> AnalyticsRunEvent:
    """Append one sanitized event with the next per-run sequence number."""
    run_uuid = run_id if isinstance(run_id, uuid.UUID) else uuid.UUID(str(run_id))
    current_max = db.scalar(
        select(func.coalesce(func.max(AnalyticsRunEvent.seq), 0)).where(
            AnalyticsRunEvent.run_id == run_uuid
        )
    )
    elapsed = event.get("elapsed_ms")
    if elapsed is not None:
        try:
            elapsed = int(elapsed)
        except (TypeError, ValueError):
            elapsed = None
    event_type = _bounded_text(event.get("event_type") or "error", 32, secret_values) or "error"
    row = AnalyticsRunEvent(
        id=uuid.uuid4(),
        run_id=run_uuid,
        seq=int(current_max or 0) + 1,
        event_type=event_type,
        node_name=_bounded_text(event.get("node_name"), 48, secret_values),
        agent_name=_bounded_text(event.get("agent_name"), 48, secret_values),
        code=_bounded_text(event.get("code"), 64, secret_values),
        decision=_bounded_text(event.get("decision"), 24, secret_values),
        severity=_bounded_text(event.get("severity"), 16, secret_values),
        payload=sanitize_event_payload(event.get("payload"), secret_values=secret_values),
        elapsed_ms=elapsed,
        created_at=_now(),
    )
    db.add(row)
    db.flush()
    return row


def list_run_events(
    db: Session,
    run_id: uuid.UUID,
    *,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[AnalyticsRunEvent], int]:
    bounded_limit = max(1, min(int(limit), 200))
    bounded_offset = max(0, int(offset))
    total = int(
        db.scalar(
            select(func.count())
            .select_from(AnalyticsRunEvent)
            .where(AnalyticsRunEvent.run_id == run_id)
        )
        or 0
    )
    rows = db.scalars(
        select(AnalyticsRunEvent)
        .where(AnalyticsRunEvent.run_id == run_id)
        .order_by(AnalyticsRunEvent.seq.desc())
        .limit(bounded_limit)
        .offset(bounded_offset)
    ).all()
    return list(reversed(rows)), total


def serialize_run_event(event: AnalyticsRunEvent) -> dict[str, Any]:
    return {
        "seq": event.seq,
        "event_type": event.event_type,
        "node_name": event.node_name,
        "agent_name": event.agent_name,
        "code": event.code,
        "decision": event.decision,
        "severity": event.severity,
        "elapsed_ms": event.elapsed_ms,
        "payload": sanitize_event_payload(event.payload),
        "created_at": _iso(event.created_at),
    }


def prune_run_events(
    db: Session,
    *,
    older_than_days: int | float,
    now: datetime | None = None,
    dry_run: bool = False,
) -> int:
    """Delete sanitized run events older than the retention window.

    Only terminal runs are pruned; queued/running runs keep all events even if
    their clock is skewed. Returns the number of rows deleted (or matched in
    dry-run mode).
    """
    try:
        days_value = float(older_than_days)
    except (TypeError, ValueError) as exc:
        raise ValueError("older_than_days must be a number.") from exc
    if days_value < 0:
        raise ValueError("older_than_days must be non-negative.")
    current = now or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    cutoff = current - timedelta(days=days_value)
    terminal_run_ids = select(AnalyticsRun.id).where(
        AnalyticsRun.status.notin_(("queued", "running"))
    )
    conditions = (
        AnalyticsRunEvent.created_at < cutoff,
        AnalyticsRunEvent.run_id.in_(terminal_run_ids),
    )
    if dry_run:
        return int(
            db.scalar(
                select(func.count())
                .select_from(AnalyticsRunEvent)
                .where(*conditions)
            )
            or 0
        )
    result = db.execute(delete(AnalyticsRunEvent).where(*conditions))
    db.flush()
    return int(result.rowcount or 0)
