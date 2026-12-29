#!/usr/bin/env python3
"""Operator utilities for retention, stale-run recovery and run inspection.

Run from anywhere with the backend virtualenv:

    cd backend
    .venv/bin/python scripts/agent_ops.py retention            # dry-run counts
    .venv/bin/python scripts/agent_ops.py retention --apply    # delete expired rows
    .venv/bin/python scripts/agent_ops.py recover-stale        # dry-run count
    .venv/bin/python scripts/agent_ops.py recover-stale --apply
    .venv/bin/python scripts/agent_ops.py inspect-run <run_id>

Output is JSON and never includes credentials, DSNs, prompts or model CoT.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
os.chdir(BACKEND_DIR)


def _json(payload: dict) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))


def command_retention(args: argparse.Namespace) -> int:
    from sqlalchemy import func, select

    from app.analytics_agent.graph import prune_checkpoints
    from app.analytics_agent.repository import prune_run_events
    from app.core.config import get_settings
    from app.db.models import AnalyticsRun
    from app.db.session import SessionLocal

    settings = get_settings()
    checkpoint_days = (
        settings.agent_checkpoint_retention_days
        if args.checkpoint_days is None
        else args.checkpoint_days
    )
    event_days = (
        settings.agent_event_retention_days if args.event_days is None else args.event_days
    )
    dry_run = not args.apply
    result: dict = {
        "dry_run": dry_run,
        "checkpoint_retention_days": checkpoint_days,
        "event_retention_days": event_days,
        "schema": settings.agent_checkpointer_schema,
    }

    if not args.skip_events:
        with SessionLocal() as db:
            result["events_matched"] = prune_run_events(
                db,
                older_than_days=event_days,
                dry_run=True,
            )
            if not dry_run:
                result["events_deleted"] = prune_run_events(
                    db,
                    older_than_days=event_days,
                    dry_run=False,
                )
                db.commit()
            else:
                result["events_deleted"] = 0

    if not args.skip_checkpoints:
        if getattr(settings, "agent_checkpointer", "postgres") == "memory":
            result["checkpoints_matched"] = 0
            result["checkpoints_deleted"] = 0
            result["checkpoints_skipped"] = "memory"
        else:
            result["checkpoints_matched"] = prune_checkpoints(
                checkpoint_days,
                dsn=settings.database_url,
                schema=settings.agent_checkpointer_schema,
                dry_run=True,
            )
            if dry_run:
                result["checkpoints_deleted"] = 0
            else:
                result["checkpoints_deleted"] = prune_checkpoints(
                    checkpoint_days,
                    dsn=settings.database_url,
                    schema=settings.agent_checkpointer_schema,
                    dry_run=False,
                )

    if not dry_run:
        with SessionLocal() as db:
            result["active_runs"] = int(
                db.scalar(
                    select(func.count())
                    .select_from(AnalyticsRun)
                    .where(AnalyticsRun.status.in_(("queued", "running")))
                )
                or 0
            )
    _json(result)
    return 0


def command_recover_stale(args: argparse.Namespace) -> int:
    from sqlalchemy import func, select

    from app.db.models import AnalyticsRun
    from app.db.session import SessionLocal
    from app.services import analytics_service

    with SessionLocal() as db:
        active = int(
            db.scalar(
                select(func.count())
                .select_from(AnalyticsRun)
                .where(AnalyticsRun.status.in_(("queued", "running")))
            )
            or 0
        )
    if not args.apply:
        _json({"dry_run": True, "active_runs": active, "recovered": 0})
        return 0
    recovered = analytics_service.recover_stale_runs()
    _json({"dry_run": False, "active_runs": active, "recovered": recovered})
    return 0


def command_inspect_run(args: argparse.Namespace) -> int:
    from app.analytics_agent.repository import serialize_run_event
    from app.db.session import SessionLocal
    from app.services import analytics_service

    try:
        run_uuid = uuid.UUID(args.run_id)
    except ValueError:
        _json({"error": "INVALID_RUN_ID"})
        return 2
    with SessionLocal() as db:
        run = analytics_service.get_run(db, run_uuid)
        if run is None:
            _json({"error": "RUN_NOT_FOUND", "run_id": str(run_uuid)})
            return 1
        evidence_count = analytics_service.get_evidence_count(db, run_uuid)
        quality = analytics_service.get_run_quality(db, run)
        events, total = analytics_service.list_run_events(
            db, run_uuid, limit=args.events, offset=0
        )
        detail = analytics_service.serialize_run_detail(
            run,
            evidence_count,
            quality=quality,
            include_trace_id=True,
        )
        detail.pop("report", None)
        detail.pop("rendered", None)
        _json(
            {
                "run": detail,
                "events_total": total,
                "events": [serialize_run_event(event) for event in events],
                "markdown_available": bool(run.report_markdown),
            }
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    retention = sub.add_parser("retention", help="Prune expired events and checkpoints")
    retention.add_argument("--checkpoint-days", type=int, default=None)
    retention.add_argument("--event-days", type=int, default=None)
    retention.add_argument("--skip-events", action="store_true")
    retention.add_argument("--skip-checkpoints", action="store_true")
    retention.add_argument("--apply", action="store_true", help="Delete rows (default dry-run)")
    retention.set_defaults(func=command_retention)

    recover = sub.add_parser("recover-stale", help="Mark orphaned queued/running runs failed")
    recover.add_argument("--apply", action="store_true", help="Apply recovery (default dry-run)")
    recover.set_defaults(func=command_recover_stale)

    inspect = sub.add_parser("inspect-run", help="Show sanitized run metadata and events")
    inspect.add_argument("run_id")
    inspect.add_argument("--events", type=int, default=20)
    inspect.set_defaults(func=command_inspect_run)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
