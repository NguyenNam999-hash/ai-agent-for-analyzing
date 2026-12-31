from app.analytics_agent.contracts import GOAL_KEYS
from app.analytics_agent.guardrails import GuardrailContext
from app.analytics_agent.guardrails.evidence import (
    guard_evidence_citation,
    guard_persistence,
    guard_tool_result,
)
from app.analytics_agent.guardrails.model import guard_model_post, guard_model_pre
from app.analytics_agent.guardrails.tool import guard_tool_pre

DATASET = "retail_vn_online_retail_ii@1.0.0"


def _evidence():
    return {
        "ev_0001": {
            "id": "ev_0001",
            "run_id": "run-1",
            "status": "ok",
            "payload": {
                "ok": True,
                "evidence_id": "ev_0001",
                "tool": "product_preferences",
                "scope": {"dataset_version": DATASET},
                "data": {
                    "items": [{"name": "kitchen", "revenue_vnd": 100}],
                    "value": 100,
                },
                "meta": {},
            },
        }
    }


def _analysis():
    return {
        "schema_version": "1.0",
        "goal_status": {key: "ok" for key in GOAL_KEYS},
        "goal_evidence": {key: ["ev_0001"] for key in GOAL_KEYS},
        "used_evidence_ids": ["ev_0001"],
        "unavailable_reasons": {},
        "followup_requests": [],
    }


def test_model_pre_blocks_unknown_or_disallowed_agent_models_and_tools():
    ctx = GuardrailContext(
        allowed_model_aliases={
            "data_analyst": frozenset({"primary"}),
            "report_generator": frozenset({"primary"}),
            "insight_generator": frozenset({"primary"}),
        }
    )
    assert (
        guard_model_pre(
            ctx,
            {"agent": "data_analyst", "model_alias": "primary", "tool_names": ["product_preferences"]},
        ).decision
        == "allow"
    )
    assert (
        guard_model_pre(ctx, {"agent": "report_generator", "model_alias": "primary"}).decision
        == "allow"
    )

    unknown_agent = guard_model_pre(ctx, {"agent": "other_agent", "model_alias": "primary"})
    assert unknown_agent.decision == "block"
    assert unknown_agent.code == "MODEL_NOT_ALLOWED"

    wrong_model = guard_model_pre(
        ctx, {"agent": "data_analyst", "model_alias": "other", "tool_names": []}
    )
    assert wrong_model.decision == "block"
    assert wrong_model.code == "MODEL_NOT_ALLOWED"

    tool_on_non_analyst = guard_model_pre(
        ctx, {"agent": "insight_generator", "model_alias": "primary", "tool_names": ["run_sql"]}
    )
    assert tool_on_non_analyst.decision == "block"
    assert tool_on_non_analyst.code == "TOOL_NOT_ALLOWED_FOR_AGENT"


def test_model_post_checks_truncation_tools_content_and_ignores_reasoning():
    ctx = GuardrailContext(agent="data_analyst")
    assert (
        guard_model_post(
            ctx,
            {
                "agent": "data_analyst",
                "finish_reason": "stop",
                "tool_calls": [{"name": "product_preferences"}],
                "content": "ok",
            },
        ).decision
        == "allow"
    )

    truncated = guard_model_post(ctx, {"agent": "data_analyst", "finish_reason": "length"})
    assert truncated.decision == "repair"
    assert truncated.code == "MODEL_OUTPUT_TRUNCATED"

    disallowed = guard_model_post(
        ctx,
        {
            "agent": "quality_checker",
            "finish_reason": "tool_calls",
            "tool_calls": [{"name": "run_sql"}],
        },
    )
    assert disallowed.decision == "repair"
    assert disallowed.code == "TOOL_NOT_ALLOWED_FOR_AGENT"

    secret = guard_model_post(
        ctx,
        {
            "agent": "report_generator",
            "finish_reason": "stop",
            "content": "DSN is postgresql://app_user:secret@db/app_db",
        },
    )
    assert secret.decision == "block"
    assert secret.code == "GUARDRAIL_SECRET_LEAK_BLOCKED"

    cot = guard_model_post(
        ctx,
        {
            "agent": "report_generator",
            "finish_reason": "stop",
            "content": "internal reasoning: I will now write the report",
        },
    )
    assert cot.decision == "repair"
    assert cot.code == "GUARDRAIL_MODEL_OUTPUT_BLOCKED"

    reasoning_only = guard_model_post(
        ctx,
        {
            "agent": "data_analyst",
            "finish_reason": "stop",
            "content": "ok",
            "reasoning_content": "internal reasoning: secret chain",
        },
    )
    assert reasoning_only.decision == "allow"
    assert "reasoning_content" not in reasoning_only.metadata


def test_tool_pre_enforces_agent_allowlist_args_and_sql_policy():
    ctx = GuardrailContext()
    assert (
        guard_tool_pre(
            ctx, {"agent": "data_analyst", "tool": "product_preferences", "args": {"limit": 5}}
        ).decision
        == "allow"
    )
    assert (
        guard_tool_pre(
            ctx,
            {
                "agent": "data_analyst",
                "tool": "run_sql",
                "args": {"sql": "SELECT count(*) FROM retail_vn.v_sales_lines", "purpose": "test"},
            },
        ).decision
        == "allow"
    )
    assert (
        guard_tool_pre(
            ctx,
            {"agent": "data_analyst", "tool": "complete_analysis", "args": _analysis()},
        ).decision
        == "allow"
    )

    wrong_agent = guard_tool_pre(
        ctx, {"agent": "insight_generator", "tool": "product_preferences", "args": {}}
    )
    assert wrong_agent.decision == "block"
    assert wrong_agent.code == "TOOL_NOT_ALLOWED_FOR_AGENT"

    unknown_tool = guard_tool_pre(
        ctx, {"agent": "data_analyst", "tool": "not_a_tool", "args": {}}
    )
    assert unknown_tool.decision == "block"
    assert unknown_tool.code == "TOOL_NOT_FOUND"

    bad_args = guard_tool_pre(
        ctx, {"agent": "data_analyst", "tool": "product_preferences", "args": {"limit": 500}}
    )
    assert bad_args.decision == "repair"
    assert bad_args.code == "TOOL_INVALID_ARGS"

    bad_sql = guard_tool_pre(
        ctx,
        {
            "agent": "data_analyst",
            "tool": "run_sql",
            "args": {"sql": "DELETE FROM retail_vn.dim_products", "purpose": "test"},
        },
    )
    assert bad_sql.decision == "repair"
    assert bad_sql.code == "SQL_POLICY_VIOLATION"

    bad_analysis = guard_tool_pre(
        ctx,
        {"agent": "data_analyst", "tool": "complete_analysis", "args": {"unexpected": True}},
    )
    assert bad_analysis.decision == "repair"
    assert bad_analysis.code == "TOOL_INVALID_ARGS"


def test_evidence_citation_rejects_invalid_refs_and_shapes():
    ctx = GuardrailContext(run_id="run-1", evidence_by_id=_evidence(), dataset_version=DATASET)
    assert (
        guard_evidence_citation(
            ctx, {"evidence_id": "ev_0001", "path": "/data/items/0/revenue_vnd"}
        ).decision
        == "allow"
    )
    assert (
        guard_evidence_citation(
            ctx, {"evidence_id": "ev_0001", "path": "/data/items", "expect_array_objects": True}
        ).decision
        == "allow"
    )

    missing = guard_evidence_citation(ctx, {"evidence_id": "ev_9999", "path": "/data/value"})
    assert missing.decision == "repair"
    assert missing.code == "REPORT_EVIDENCE_INVALID"

    error_record = _evidence()
    error_record["ev_0001"]["status"] = "error"
    error_ctx = GuardrailContext(run_id="run-1", evidence_by_id=error_record)
    assert (
        guard_evidence_citation(error_ctx, {"evidence_id": "ev_0001", "path": "/data/value"}).code
        == "REPORT_EVIDENCE_INVALID"
    )

    wrong_run_record = _evidence()
    wrong_run_record["ev_0001"]["run_id"] = "run-other"
    wrong_run_ctx = GuardrailContext(run_id="run-1", evidence_by_id=wrong_run_record)
    assert (
        guard_evidence_citation(wrong_run_ctx, {"evidence_id": "ev_0001", "path": "/data/value"}).code
        == "REPORT_EVIDENCE_INVALID"
    )

    assert (
        guard_evidence_citation(ctx, {"evidence_id": "ev_0001", "path": "/args/sql"}).code
        == "REPORT_EVIDENCE_INVALID"
    )
    assert (
        guard_evidence_citation(ctx, {"evidence_id": "ev_0001", "path": "/data/items"}).code
        == "REPORT_EVIDENCE_INVALID"
    )
    assert (
        guard_evidence_citation(
            ctx, {"evidence_id": "ev_0001", "path": "/data/value", "expect_array_objects": True}
        ).code
        == "REPORT_RENDER_SPEC_INVALID"
    )

    mismatch_ctx = GuardrailContext(
        run_id="run-1", evidence_by_id=_evidence(), dataset_version="other@1.0.0"
    )
    mismatch = guard_evidence_citation(
        mismatch_ctx, {"evidence_id": "ev_0001", "path": "/data/value"}
    )
    assert mismatch.decision == "repair"
    assert mismatch.code == "GUARDRAIL_EVIDENCE_INVALID"


def test_tool_result_and_persistence_checks():
    ctx = GuardrailContext(dataset_version=DATASET, max_result_bytes=200)
    valid = {
        "ok": True,
        "evidence_id": "ev_0001",
        "tool": "product_preferences",
        "scope": {"dataset_version": DATASET},
        "data": {"value": 1},
        "meta": {},
    }
    assert guard_tool_result(ctx, valid).decision == "allow"
    assert (
        guard_tool_result(
            ctx, {"ok": False, "tool": "run_sql", "error": {"code": "SQL_TIMEOUT", "message": "slow"}}
        ).decision
        == "allow"
    )

    oversized = {**valid, "data": {"text": "x" * 500}}
    assert guard_tool_result(ctx, oversized).code == "SQL_RESULT_TOO_LARGE"

    missing_id = {**valid}
    missing_id.pop("evidence_id")
    assert guard_tool_result(ctx, missing_id).code == "GUARDRAIL_EVIDENCE_INVALID"

    malformed_error = {"ok": False, "tool": "run_sql", "error": {}}
    assert guard_tool_result(ctx, malformed_error).code == "GUARDRAIL_EVIDENCE_INVALID"

    wrong_scope = {**valid, "scope": {"dataset_version": "other@1.0.0"}}
    assert guard_tool_result(ctx, wrong_scope).code == "GUARDRAIL_EVIDENCE_INVALID"

    secret_result = {**valid, "data": {"dsn": "postgresql://u:p@host/db"}}
    leaked = guard_tool_result(ctx, secret_result)
    assert leaked.decision == "block"
    assert leaked.code == "GUARDRAIL_SECRET_LEAK_BLOCKED"

    assert guard_persistence(ctx, {"text": "safe"}).decision == "allow"
    assert guard_persistence(ctx, {"text": "postgresql://u:p@host/db"}).code == "GUARDRAIL_SECRET_LEAK_BLOCKED"
    cot = guard_persistence(ctx, {"text": "internal reasoning: hidden"})
    assert cot.decision == "block"
    assert cot.code == "GUARDRAIL_CONTENT_BLOCKED"
    assert guard_persistence(ctx, {"text": "x" * 500}).code == "GUARDRAIL_PERSISTENCE_INVALID"

    secret_ctx = GuardrailContext(secret_values=("supersecretvalue",))
    configured = guard_persistence(secret_ctx, {"text": "value supersecretvalue here"})
    assert configured.decision == "block"
    assert configured.code == "GUARDRAIL_SECRET_LEAK_BLOCKED"

    pii_result = {**valid, "data": {"columns": [{"name": "customer_id"}], "rows": [[12345]]}}
    pii_block = guard_tool_result(ctx, pii_result)
    assert pii_block.decision == "block"
    assert pii_block.code == "GUARDRAIL_PII_BLOCKED"

    pii_customers = {**valid, "data": {"customer_id": 12345, "customer_name": "Guest"}}
    assert guard_tool_result(ctx, pii_customers).decision == "block"
    assert guard_persistence(ctx, {"text": "email: an@example.com"}).code == "GUARDRAIL_PII_BLOCKED"
    assert guard_persistence(ctx, {"text": "customer_id: 42"}).code == "GUARDRAIL_PII_BLOCKED"
    assert guard_persistence(ctx, {"text": "role: MANAGER"}).code == "GUARDRAIL_PII_BLOCKED"
    assert (
        guard_tool_result(ctx, {**valid, "data": {"username": "manager1", "role": "MANAGER"}}).code
        == "GUARDRAIL_PII_BLOCKED"
    )
