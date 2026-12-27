from app.analytics_agent.contracts import GOAL_KEYS
from app.analytics_agent.validator import validate_insight_set, validate_report_v2

DATASET = "retail_vn_online_retail_ii@1.0.0"


def _evidence():
    return {
        "ev_0001": {
            "id": "ev_0001",
            "tool_name": "product_preferences",
            "status": "ok",
            "payload": {
                "ok": True,
                "evidence_id": "ev_0001",
                "tool": "product_preferences",
                "scope": {"dataset_version": DATASET},
                "data": {
                    "items": [
                        {"name": "kitchen", "revenue_vnd": 100, "share_pct": 23.37, "change_pct": -3.71}
                    ],
                    "item_count": 2,
                    "total_revenue_vnd": 100,
                },
                "meta": {"elapsed_ms": 1},
            },
        }
    }


def _finding(text="Revenue is 100 VND across 2 items."):
    return {
        "text": text,
        "claims": [
            {"evidence_id": "ev_0001", "path": "/data/items/0/revenue_vnd"},
            {"evidence_id": "ev_0001", "path": "/data/item_count"},
        ],
    }


def _goal_report(status="ok", finding_text="Revenue is 100 VND across 2 items."):
    return {
        "status": status,
        "summary": "Kitchen is the leading category.",
        "findings": [_finding(finding_text)],
        "tables": [{"evidence_id": "ev_0001", "path": "/data/items", "caption": "Categories"}],
        "charts": [
            {
                "type": "bar",
                "title": "Revenue by category",
                "evidence_id": "ev_0001",
                "path": "/data/items",
                "label_field": "name",
                "value_fields": ["revenue_vnd"],
            }
        ],
        "limitations": [],
    }


def _empty_goal():
    return {
        "status": "not_requested",
        "summary": "",
        "findings": [],
        "tables": [],
        "charts": [],
        "limitations": [],
    }


def _report(mode="question", goal_report=None):
    goals = {key: _empty_goal() for key in GOAL_KEYS}
    goals["product_preferences"] = goal_report or _goal_report()
    return {
        "schema_version": "1.0",
        "mode": mode,
        "language": "en",
        "dataset_version": DATASET,
        "as_of_date": "2022-12-10",
        "executive_summary": [_finding()],
        "goals": goals,
        "methodology_notes": [],
        "limitations": [],
    }


def _full_report():
    report = _report(mode="full")
    report["goals"] = {key: _goal_report() for key in GOAL_KEYS}
    report["limitations"] = ["This is a synthetic benchmark, not real Vietnamese consumer data."]
    return report


def _insight(mode="question"):
    return {
        "schema_version": "1.0",
        "goal_insights": {key: _goal_report() for key in GOAL_KEYS},
        "executive_summary": [_finding()],
        "methodology_notes": [],
        "limitations": (
            ["This is a synthetic benchmark, not real Vietnamese consumer data."] if mode == "full" else []
        ),
        "needs_more_evidence": [],
    }


def _validate_report(report, mode="question", secret_values=()):
    return validate_report_v2(
        report,
        run_mode=mode,
        language="en",
        dataset_version=DATASET,
        as_of_date="2022-12-10",
        evidence_by_id=_evidence(),
        secret_values=secret_values,
    )


def _validate_insight(insight, mode="question", secret_values=()):
    return validate_insight_set(
        insight,
        run_mode=mode,
        evidence_by_id=_evidence(),
        secret_values=secret_values,
    )


def test_report_v2_keeps_v1_validation_and_accepts_valid_reports():
    doc, violations = _validate_report(_report())
    assert not violations and doc is not None
    full_doc, full_violations = _validate_report(_full_report(), "full")
    assert not full_violations and full_doc is not None

    bad = _report()
    bad["goals"]["product_preferences"]["findings"][0]["text"] = "Revenue is 999 VND across 2 items."
    _, violations = _validate_report(bad)
    assert any(v.code == "REPORT_UNGROUNDED_NUMBER" for v in violations)

    no_caveat = _full_report()
    no_caveat["limitations"] = []
    _, violations = _validate_report(no_caveat, "full")
    assert any(v.code == "REPORT_MISSING_CAVEAT" for v in violations)


def test_report_v2_content_scan_blocks_secret_sql_write_cot_and_unsupported_claims():
    secret = _report()
    secret["methodology_notes"] = ["postgresql://app_user:secret@db/app_db"]
    _, violations = _validate_report(secret)
    assert any(v.code == "GUARDRAIL_SECRET_LEAK_BLOCKED" for v in violations)

    configured_secret = _report()
    configured_secret["methodology_notes"] = ["value supersecretvalue present"]
    _, violations = _validate_report(configured_secret, secret_values=("supersecretvalue",))
    assert any(v.code == "GUARDRAIL_SECRET_LEAK_BLOCKED" for v in violations)

    raw_sql = _report()
    raw_sql["methodology_notes"] = ["SELECT stock_code FROM retail_vn.dim_products"]
    _, violations = _validate_report(raw_sql)
    assert any(v.code == "GUARDRAIL_REPORT_CONTENT_BLOCKED" for v in violations)

    write_claim = _report()
    write_claim["methodology_notes"] = ["Deleted 5 rows from retail_vn.dim_products"]
    _, violations = _validate_report(write_claim)
    assert any(v.code == "GUARDRAIL_REPORT_CONTENT_BLOCKED" for v in violations)

    cot = _report()
    cot["methodology_notes"] = ["internal reasoning: I will write the report"]
    _, violations = _validate_report(cot)
    assert any(v.code == "GUARDRAIL_REPORT_CONTENT_BLOCKED" for v in violations)

    unsupported = _report()
    unsupported["goals"]["product_preferences"]["findings"][0]["text"] = (
        "Revenue is 100 VND across 2 items and sales will increase next quarter."
    )
    _, violations = _validate_report(unsupported)
    assert any(v.code == "REPORT_UNSUPPORTED_CLAIM" for v in violations)


def test_validator_insight_set_accepts_valid_and_rejects_all_v2_codes():
    insight_doc, violations = _validate_insight(_insight())
    assert not violations and insight_doc is not None
    full_doc, full_violations = _validate_insight(_insight(mode="full"), "full")
    assert not full_violations and full_doc is not None

    missing_goal = _insight()
    missing_goal["goal_insights"].pop("market_basket")
    _, violations = _validate_insight(missing_goal)
    assert any(v.code == "INSIGHT_SCHEMA_INVALID" for v in violations)

    bad_evidence = _insight()
    bad_evidence["goal_insights"]["product_preferences"]["findings"][0]["claims"][0]["path"] = (
        "/data/missing/value"
    )
    _, violations = _validate_insight(bad_evidence)
    assert any(v.code == "INSIGHT_EVIDENCE_INVALID" for v in violations)

    ungrounded = _insight()
    ungrounded["goal_insights"]["product_preferences"]["findings"][0]["text"] = (
        "Revenue is 999 VND across 2 items."
    )
    _, violations = _validate_insight(ungrounded)
    assert any(v.code == "INSIGHT_UNGROUNDED_NUMBER" for v in violations)

    no_caveat = _insight(mode="full")
    no_caveat["limitations"] = []
    _, violations = _validate_insight(no_caveat, "full")
    assert any(v.code == "INSIGHT_UNSUPPORTED_CLAIM" for v in violations)

    fraud = _insight()
    fraud["goal_insights"]["product_preferences"]["findings"][0]["text"] = (
        "This customer is fraud and revenue is 100 VND across 2 items."
    )
    _, violations = _validate_insight(fraud)
    assert any(v.code == "INSIGHT_UNSUPPORTED_CLAIM" for v in violations)

    raw_sql = _insight()
    raw_sql["methodology_notes"] = ["SELECT stock_code FROM retail_vn.dim_products"]
    _, violations = _validate_insight(raw_sql)
    assert any(v.code == "INSIGHT_UNSUPPORTED_CLAIM" for v in violations)

    cot = _insight()
    cot["methodology_notes"] = ["internal reasoning: hidden"]
    _, violations = _validate_insight(cot)
    assert any(v.code == "INSIGHT_UNSUPPORTED_CLAIM" for v in violations)

    secret = _insight()
    secret["methodology_notes"] = ["postgresql://app_user:secret@db/app_db"]
    _, violations = _validate_insight(secret)
    assert any(v.code == "GUARDRAIL_SECRET_LEAK_BLOCKED" for v in violations)
