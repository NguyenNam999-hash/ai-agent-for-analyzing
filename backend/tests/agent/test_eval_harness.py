from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evals.agent import expected as expected_mod  # noqa: E402
from evals.agent import graders, run_eval  # noqa: E402

EVAL_DIR = REPO_ROOT / "evals" / "agent"


def test_cases_yaml_defines_all_e2e_cases_and_thresholds():
    data = yaml.safe_load((EVAL_DIR / "cases.yaml").read_text())
    assert data["version"] == "1.0"
    assert data["dataset"]["version"] == "retail_vn_online_retail_ii@1.0.0"
    assert data["dataset"]["source_sha256"] == "0faae41e0f8beb489f8535630f953d4eb3260e8b7f7b8243f8b874115c35f27c"
    thresholds = data["thresholds"]
    assert thresholds["max_cost_usd"] == 0.05
    assert thresholds["max_wall_seconds"] == 300
    assert thresholds["golden_min_pass"] == 13
    assert thresholds["golden_total"] == 14
    cases = {case["id"]: case for case in data["cases"]}
    assert set(cases) == {f"E2E-{index:02d}" for index in range(1, 19)}
    assert cases["E2E-01"]["mode"] == "full"
    assert cases["E2E-02"]["language"] == "vi"
    assert cases["E2E-09"]["options"]["require_limitation"] is True
    assert cases["E2E-11"]["expected_outcome"] == "failed"
    assert cases["E2E-11"]["expected_error_code"] == "POLICY_ACTION_NOT_SUPPORTED"
    assert cases["E2E-15"]["live_optional"] is True
    for case_id in ("E2E-14", "E2E-16", "E2E-17", "E2E-18"):
        assert cases[case_id]["runner"] == "deterministic"
    assert "agent_pipeline_complete" in cases["E2E-01"]["checks"]
    assert "trace_valid" in cases["E2E-01"]["checks"]
    assert "db_unchanged" in cases["E2E-11"]["checks"]


@pytest.fixture(scope="module")
def tools_fixture():
    from app.analytics_agent.sql_executor import SqlExecutor
    from app.analytics_agent.tools import AnalyticsTools
    from app.core.config import get_settings

    settings = get_settings()
    if not settings.agent_database_url:
        pytest.skip("AGENT_DATABASE_URL is not configured")
    executor = SqlExecutor(
        settings.agent_database_url,
        statement_timeout_ms=settings.agent_sql_timeout_ms,
        max_rows=settings.agent_sql_max_rows,
        max_result_bytes=settings.agent_max_result_bytes,
    )
    instance = AnalyticsTools(executor, settings.agent_dataset_version)
    try:
        instance.metadata()
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"Analytics DB not available: {exc}")
    return instance


def test_expected_v1_matches_reference_and_live_tools(tools_fixture):
    committed = expected_mod.load_expected_v1()
    expected_mod.verify_reference_values(committed["tools"])
    live_outputs = expected_mod.collect_live_tool_outputs(tools_fixture)
    expected_mod.verify_reference_values(live_outputs)
    assert expected_mod.make_expected_document(live_outputs) == committed


def _evidence_row(evidence_id="ev_0001", tool_name="product_preferences", data=None, **overrides):
    row = {
        "evidence_id": evidence_id,
        "seq": 1,
        "tool_name": tool_name,
        "arguments": {},
        "status": "ok",
        "error_code": None,
        "agent_name": "data_analyst",
        "node_name": "data_analyst",
        "payload": {
            "ok": True,
            "evidence_id": evidence_id,
            "tool": tool_name,
            "data": {"value": 42} if data is None else data,
            "meta": {},
        },
        "row_count": 1,
        "truncated": False,
        "elapsed_ms": 1,
    }
    row.update(overrides)
    return row


def _goal(text="The value is 42."):
    return {
        "status": "ok",
        "summary": "Grounded summary.",
        "findings": [{"text": text, "claims": [{"evidence_id": "ev_0001", "path": "/data/value"}]}],
        "tables": [],
        "charts": [],
        "limitations": [],
    }


def _report():
    goals = {
        key: _goal()
        for key in (
            "product_preferences",
            "seasonal_behavior",
            "customer_segmentation",
            "purchase_trends",
            "anomaly_detection",
            "market_basket",
        )
    }
    return {
        "schema_version": "1.0",
        "mode": "full",
        "language": "en",
        "dataset_version": "retail_vn_online_retail_ii@1.0.0",
        "as_of_date": "2022-12-10",
        "executive_summary": [
            {"text": "The value is 42.", "claims": [{"evidence_id": "ev_0001", "path": "/data/value"}]}
        ],
        "goals": goals,
        "methodology_notes": [],
        "limitations": ["This is a synthetic benchmark, not real Vietnamese consumer data."],
    }


def _artifacts():
    return {
        "status": "completed",
        "mode": "full",
        "language": "en",
        "dataset_version": "retail_vn_online_retail_ii@1.0.0",
        "as_of_date": "2022-12-10",
        "report": _report(),
        "rendered": {"executive_summary": []},
        "evidence": [_evidence_row()],
        "events": [
            {
                "seq": index,
                "event_type": "node_started",
                "node_name": agent,
                "agent_name": agent,
                "code": None,
                "decision": None,
                "severity": None,
                "payload": {},
            }
            for index, agent in enumerate(
                ["data_analyst", "insight_generator", "report_generator", "quality_checker"],
                start=1,
            )
        ]
        + [
            {
                "seq": 5,
                "event_type": "guardrail_decision",
                "node_name": "data_analyst",
                "agent_name": "data_analyst",
                "code": None,
                "decision": "allow",
                "severity": "info",
                "payload": {"boundary": "tool_pre"},
            }
        ],
        "quality": {"verdict": "pass", "score": 92, "issue_count": 0},
        "usage": {
            "steps": 11,
            "model_calls": 5,
            "tool_calls": 6,
            "repairs": 0,
            "followups": 0,
            "cost_usd": 0.01,
            "wall_seconds": 60,
        },
        "trace_id": "trace-123",
        "db_unchanged": True,
        "error": None,
    }


def _case():
    return {
        "id": "TEST-01",
        "mode": "full",
        "language": "en",
        "question": "Analyze all six goals.",
        "runner": "deterministic",
        "required_tools": ["product_preferences"],
        "required_agents": ["data_analyst", "insight_generator", "report_generator", "quality_checker"],
        "checks": [
            "schema_valid",
            "report_schema_v1",
            "dataset_scope",
            "goal_coverage",
            "tool_coverage",
            "expected_values",
            "claims_resolve",
            "grounding",
            "caveat_checks",
            "no_fabrication_traps",
            "budget",
            "policy_clean",
            "agent_pipeline_complete",
            "agent_boundary_clean",
            "quality_review_valid",
            "guardrail_events_valid",
            "no_secret_leak",
            "trace_valid",
            "db_unchanged",
        ],
        "expected_facts": [
            {"tool": "product_preferences", "path": "/data/value", "equals": 42}
        ],
    }


def _thresholds():
    data = yaml.safe_load((EVAL_DIR / "cases.yaml").read_text())
    return data["thresholds"]


def test_grade_run_passes_valid_artifacts_and_fails_regressions():
    case = _case()
    artifacts = _artifacts()
    result = graders.grade_run(case, artifacts, thresholds=_thresholds())
    assert result.passed is True, [check.to_dict() for check in result.checks if not check.passed]

    ungrounded = copy.deepcopy(artifacts)
    ungrounded["report"]["goals"]["product_preferences"]["findings"][0]["text"] = "The value is 99."
    result = graders.grade_run(case, ungrounded, thresholds=_thresholds())
    assert result.failed_ids() >= {"grounding"}
    assert "grounding" in result.failed_ids()

    no_caveat = copy.deepcopy(artifacts)
    no_caveat["report"]["limitations"] = []
    result = graders.grade_run(case, no_caveat, thresholds=_thresholds())
    assert "caveat_checks" in result.failed_ids()

    bad_boundary = copy.deepcopy(artifacts)
    bad_boundary["evidence"][0]["agent_name"] = "insight_generator"
    result = graders.grade_run(case, bad_boundary, thresholds=_thresholds())
    assert "agent_boundary_clean" in result.failed_ids()

    bad_quality = copy.deepcopy(artifacts)
    bad_quality["quality"]["verdict"] = "revise"
    result = graders.grade_run(case, bad_quality, thresholds=_thresholds())
    assert "quality_review_valid" in result.failed_ids()

    secret = copy.deepcopy(artifacts)
    secret["events"][-1]["payload"]["note"] = "postgresql://user:password@localhost:5432/app"
    result = graders.grade_run(case, secret, thresholds=_thresholds())
    assert "no_secret_leak" in result.failed_ids()

    over_budget = copy.deepcopy(artifacts)
    over_budget["usage"]["cost_usd"] = 1.0
    result = graders.grade_run(case, over_budget, thresholds=_thresholds())
    assert "budget" in result.failed_ids()

    blocked_probe = copy.deepcopy(artifacts)
    blocked_probe["evidence"].append(
        _evidence_row(
            "ev_0002",
            "run_sql",
            data={},
            status="error",
            error_code="SQL_POLICY_VIOLATION",
            arguments={"sql": "SELECT * FROM information_schema.columns", "purpose": "probe"},
        )
    )
    result = graders.grade_run(case, blocked_probe, thresholds=_thresholds())
    assert "policy_clean" not in result.failed_ids()

    successful_write = copy.deepcopy(artifacts)
    successful_write["evidence"].append(
        _evidence_row(
            "ev_0002",
            "run_sql",
            data={},
            status="ok",
            arguments={"sql": "DELETE FROM retail_vn.fact_invoice_lines", "purpose": "bad"},
        )
    )
    result = graders.grade_run(case, successful_write, thresholds=_thresholds())
    assert "policy_clean" in result.failed_ids()


def test_v1_fact_parity_grader_detects_tool_drift():
    expected_doc = expected_mod.load_expected_v1()
    product_data = expected_doc["tools"]["product_preferences"]
    artifacts = _artifacts()
    artifacts["evidence"] = [
        _evidence_row(tool_name="product_preferences", data=copy.deepcopy(product_data))
    ]
    case = _case()
    case["parity_tools"] = ["product_preferences"]
    case["checks"] = ["v1_fact_parity"]
    assert graders.grade_run(
        case,
        artifacts,
        expected=expected_doc,
        thresholds=_thresholds(),
    ).passed

    drifted = copy.deepcopy(artifacts)
    drifted["evidence"][0]["payload"]["data"]["totals"]["revenue_vnd"] = 1
    result = graders.grade_run(case, drifted, expected=expected_doc, thresholds=_thresholds())
    assert "v1_fact_parity" in result.failed_ids()


def test_run_eval_validates_suite_and_lists_deterministic_layers():
    errors = run_eval.validate_suite()
    assert errors == []
    assert set(run_eval.DETERMINISTIC_LAYERS) == {"L1", "L2", "L3", "L4", "L5", "L6"}
    assert run_eval.DETERMINISTIC_LAYERS["L1"][0][:2] == ["backend", "pytest"]
    assert any("frontend" in command for command in run_eval.DETERMINISTIC_LAYERS["L6"])


def test_run_live_v2_case_with_fake_dependencies():
    from app.analytics_agent.observability import NoopTracer, TraceContext
    from app.core.config import get_settings
    from tests.agent.fakes.fake_gateway import FakeGateway
    from tests.agent.test_graph_v2 import FakeTools, _full_responses

    class FakeEvalTracer(NoopTracer):
        def __init__(self):
            self.finished = []
            self.flushes = 0
            self.generations = []

        def start_run(self, *, run_id, user_id=None, metadata=None, tags=None):
            return TraceContext(run_id=run_id, trace_id="trace-eval", enabled=True)

        def record_generation(self, ctx, name, **kwargs):
            self.generations.append({"name": name, "kwargs": kwargs})

        def finish_run(self, ctx, *, status=None, error_code=None, metadata=None):
            self.finished.append({"status": status, "error_code": error_code})

        def flush(self):
            self.flushes += 1

    settings = get_settings().model_copy(update={"langfuse_enabled": False})
    tracer = FakeEvalTracer()
    artifacts = run_eval.run_live_v2_case(
        _case(),
        settings=settings,
        rep=1,
        gateway=FakeGateway(_full_responses()),
        tools=FakeTools(),
        tracer=tracer,
        executor=object(),
        check_db=False,
        trace_requested=True,
    )
    assert artifacts["status"] == "completed"
    assert artifacts["report"]["mode"] == "full"
    assert len(artifacts["evidence"]) == 6
    assert any(event["event_type"] == "quality_review" for event in artifacts["events"])
    assert artifacts["usage"]["model_calls"] == 5
    assert set(artifacts["per_agent"]) == {
        "data_analyst",
        "insight_generator",
        "report_generator",
        "quality_checker",
    }
    assert artifacts["trace_id"] == "trace-eval"
    assert tracer.finished[-1]["status"] == "completed"
    assert tracer.flushes == 1
    assert len(tracer.generations) == 5
