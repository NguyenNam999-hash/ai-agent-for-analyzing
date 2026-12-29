from app.core.config import get_settings
from app.services import analytics_service
from app.db.models import AnalyticsRun
from tests.helpers import bearer, signup_and_login


def _fake_settings():
    base = get_settings()
    return base.model_copy(
        update={
            "agent_enabled": True,
            "llm_api_key": "test-key",
            "agent_database_url": "postgresql://retail_agent_ro:test@localhost:5432/app_db",
            "agent_max_active_runs_per_user": 1,
            "agent_max_runs_per_hour_per_user": 10,
        }
    )


def _patch_analytics(monkeypatch, queued=True):
    fake_settings = _fake_settings()
    created_workers = []

    monkeypatch.setattr(analytics_service, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(
        analytics_service,
        "check_dataset_ready",
        lambda settings=None: {
            "dataset_version": "retail_vn_online_retail_ii@1.0.0",
            "source_sha256": "x" * 64,
            "schema_version": "1.0",
            "clean_sales_rows": 1015072,
            "clean_invoice_count": 39517,
            "clean_revenue_vnd": 591028663200,
        },
    )
    monkeypatch.setattr(analytics_service, "spawn_worker", lambda run_id: created_workers.append(str(run_id)))
    return created_workers


def test_analytics_endpoints_require_auth(client):
    assert client.get("/api/analytics/dataset").status_code == 401
    assert client.get("/api/analytics/runs").status_code == 401
    assert client.post("/api/analytics/runs", json={"mode": "full"}).status_code == 401


def test_dataset_and_full_run_lifecycle(client, monkeypatch):
    created_workers = _patch_analytics(monkeypatch)
    token = signup_and_login(client)
    headers = bearer(token)

    dataset = client.get("/api/analytics/dataset", headers=headers)
    assert dataset.status_code == 200, dataset.text
    assert dataset.json()["dataset_version"] == "retail_vn_online_retail_ii@1.0.0"
    assert dataset.json()["model"]["id"] == "deepseek-v4.1-flash"

    created = client.post("/api/analytics/runs", headers=headers, json={"mode": "full", "language": "auto"})
    assert created.status_code == 202, created.text
    run_id = created.json()["run_id"]
    assert created.json()["status"] == "queued"
    assert created.headers["location"] == f"/api/analytics/runs/{run_id}"
    assert created_workers == [run_id]

    # Active-run limit: a second run is rejected while the first is queued.
    second = client.post("/api/analytics/runs", headers=headers, json={"mode": "question", "question": "Hi"})
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == "ACTIVE_RUN_LIMIT"

    listed = client.get("/api/analytics/runs", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    summary = listed.json()["items"][0]
    assert summary["run_id"] == run_id
    assert summary["duration_seconds"] is None
    assert summary["total_tokens"] == 0
    assert summary["cost_usd"] == 0

    filtered = client.get("/api/analytics/runs", params={"tokens": ">=0"}, headers=headers)
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    filtered = client.get("/api/analytics/runs", params={"duration": ">=0"}, headers=headers)
    assert filtered.json()["total"] == 0
    filtered = client.get("/api/analytics/runs", params={"cost": "=0"}, headers=headers)
    assert filtered.json()["total"] == 1
    from datetime import UTC, datetime

    today = datetime.now(UTC).date().isoformat()
    filtered = client.get("/api/analytics/runs", params={"created_date": today}, headers=headers)
    assert filtered.json()["total"] == 1
    filtered = client.get("/api/analytics/runs", params={"created_date": "1999-01-01"}, headers=headers)
    assert filtered.json()["total"] == 0
    bad_filter = client.get("/api/analytics/runs", params={"tokens": "abc"}, headers=headers)
    assert bad_filter.status_code == 422
    assert bad_filter.json()["detail"]["code"] == "INVALID_FILTER"

    detail = client.get(f"/api/analytics/runs/{run_id}", headers=headers)
    assert detail.status_code == 200
    body = detail.json()
    assert body["status"] == "queued"
    assert body["report"] is None and body["rendered"] is None
    assert body["question"].startswith("Analyze purchasing behavior for all six goals")

    assert client.get(f"/api/analytics/runs/{run_id}/evidence", headers=headers).json() == {"items": []}
    assert client.get(f"/api/analytics/runs/{run_id}/evidence/ev_9999", headers=headers).status_code == 404
    export = client.get(f"/api/analytics/runs/{run_id}/export?format=markdown", headers=headers)
    assert export.status_code == 409
    assert export.json()["detail"]["code"] == "RUN_NOT_COMPLETED"

    cancelled = client.post(f"/api/analytics/runs/{run_id}/cancel", headers=headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    again = client.post(f"/api/analytics/runs/{run_id}/cancel", headers=headers)
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "RUN_ALREADY_FINISHED"


def test_run_validation_and_question_mode_requirements(client, monkeypatch):
    _patch_analytics(monkeypatch)
    token = signup_and_login(client)
    headers = bearer(token)
    assert client.post("/api/analytics/runs", headers=headers, json={"mode": "question"}).status_code == 422
    assert client.post("/api/analytics/runs", headers=headers, json={"mode": "question", "question": "   "}).status_code == 422
    bad_extra = client.post("/api/analytics/runs", headers=headers, json={"mode": "full", "role": "admin"})
    assert bad_extra.status_code == 422
    assert bad_extra.json()["detail"]["code"] == "VALIDATION_ERROR"


def test_run_summary_handles_missing_metrics():
    from datetime import UTC, datetime

    base = {
        "id": "00000000-0000-0000-0000-000000000001",
        "created_by": "00000000-0000-0000-0000-000000000002",
        "mode": "question",
        "question": "Old report",
        "language": "en",
        "status": "completed",
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "started_at": None,
        "finished_at": None,
        "error_code": None,
        "input_tokens": None,
        "output_tokens": None,
        "cost_usd": None,
    }
    old_summary = analytics_service.serialize_run_summary(AnalyticsRun(**base))
    assert old_summary["duration_seconds"] is None
    assert old_summary["total_tokens"] is None
    assert old_summary["cost_usd"] is None

    priced_summary = analytics_service.serialize_run_summary(
        AnalyticsRun(
            **{
                **base,
                "started_at": datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC),
                "finished_at": datetime(2026, 1, 1, 0, 1, 30, tzinfo=UTC),
                "input_tokens": 1200,
                "output_tokens": 300,
                "cost_usd": 0.0042,
            }
        )
    )
    assert priced_summary["duration_seconds"] == 90
    assert priced_summary["total_tokens"] == 1500
    assert priced_summary["cost_usd"] == 0.0042


def test_evidence_ids_are_unique_across_runs(client, monkeypatch):
    from app.db.models import User
    from app.db.session import SessionLocal
    from app.services import analytics_service

    fake_settings = _fake_settings().model_copy(update={"agent_max_active_runs_per_user": 5})
    monkeypatch.setattr(analytics_service, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(
        analytics_service,
        "check_dataset_ready",
        lambda settings=None: {"dataset_version": "retail_vn_online_retail_ii@1.0.0"},
    )
    signup_and_login(client)
    with SessionLocal() as db:
        user = db.query(User).first()
        run_a = analytics_service.create_run(db, user, mode="question", question="First", language="en")
        run_b = analytics_service.create_run(db, user, mode="question", question="Second", language="en")
        run_a_id, run_b_id = run_a.id, run_b.id
        for run in (run_a, run_b):
            run.status = "running"
        db.commit()

    record = {
        "id": "ev_0001",
        "seq": 1,
        "tool_name": "run_sql",
        "arguments": {"sql": "SELECT 1"},
        "status": "ok",
        "error_code": None,
        "sql_hash": None,
        "payload": {"ok": True, "evidence_id": "ev_0001", "data": {"rows": [[1]]}},
        "row_count": 1,
        "truncated": False,
        "elapsed_ms": 1,
    }
    analytics_service._persist_evidence(str(run_a_id), record)
    analytics_service._persist_evidence(str(run_b_id), record)

    with SessionLocal() as db:
        evidence_a = analytics_service.get_evidence(db, run_a_id, "ev_0001")
        evidence_b = analytics_service.get_evidence(db, run_b_id, "ev_0001")
        assert evidence_a is not None and evidence_a.run_id == run_a_id
        assert evidence_b is not None and evidence_b.run_id == run_b_id
        assert evidence_a.id != evidence_b.id


def test_analytics_disabled_returns_503(client, monkeypatch):
    fake_settings = _fake_settings().model_copy(update={"agent_enabled": False})
    monkeypatch.setattr(analytics_service, "get_settings", lambda: fake_settings)
    token = signup_and_login(client)
    response = client.get("/api/analytics/dataset", headers=bearer(token))
    assert response.status_code == 503
    response_json = response.json()
    assert response_json["detail"]["code"] == "AGENT_DISABLED"


def test_dataset_architecture_v2_run_fields_quality_and_sanitized_events(client, monkeypatch):
    import json

    from app.db.models import AnalyticsEvidence, AnalyticsRunEvent, User
    from app.db.session import SessionLocal
    from app.analytics_agent.repository import append_run_event

    _patch_analytics(monkeypatch)
    token = signup_and_login(client)
    headers = bearer(token)

    dataset = client.get("/api/analytics/dataset", headers=headers)
    assert dataset.status_code == 200
    architecture = dataset.json()["architecture"]
    assert architecture == {
        "orchestrator": "langgraph_multi_agent",
        "graph_version": "graph-v2",
        "agents": ["data_analyst", "insight_generator", "report_generator", "quality_checker"],
        "guardrails_version": "guardrails-v2",
        "agents_version": "agents-v2",
    }

    created = client.post("/api/analytics/runs", headers=headers, json={"mode": "question", "question": "Which category leads revenue?"})
    assert created.status_code == 202, created.text
    assert created.json()["graph_version"] == "graph-v2"
    run_id = created.json()["run_id"]

    queued = client.get(f"/api/analytics/runs/{run_id}", headers=headers)
    assert queued.status_code == 200
    queued_body = queued.json()
    assert queued_body["stage"] == "queued"
    assert queued_body["current_agent"] is None
    assert queued_body["stage_label"] == "Queued"
    assert queued_body["versions"] == {
        "graph": "graph-v2",
        "agents": "agents-v2",
        "guardrails": "guardrails-v2",
        "prompt": "prompt-v2.4",
        "tools": "tools-v1",
    }
    assert queued_body["quality"] is None
    assert queued_body["usage"]["model_calls"] == 0
    assert queued_body["usage"]["repairs"] == 0
    assert queued_body["usage"]["followups"] == 0
    assert "trace_id" not in queued_body

    with SessionLocal() as db:
        run = analytics_service.get_run(db, __import__("uuid").UUID(run_id))
        assert run is not None
        run.status = "completed"
        run.current_agent = "finalize"
        run.model_call_count = 5
        run.repair_count = 1
        run.followup_count = 1
        run.quality_verdict = "pass"
        run.langfuse_trace_id = "trace-abc"
        run.report_markdown = "# Report"
        run.report_json = {"schema_version": "1.0"}
        run.rendered_json = {"schema_version": "1.0"}
        user = db.query(User).first()
        assert user is not None
        evidence = AnalyticsEvidence(
            id=analytics_service.metadata_uuid(run.id, "ev_0001"),
            run_id=run.id,
            seq=1,
            tool_name="product_preferences",
            arguments={},
            status="ok",
            error_code=None,
            sql_hash=None,
            payload={"ok": True, "evidence_id": "ev_0001", "data": {}},
            row_count=1,
            truncated=False,
            elapsed_ms=1,
            agent_name="data_analyst",
            node_name="data_analyst",
        )
        db.add(evidence)
        append_run_event(
            db,
            run.id,
            {
                "event_type": "quality_review",
                "node_name": "quality_checker",
                "agent_name": "quality_checker",
                "payload": {"verdict": "pass", "score": 92, "issue_count": 0},
            },
        )
        append_run_event(
            db,
            run.id,
            {
                "event_type": "guardrail_decision",
                "node_name": "data_analyst",
                "agent_name": "data_analyst",
                "code": "SQL_POLICY_VIOLATION",
                "decision": "repair",
                "severity": "error",
                "payload": {
                    "prompt": "hidden prompt",
                    "reasoning_content": "internal reasoning",
                    "site_url": "postgresql://user:password@localhost:5432/app",
                    "key": "sk-abcdefghijklmnop",
                    "boundary": "tool_pre",
                },
            },
        )
        raw_event = AnalyticsRunEvent(
            id=__import__("uuid").uuid4(),
            run_id=run.id,
            seq=3,
            event_type="node_completed",
            node_name="data_analyst",
            agent_name="data_analyst",
            code=None,
            decision=None,
            severity=None,
            payload={"prompt": "raw prompt", "reasoning_content": "hidden chain of thought"},
            elapsed_ms=3,
        )
        db.add(raw_event)
        db.commit()
        evidence_id = "ev_0001"

    detail = client.get(f"/api/analytics/runs/{run_id}", headers=headers)
    assert detail.status_code == 200
    body = detail.json()
    assert body["stage"] == "completed"
    assert body["current_agent"] == "finalize"
    assert body["stage_label"] == "Completed"
    assert body["quality"] == {"verdict": "pass", "score": 92, "issue_count": 0}
    assert body["usage"]["model_calls"] == 5
    assert body["usage"]["repairs"] == 1
    assert body["usage"]["followups"] == 1
    assert "trace_id" not in body

    with SessionLocal() as db:
        user = db.query(User).first()
        assert user is not None
        from app.core.permissions import Role

        user.role = Role.ADMIN
        db.commit()
    admin_login = client.post(
        "/api/auth/login",
        json={"email": "user@example.com", "password": "StrongPassword123!"},
    )
    assert admin_login.status_code == 200, admin_login.text
    admin_headers = bearer(admin_login.json()["access_token"])
    admin_detail = client.get(f"/api/analytics/runs/{run_id}", headers=admin_headers)
    assert admin_detail.status_code == 200
    assert admin_detail.json()["trace_id"] == "trace-abc"

    evidence_meta = client.get(f"/api/analytics/runs/{run_id}/evidence", headers=admin_headers)
    assert evidence_meta.status_code == 200
    meta = evidence_meta.json()["items"][0]
    assert meta["agent_name"] == "data_analyst"
    assert meta["node_name"] == "data_analyst"
    evidence_detail = client.get(
        f"/api/analytics/runs/{run_id}/evidence/{evidence_id}", headers=admin_headers
    )
    assert evidence_detail.status_code == 200
    assert evidence_detail.json()["agent_name"] == "data_analyst"
    assert evidence_detail.json()["node_name"] == "data_analyst"

    assert client.get(f"/api/analytics/runs/{run_id}/events").status_code == 401
    events = client.get(f"/api/analytics/runs/{run_id}/events", headers=admin_headers)
    assert events.status_code == 200
    events_body = events.json()
    assert events_body["total"] == 3
    assert events_body["limit"] == 100
    assert events_body["offset"] == 0
    assert [item["seq"] for item in events_body["items"]] == [1, 2, 3]
    assert events_body["items"][0]["event_type"] == "quality_review"
    assert events_body["items"][1]["payload"]["boundary"] == "tool_pre"
    raw_serialized = json.dumps(events_body)
    assert "hidden prompt" not in raw_serialized
    assert "internal reasoning" not in raw_serialized
    assert "hidden chain of thought" not in raw_serialized
    assert "postgresql://" not in raw_serialized
    assert "sk-abcdefghijklmnop" not in raw_serialized
    assert "prompt" not in raw_serialized
    assert "reasoning_content" not in raw_serialized

    page = client.get(f"/api/analytics/runs/{run_id}/events", params={"limit": 1, "offset": 1}, headers=admin_headers)
    assert page.status_code == 200
    assert page.json()["total"] == 3
    assert page.json()["limit"] == 1
    assert page.json()["offset"] == 1
    assert [item["seq"] for item in page.json()["items"]] == [2]
    newest = client.get(f"/api/analytics/runs/{run_id}/events", params={"limit": 2, "offset": 0}, headers=admin_headers)
    assert newest.status_code == 200
    assert newest.json()["total"] == 3
    assert [item["seq"] for item in newest.json()["items"]] == [2, 3]
    assert client.get(f"/api/analytics/runs/{__import__('uuid').uuid4()}/events", headers=admin_headers).status_code == 404


def test_v1_run_rows_remain_readable_exportable_and_have_empty_events(client, monkeypatch):
    import uuid
    from datetime import UTC, datetime

    from app.db.models import AnalyticsRun, User
    from app.db.session import SessionLocal

    _patch_analytics(monkeypatch)
    token = signup_and_login(client)
    headers = bearer(token)
    with SessionLocal() as db:
        user = db.query(User).first()
        assert user is not None
        legacy = AnalyticsRun(
            id=uuid.uuid4(),
            created_by=user.id,
            mode="question",
            question="Legacy question",
            language="en",
            status="completed",
            dataset_version="retail_vn_online_retail_ii@1.0.0",
            model_provider="opencode-go",
            model_id="deepseek-v4.1-flash",
            model_variant="low",
            prompt_version="prompt-v1",
            tools_version="tools-v1",
            report_schema_version="1.0",
            step_count=2,
            tool_call_count=1,
            input_tokens=10,
            cached_input_tokens=0,
            output_tokens=5,
            cost_usd=0,
            report_markdown="# Legacy report",
            created_at=datetime.now(UTC),
            finished_at=datetime.now(UTC),
        )
        db.add(legacy)
        db.commit()
        legacy_id = str(legacy.id)

    detail = client.get(f"/api/analytics/runs/{legacy_id}", headers=headers)
    assert detail.status_code == 200
    body = detail.json()
    assert body["stage"] == "completed"
    assert body["current_agent"] is None
    assert body["versions"]["graph"] is None
    assert body["versions"]["agents"] is None
    assert body["versions"]["guardrails"] is None
    assert body["quality"] is None
    assert body["usage"]["model_calls"] == 0
    assert "trace_id" not in body
    export = client.get(f"/api/analytics/runs/{legacy_id}/export?format=markdown", headers=headers)
    assert export.status_code == 200
    assert export.text == "# Legacy report"
    events = client.get(f"/api/analytics/runs/{legacy_id}/events", headers=headers)
    assert events.status_code == 200
    assert events.json()["items"] == []
    assert events.json()["total"] == 0
