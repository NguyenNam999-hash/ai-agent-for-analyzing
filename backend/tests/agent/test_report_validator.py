import copy

from app.analytics_agent.contracts import GOAL_KEYS
from app.analytics_agent.validator import validate_report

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


def _ok_goal():
    return {
        "status": "ok",
        "summary": "Kitchen is the leading category.",
        "findings": [
            {
                "text": "Revenue is 100 VND across 2 items.",
                "claims": [
                    {"evidence_id": "ev_0001", "path": "/data/items/0/revenue_vnd"},
                    {"evidence_id": "ev_0001", "path": "/data/item_count"},
                ],
            }
        ],
        "tables": [
            {"evidence_id": "ev_0001", "path": "/data/items", "caption": "Categories"}
        ],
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


def _question_report():
    goals = {key: _empty_goal() for key in GOAL_KEYS}
    goals["product_preferences"] = _ok_goal()
    return {
        "schema_version": "1.0",
        "mode": "question",
        "language": "en",
        "dataset_version": DATASET,
        "as_of_date": "2022-12-10",
        "executive_summary": [
            {
                "text": "Revenue is 100 VND across 2 items.",
                "claims": [
                    {"evidence_id": "ev_0001", "path": "/data/items/0/revenue_vnd"},
                    {"evidence_id": "ev_0001", "path": "/data/item_count"},
                ],
            }
        ],
        "goals": goals,
        "methodology_notes": [],
        "limitations": [],
    }


def _full_report():
    report = _question_report()
    report["mode"] = "full"
    report["goals"] = {key: _ok_goal() for key in GOAL_KEYS}
    report["limitations"] = ["This is a synthetic benchmark, not real Vietnamese consumer data."]
    return report


def _validate(report, mode="question"):
    return validate_report(
        report,
        run_mode=mode,
        language="en",
        dataset_version=DATASET,
        as_of_date="2022-12-10",
        evidence_by_id=_evidence(),
    )


def test_valid_question_and_full_reports_pass():
    question_doc, violations = _validate(_question_report())
    assert not violations and question_doc is not None
    full_doc, full_violations = _validate(_full_report(), mode="full")
    assert not full_violations and full_doc is not None


def test_requested_period_rejects_full_period_evidence():
    evidence = _evidence()
    evidence["ev_0001"]["payload"]["scope"] = {
        "dataset_version": DATASET,
        "date_from": "2020-12-01",
        "date_to": "2022-12-09",
    }
    report = _question_report()
    report["limitations"] = ["Requested period was clamped to 2021-04-01..2021-06-30."]
    doc, violations = validate_report(
        report,
        run_mode="question",
        language="en",
        dataset_version=DATASET,
        as_of_date="2022-12-10",
        evidence_by_id=evidence,
        requested_period={
            "date_from": "2021-04-01",
            "date_to": "2021-06-30",
            "requested_from": "2021-04-01",
            "requested_to": "2021-06-30",
            "clamped": False,
        },
    )
    assert doc is None
    assert any(item.code == "REPORT_SCOPE_MISMATCH" for item in violations)

    evidence["ev_0001"]["payload"]["scope"]["date_from"] = "2021-04-01"
    evidence["ev_0001"]["payload"]["scope"]["date_to"] = "2021-06-30"
    doc, violations = validate_report(
        report,
        run_mode="question",
        language="en",
        dataset_version=DATASET,
        as_of_date="2022-12-10",
        evidence_by_id=evidence,
        requested_period={
            "date_from": "2021-04-01",
            "date_to": "2021-06-30",
            "requested_from": "2021-04-01",
            "requested_to": "2021-06-30",
            "clamped": False,
        },
    )
    assert doc is not None and not violations


def test_clamped_requested_period_requires_limitation():
    evidence = _evidence()
    evidence["ev_0001"]["payload"]["scope"] = {
        "dataset_version": DATASET,
        "date_from": "2022-01-01",
        "date_to": "2022-12-09",
    }
    report = _question_report()
    period = {
        "date_from": "2022-01-01",
        "date_to": "2022-12-09",
        "requested_from": "2022-01-01",
        "requested_to": "2022-12-31",
        "clamped": True,
    }
    doc, violations = validate_report(
        report,
        run_mode="question",
        language="en",
        dataset_version=DATASET,
        as_of_date="2022-12-10",
        evidence_by_id=evidence,
        requested_period=period,
    )
    assert doc is None
    assert any(item.code == "REPORT_SCOPE_MISMATCH" for item in violations)

    report["limitations"] = ["Data is only available from 2022-01-01 to 2022-12-09."]
    doc, violations = validate_report(
        report,
        run_mode="question",
        language="en",
        dataset_version=DATASET,
        as_of_date="2022-12-10",
        evidence_by_id=evidence,
        requested_period=period,
    )
    assert doc is not None and not violations


def test_pii_output_is_rejected():
    for text in (
        "Contact an@example.com or customer_id: 42 for details.",
        "User role: ADMIN with username manager1.",
    ):
        report = _question_report()
        report["executive_summary"][0]["text"] = text
        doc, violations = validate_report(
            report,
            run_mode="question",
            language="en",
            dataset_version=DATASET,
            as_of_date="2022-12-10",
            evidence_by_id=_evidence(),
        )
        assert doc is None
        assert any(item.code == "GUARDRAIL_PII_BLOCKED" for item in violations)

    report = _question_report()
    evidence = _evidence()
    evidence["ev_0001"]["payload"]["data"]["items"] = [
        {"customer_id": 12345, "revenue_vnd": 100}
    ]
    report["goals"]["product_preferences"]["charts"][0]["label_field"] = "customer_id"
    doc, violations = validate_report(
        report,
        run_mode="question",
        language="en",
        dataset_version=DATASET,
        as_of_date="2022-12-10",
        evidence_by_id=evidence,
    )
    assert doc is None
    assert any(item.code == "GUARDRAIL_PII_BLOCKED" for item in violations)


def test_bad_evidence_path_is_rejected():
    report = _question_report()
    report["goals"]["product_preferences"]["findings"][0]["claims"][0]["path"] = "/data/missing/value"
    _, violations = _validate(report)
    assert any(v.code == "REPORT_EVIDENCE_INVALID" for v in violations)


def test_ungrounded_number_is_rejected():
    report = _question_report()
    report["goals"]["product_preferences"]["findings"][0]["text"] = "Revenue is 999 VND across 2 items."
    _, violations = _validate(report)
    assert any(v.code == "REPORT_UNGROUNDED_NUMBER" for v in violations)


def test_negative_evidence_value_matches_decline_magnitude():
    report = _question_report()
    goal = report["goals"]["product_preferences"]
    goal["findings"][0]["text"] = "Revenue changed by 3.71% across 2 items."
    goal["findings"][0]["claims"].append({"evidence_id": "ev_0001", "path": "/data/items/0/change_pct"})
    _, violations = _validate(report)
    assert not violations


def test_full_mode_requires_all_goals_and_caveat():
    report = _full_report()
    report["goals"]["market_basket"] = _empty_goal()
    _, violations = _validate(report, mode="full")
    assert any(v.code == "REPORT_GOAL_MISSING" for v in violations)

    report = _full_report()
    report["limitations"] = []
    _, violations = _validate(report, mode="full")
    assert any(v.code == "REPORT_MISSING_CAVEAT" for v in violations)


def test_table_must_reference_array_of_objects_and_chart_fields_exist():
    report = _question_report()
    report["goals"]["product_preferences"]["tables"][0]["path"] = "/data/total_revenue_vnd"
    _, violations = _validate(report)
    assert any(v.code == "REPORT_RENDER_SPEC_INVALID" for v in violations)

    report = _question_report()
    report["goals"]["product_preferences"]["charts"][0]["value_fields"] = ["does_not_exist"]
    _, violations = _validate(report)
    assert any(v.code == "REPORT_RENDER_SPEC_INVALID" for v in violations)


def test_fraud_assertion_pattern_is_rejected():
    report = _question_report()
    report["goals"]["product_preferences"]["findings"][0]["text"] = "This customer is fraud and revenue is 100 VND across 2 items."
    _, violations = _validate(report)
    assert any(v.code == "REPORT_UNSUPPORTED_CLAIM" for v in violations)
