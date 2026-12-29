from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import require_permission
from app.core.errors import AppError
from app.db.models import User
from app.db.session import get_db
from app.schemas.analytics import RunCreateRequest
from app.services import analytics_service

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


def _run_or_404(db: Session, run_id: uuid.UUID):
    run = analytics_service.get_run(db, run_id)
    if run is None:
        raise AppError(status_code=404, code="RUN_NOT_FOUND", message="The requested analytics run was not found.")
    return run


@router.get("/dataset")
def get_dataset(
    _: User = Depends(require_permission("analytics:read")),
) -> dict:
    return analytics_service.dataset_payload()


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
def create_run(
    payload: RunCreateRequest,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("analytics:run")),
) -> dict:
    run = analytics_service.create_run(
        db,
        user,
        mode=payload.mode,
        question=payload.question,
        language=payload.language,
    )
    analytics_service.spawn_worker(run.id)
    response.headers["Location"] = f"/api/analytics/runs/{run.id}"
    return {
        "run_id": str(run.id),
        "status": run.status,
        "created_at": analytics_service._iso(run.created_at),
        "graph_version": run.graph_version,
    }


@router.get("/runs")
def list_runs(
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    status: Literal["queued", "running", "completed", "failed", "cancelled"] | None = Query(default=None),
    created_date: date | None = Query(default=None),
    duration: str | None = Query(default=None, max_length=40),
    tokens: str | None = Query(default=None, max_length=40),
    cost: str | None = Query(default=None, max_length=40),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("analytics:read")),
) -> dict:
    rows, total = analytics_service.list_runs(
        db,
        limit=limit,
        offset=offset,
        status=status,
        created_date=created_date,
        duration=duration,
        tokens=tokens,
        cost=cost,
    )
    return {
        "items": [analytics_service.serialize_run_summary(run) for run in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/runs/{run_id}")
def get_run(
    run_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("analytics:read")),
) -> dict:
    run = _run_or_404(db, run_id)
    evidence_count = analytics_service.get_evidence_count(db, run_id)
    quality = analytics_service.get_run_quality(db, run)
    per_agent = analytics_service.get_run_usage_per_agent(db, run)
    role = getattr(user.role, "value", user.role)
    return analytics_service.serialize_run_detail(
        run,
        evidence_count,
        quality=quality,
        per_agent=per_agent,
        include_trace_id=role == "admin",
    )


@router.get("/runs/{run_id}/events")
def list_run_events(
    run_id: uuid.UUID,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("analytics:read")),
) -> dict:
    _run_or_404(db, run_id)
    rows, total = analytics_service.list_run_events(db, run_id, limit=limit, offset=offset)
    return {
        "items": [analytics_service.serialize_run_event(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/runs/{run_id}/evidence")
def list_run_evidence(
    run_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("analytics:read")),
) -> dict:
    _run_or_404(db, run_id)
    rows = analytics_service.list_evidence(db, run_id)
    return {"items": [analytics_service.serialize_evidence_meta(row) for row in rows]}


@router.get("/runs/{run_id}/evidence/{evidence_id}")
def get_run_evidence(
    run_id: uuid.UUID,
    evidence_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("analytics:read")),
) -> dict:
    _run_or_404(db, run_id)
    row = analytics_service.get_evidence(db, run_id, evidence_id)
    if row is None:
        raise AppError(status_code=404, code="EVIDENCE_NOT_FOUND", message="The requested evidence was not found.")
    return analytics_service.serialize_evidence_detail(row)


@router.get("/runs/{run_id}/export")
def export_run(
    run_id: uuid.UUID,
    format: Literal["markdown"] = Query(default="markdown"),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("analytics:read")),
) -> Response:
    run = _run_or_404(db, run_id)
    if run.status != "completed" or not run.report_markdown:
        raise AppError(status_code=409, code="RUN_NOT_COMPLETED", message="The analytics run is not completed yet.")
    return Response(
        content=run.report_markdown,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="retail-vn-analysis-{run.id}.md"'},
    )


@router.post("/runs/{run_id}/cancel")
def cancel_run(
    run_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("analytics:run")),
) -> dict:
    run = _run_or_404(db, run_id)
    updated = analytics_service.cancel_run(db, run, user)
    return {"run_id": str(updated.id), "status": updated.status}
