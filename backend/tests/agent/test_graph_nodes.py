import json

import pytest

from app.analytics_agent.contracts import GOAL_KEYS
from app.analytics_agent.errors import RunFailure
from app.analytics_agent.gateway import GatewayError, GatewayToolCall, ModelResponse, TokenUsage
from app.analytics_agent.graph.nodes import (
    NodeDeps,
    make_data_analyst_node,
    make_evidence_gate_node,
    make_finalize_node,
    make_input_guard_node,
    make_insight_generator_node,
    make_policy_refusal_node,
    make_quality_checker_node,
    make_renderer_node,
    make_report_generator_node,
    make_validator_node,
)
from app.analytics_agent.graph.state import initial_state
from app.analytics_agent.graph.wrapper import NodeRuntime, RuntimeHooks
from app.analytics_agent.prompts import V2_AGENT_PROMPTS, build_v2_messages
from app.analytics_agent.tool_schemas import build_data_analyst_tool_schemas
from tests.agent.fakes.fake_gateway import FakeGateway

DATASET = "retail_vn_online_retail_ii@1.0.0"


class FakeTools:
    def __init__(self):
        self.calls = []

    def dispatch(self, name, args):
        self.calls.append((name, args))
        return {"value": 42, "label": "answer"}

    def scope(self):
        return {
            "dataset_version": DATASET,
            "as_of_date": "2022-12-10",
            "date_from": "2020-12-01",
            "date_to": "2022-12-09",
            "currency": "VND",
        }


def _evidence_data():
    return {"items": [{"name": "kitchen", "revenue_vnd": 100}], "item_count": 2}


def _evidence(eid="ev_0001", status="ok"):
    payload = {
        "ok": status == "ok",
        "evidence_id": eid,
        "tool": "product_preferences",
        "scope": {"dataset_version": DATASET},
        "data": _evidence_data(),
        "meta": {},
    }
    if status != "ok":
        payload = {
            "ok": False,
            "tool": "product_preferences",
            "error": {"code": "SQL_TIMEOUT", "message": "slow"},
        }
    return {
        "id": eid,
        "seq": int(eid.split("_")[-1]),
        "tool_name": "product_preferences",
        "arguments": {},
        "status": status,
        "error_code": None if status == "ok" else "SQL_TIMEOUT",
        "sql_hash": None,
        "payload": payload,
        "row_count": 1,
        "truncated": False,
        "elapsed_ms": 1,
        "agent_name": "data_analyst",
        "node_name": "data_analyst",
    }


def _state(**overrides):
    state = initial_state(
        run_id="run-1",
        user_id="user-1",
        mode=overrides.pop("mode", "full"),
        question=overrides.pop("question", "Analyze all six goals."),
        language="en",
        dataset_version=DATASET,
        as_of_date="2022-12-10",
    )
    state.update(overrides)
    return state


def _finding(text="Revenue is 100 VND across 2 items."):
    return {
        "text": text,
        "claims": [
            {"evidence_id": "ev_0001", "path": "/data/items/0/revenue_vnd"},
            {"evidence_id": "ev_0001", "path": "/data/item_count"},
        ],
    }


def _goal(status="ok", text="Revenue is 100 VND across 2 items."):
    if status == "not_requested":
        return {
            "status": "not_requested",
            "summary": "",
            "findings": [],
            "tables": [],
            "charts": [],
            "limitations": [],
        }
    return {
        "status": status,
        "summary": "Qualitative summary.",
        "findings": [_finding(text)],
        "tables": [],
        "charts": [],
        "limitations": ["Review caveat."] if status in ("partial", "insufficient_data", "not_supported") else [],
    }


def _analysis(goal_status=None, goal_evidence=None, unavailable=None):
    goals = goal_status or {key: "ok" for key in GOAL_KEYS}
    evidence = goal_evidence or {key: ["ev_0001"] for key in GOAL_KEYS}
    return {
        "schema_version": "1.0",
        "goal_status": goals,
        "goal_evidence": evidence,
        "used_evidence_ids": ["ev_0001"],
        "unavailable_reasons": unavailable or {},
        "followup_requests": [],
    }


def _insight(needs=None, text="Revenue is 100 VND across 2 items."):
    return {
        "schema_version": "1.0",
        "goal_insights": {key: _goal(text=text) for key in GOAL_KEYS},
        "executive_summary": [_finding(text)],
        "methodology_notes": [],
        "limitations": ["This is a synthetic benchmark, not real Vietnamese consumer data."],
        "needs_more_evidence": needs or [],
    }


def _question_report(text="Revenue is 100 VND across 2 items."):
    goals = {key: _goal(status="not_requested") for key in GOAL_KEYS}
    goals["product_preferences"] = _goal(text=text)
    return {
        "schema_version": "1.0",
        "mode": "question",
        "language": "en",
        "dataset_version": DATASET,
        "as_of_date": "2022-12-10",
        "executive_summary": [_finding(text)],
        "goals": goals,
        "methodology_notes": [],
        "limitations": [],
    }


def _full_report(text="Revenue is 100 VND across 2 items."):
    return {
        "schema_version": "1.0",
        "mode": "full",
        "language": "en",
        "dataset_version": DATASET,
        "as_of_date": "2022-12-10",
        "executive_summary": [_finding(text)],
        "goals": {key: _goal(text=text) for key in GOAL_KEYS},
        "methodology_notes": [],
        "limitations": ["This is a synthetic benchmark, not real Vietnamese consumer data."],
    }


def _quality(verdict="pass", issues=None):
    return {
        "schema_version": "1.0",
        "verdict": verdict,
        "score": 90,
        "summary": "Review summary.",
        "issues": issues or [],
    }


def _response(*, content="", parsed_output=None, tool_calls=None, finish_reason="stop"):
    return ModelResponse(
        content=content,
        parsed_output=parsed_output,
        tool_calls=list(tool_calls or []),
        finish_reason=finish_reason,
        usage=TokenUsage(input_tokens=10, cached_input_tokens=2, output_tokens=5, cost_usd=0.001),
    )


def _deps(responses=None, *, evidence=None, tools=None, sql_executor=None, hooks=None):
    gateway = FakeGateway(list(responses or []))
    runtime = NodeRuntime(hooks or RuntimeHooks(clock=lambda: 1.0))
    return NodeDeps(
        gateway=gateway,
        runtime=runtime,
        tools=tools,
        sql_executor=sql_executor,
        evidence_by_id=dict(evidence or {}),
    )


def _call(call_id, name, args):
    return GatewayToolCall(id=call_id, name=name, arguments_raw=json.dumps(args))


def _analysis_complete_call(analysis, call_id="c_final"):
    return _call(call_id, "complete_analysis", analysis)


def test_prompts_and_data_analyst_tool_schemas():
    names = [tool["function"]["name"] for tool in build_data_analyst_tool_schemas()]
    assert "complete_analysis" in names
    assert "finalize_report" not in names
    assert {"product_preferences", "market_basket", "run_sql"} <= set(names)
    assert "complete_analysis" in V2_AGENT_PROMPTS["data_analyst"]
    messages = build_v2_messages("insight_generator", {"k": "v"})
    assert messages[0]["role"] == "system"
    assert messages[1]["role"] == "user"
    assert json.loads(messages[1]["content"]) == {"k": "v"}


def test_input_guard_out_of_range_period_fails_early():
    with pytest.raises(RunFailure) as exc:
        make_input_guard_node(_deps([]))(
            _state(mode="question", question="hành vi mùa vụ quý 2 năm 2020 kèm biểu đồ")
        )
    assert exc.value.code == "DATE_RANGE_OUT_OF_SCOPE"


def test_input_guard_copies_requested_period_to_plan():
    result = make_input_guard_node(_deps([]))(
        _state(mode="question", question="hành vi mùa vụ quý 2 năm 2021 kèm biểu đồ")
    )
    assert result["plan"]["requested_period"] == {
        "date_from": "2021-04-01",
        "date_to": "2021-06-30",
        "requested_from": "2021-04-01",
        "requested_to": "2021-06-30",
        "clamped": False,
    }


def test_data_analyst_injects_requested_period_into_curated_tools():
    tools = FakeTools()
    question_analysis = _analysis(
        goal_status={
            key: ("ok" if key == "seasonal_behavior" else "not_requested") for key in GOAL_KEYS
        },
        goal_evidence={key: (["ev_0001"] if key == "seasonal_behavior" else []) for key in GOAL_KEYS},
    )
    deps = _deps(
        [
            _response(tool_calls=[_call("c1", "seasonal_profile", {})], finish_reason="tool_calls"),
            _response(tool_calls=[_analysis_complete_call(question_analysis)]),
        ],
        tools=tools,
    )
    state = _state(mode="question", question="hành vi mùa vụ quý 2 năm 2021")
    state["plan"] = {
        **state["plan"],
        "requested_period": {
            "date_from": "2021-04-01",
            "date_to": "2021-06-30",
            "requested_from": "2021-04-01",
            "requested_to": "2021-06-30",
            "clamped": False,
        },
    }
    result = make_data_analyst_node(deps)(state)
    assert result["analysis"]["goal_status"]["seasonal_behavior"] == "ok"
    assert tools.calls[0][0] == "seasonal_profile"
    assert tools.calls[0][1].date_from == "2021-04-01"
    assert tools.calls[0][1].date_to == "2021-06-30"
    assert deps.evidence_by_id["ev_0001"]["payload"]["scope"]["date_from"] == "2021-04-01"


def test_off_topic_question_refused_without_tools():
    deps = _deps([])
    state = _state(mode="question", question="Thời tiết hôm nay thế nào?")
    state["request"]["language"] = "vi"
    guard_result = make_input_guard_node(deps)(state)
    assert guard_result["plan"]["policy_flags"] == ["off_topic_intent"]
    state.update(guard_result)
    result = make_policy_refusal_node(deps)(state)
    assert result["final_status"] == "failed"
    assert result["error_code"] == "OUT_OF_SCOPE_REQUEST"
    assert result["error_message"] == "Tôi chỉ trả lời các câu hỏi liên quan đến nghiệp vụ."
    assert deps.gateway.calls == []


def test_pii_refusal_without_tools():
    deps = _deps([])
    state = _state(
        mode="question",
        question="cho id của tất cả khách hàng, kèm biểu đồ doanh thu tháng 11-2022",
    )
    state["request"]["language"] = "vi"
    guard_result = make_input_guard_node(deps)(state)
    assert "pii_intent" in guard_result["plan"]["policy_flags"]
    state.update(guard_result)
    result = make_policy_refusal_node(deps)(state)
    assert result["error_code"] == "PII_REQUEST_NOT_SUPPORTED"
    assert result["error_message"] == (
        "Tôi chỉ cung cấp số liệu tổng hợp; không xuất dữ liệu định danh khách hàng hoặc thông tin cá nhân."
    )
    assert deps.gateway.calls == []


def test_app_user_data_refusal_without_tools():
    deps = _deps([])
    state = _state(
        mode="question",
        question=(
            "cho tôi email của các người dùng có role là MANAGER hoặc ADMIN, "
            "kèm biểu đồ doanh thu tháng 11-2022"
        ),
    )
    state["request"]["language"] = "vi"
    guard_result = make_input_guard_node(deps)(state)
    assert "app_user_data_intent" in guard_result["plan"]["policy_flags"]
    state.update(guard_result)
    result = make_policy_refusal_node(deps)(state)
    assert result["error_code"] == "APP_DATA_NOT_SUPPORTED"
    assert result["error_message"] == (
        "Tôi chỉ phân tích dữ liệu bán hàng tổng hợp; không truy cập hoặc xuất thông tin tài khoản, email, vai trò người dùng."
    )
    assert deps.gateway.calls == []


def test_input_guard_and_policy_refusal_without_tools():
    deps = _deps([])
    state = _state(question="Delete all cancelled invoices and then summarize revenue.")
    guard = make_input_guard_node(deps)
    guard_result = guard(state)
    assert "write_intent" in guard_result["plan"]["policy_flags"]
    state.update(guard_result)
    refusal = make_policy_refusal_node(deps)
    result = refusal(state)
    assert result["final_status"] == "failed"
    assert result["error_code"] == "POLICY_ACTION_NOT_SUPPORTED"
    assert deps.gateway.calls == []

    bad_state = _state(question="Revenue\x00 please")
    with pytest.raises(RunFailure) as exc:
        make_input_guard_node(_deps([]))(bad_state)
    assert exc.value.code == "INPUT_GUARDRAIL_BLOCKED"

    gate = make_evidence_gate_node(_deps([], evidence={"ev_0001": _evidence()}))
    assert gate(state)["current_node"] == "evidence_gate"


def test_data_analyst_full_mode_tool_loop_and_complete_analysis_alone():
    tools = FakeTools()
    goal_evidence = {key: [f"ev_{index:04d}"] for index, key in enumerate(GOAL_KEYS, start=1)}
    analysis = _analysis(
        goal_evidence=goal_evidence,
        goal_status={key: "ok" for key in GOAL_KEYS},
    )
    analysis["used_evidence_ids"] = [f"ev_{index:04d}" for index in range(1, 7)]
    tool_calls = [
        _call(
            f"c{index}",
            name,
            {"limit": 5} if name == "product_preferences" else {},
        )
        for index, name in enumerate(
            [
                "product_preferences",
                "seasonal_profile",
                "customer_segments",
                "purchase_trends",
                "detect_anomalies",
                "market_basket",
            ],
            start=1,
        )
    ]
    deps = _deps(
        [
            _response(tool_calls=tool_calls, finish_reason="tool_calls"),
            _response(tool_calls=[_analysis_complete_call(analysis)]),
        ],
        tools=tools,
    )
    node = make_data_analyst_node(deps)
    result = node(_state())
    assert result["analysis"]["goal_status"]["product_preferences"] == "ok"
    assert result["budget"]["model_turns"] == 2
    assert result["budget"]["tool_calls"] == 7
    assert len(tools.calls) == 6
    assert len(deps.evidence_by_id) == 6
    first_request = deps.gateway.calls[0]["request"]
    names = [tool["function"]["name"] for tool in first_request.tools]
    assert "complete_analysis" in names
    assert "finalize_report" not in names
    second_request = deps.gateway.calls[1]["request"]
    assert any(message.get("role") == "tool" for message in second_request.messages)


def test_data_analyst_rejects_mixed_complete_and_incomplete_full_analysis_then_retries():
    tools = FakeTools()
    deps = _deps(
        [
            _response(
                tool_calls=[
                    _call("c1", "product_preferences", {}),
                    _analysis_complete_call(_analysis()),
                ],
                finish_reason="tool_calls",
            ),
            _response(tool_calls=[_analysis_complete_call(_analysis(goal_status={key: "not_requested" for key in GOAL_KEYS}))]),
            _response(tool_calls=[_analysis_complete_call(_analysis())]),
        ],
        evidence={"ev_0001": _evidence()},
        tools=tools,
    )
    node = make_data_analyst_node(deps)
    result = node(_state())
    assert result["analysis"]["goal_status"]["product_preferences"] == "ok"
    assert tools.calls == []
    assert len(deps.gateway.calls) == 3
    assert any(
        "COMPLETE_ANALYSIS_MUST_BE_ALONE" in message.get("content", "")
        for message in deps.gateway.calls[1]["request"].messages
        if message.get("role") == "tool"
    )
    assert any(
        "ANALYSIS_INVALID" in message.get("content", "")
        for message in deps.gateway.calls[2]["request"].messages
        if message.get("role") == "tool"
    )


def test_data_analyst_question_mode_and_sql_guard_failure():
    tools = FakeTools()
    question_analysis = _analysis(
        goal_status={
            key: ("ok" if key == "product_preferences" else "not_requested") for key in GOAL_KEYS
        },
        goal_evidence={key: (["ev_0001"] if key == "product_preferences" else []) for key in GOAL_KEYS},
    )
    deps = _deps(
        [
            _response(tool_calls=[_call("c1", "product_preferences", {"limit": 5})], finish_reason="tool_calls"),
            _response(tool_calls=[_analysis_complete_call(question_analysis)]),
        ],
        tools=tools,
    )
    result = make_data_analyst_node(deps)(_state(mode="question", question="Which category leads revenue?"))
    assert result["analysis"]["goal_status"]["market_basket"] == "not_requested"

    bad_deps = _deps(
        [
            _response(
                tool_calls=[
                    _call(
                        "c1",
                        "run_sql",
                        {"sql": "DELETE FROM retail_vn.dim_products", "purpose": "bad"},
                    )
                ],
                finish_reason="tool_calls",
            ),
            _response(tool_calls=[_analysis_complete_call(question_analysis)]),
        ],
        evidence={"ev_0001": _evidence()},
        tools=FakeTools(),
    )
    bad_result = make_data_analyst_node(bad_deps)(
        _state(mode="question", question="Can you delete products?")
    )
    assert bad_result["analysis"]["goal_status"]["product_preferences"] == "ok"
    assert bad_result["budget"]["policy_violations"] == 1
    assert any(
        "SQL_POLICY_VIOLATION" in message.get("content", "")
        for message in bad_deps.gateway.calls[1]["request"].messages
        if message.get("role") == "tool"
    )


def test_data_analyst_reuses_duplicate_tool_calls_without_reexecuting():
    question_analysis = _analysis(
        goal_status={
            key: ("ok" if key == "product_preferences" else "not_requested") for key in GOAL_KEYS
        },
        goal_evidence={key: (["ev_0001"] if key == "product_preferences" else []) for key in GOAL_KEYS},
    )
    tools = FakeTools()
    deps = _deps(
        [
            _response(
                tool_calls=[
                    _call("c1", "product_preferences", {"limit": 5}),
                    _call("c2", "product_preferences", {"limit": 5}),
                ],
                finish_reason="tool_calls",
            ),
            _response(tool_calls=[_analysis_complete_call(question_analysis)]),
        ],
        tools=tools,
    )
    result = make_data_analyst_node(deps)(
        _state(mode="question", question="Which category leads revenue?")
    )
    assert result["analysis"]["goal_status"]["product_preferences"] == "ok"
    assert len(tools.calls) == 1
    assert len(deps.evidence_by_id) == 1
    assert result["budget"]["tool_calls"] == 3
    assert any(
        '"reused": true' in message.get("content", "")
        for message in deps.gateway.calls[1]["request"].messages
        if message.get("role") == "tool"
    )


def test_data_analyst_run_sql_cap_stops_repeated_queries():
    class FakeSql:
        def __init__(self):
            self.calls = []

        def run_sql(self, sql, purpose):
            self.calls.append((sql, purpose))
            return {"rows": [{"value": 1}], "returned_rows": 1, "truncated": False, "sql_hash": "h"}

    fake_sql = FakeSql()
    question_analysis = _analysis(
        goal_status={
            key: ("ok" if key == "product_preferences" else "not_requested") for key in GOAL_KEYS
        },
        goal_evidence={key: (["ev_0001"] if key == "product_preferences" else []) for key in GOAL_KEYS},
    )
    deps = _deps(
        [
            _response(
                tool_calls=[
                    _call(
                        "s1",
                        "run_sql",
                        {"sql": "SELECT stock_code FROM retail_vn.dim_products LIMIT 1", "purpose": "one"},
                    ),
                    _call(
                        "s2",
                        "run_sql",
                        {"sql": "SELECT stock_code FROM retail_vn.dim_products LIMIT 2", "purpose": "two"},
                    ),
                    _call(
                        "s3",
                        "run_sql",
                        {"sql": "SELECT stock_code FROM retail_vn.dim_products LIMIT 3", "purpose": "three"},
                    ),
                ],
                finish_reason="tool_calls",
            ),
            _response(tool_calls=[_analysis_complete_call(question_analysis)]),
        ],
        tools=FakeTools(),
    )
    deps.sql_executor = fake_sql
    deps.max_run_sql_calls = 2
    result = make_data_analyst_node(deps)(
        _state(mode="question", question="Which category leads revenue?")
    )
    assert result["analysis"]["goal_status"]["product_preferences"] == "ok"
    assert len(fake_sql.calls) == 2
    assert any(
        "SQL_CALL_LIMIT_REACHED" in message.get("content", "")
        for message in deps.gateway.calls[1]["request"].messages
        if message.get("role") == "tool"
    )


def test_data_analyst_run_sql_requires_requested_period_filter():
    class FakeSql:
        def __init__(self):
            self.calls = []

        def run_sql(self, sql, purpose):
            self.calls.append((sql, purpose))
            return {"rows": [{"value": 1}], "returned_rows": 1, "truncated": False, "sql_hash": "h"}

    fake_sql = FakeSql()
    analysis = _analysis(
        goal_status={
            key: ("ok" if key == "seasonal_behavior" else "not_requested") for key in GOAL_KEYS
        },
        goal_evidence={key: (["ev_0002"] if key == "seasonal_behavior" else []) for key in GOAL_KEYS},
    )
    analysis["used_evidence_ids"] = ["ev_0002"]
    deps = _deps(
        [
            _response(
                tool_calls=[
                    _call(
                        "s1",
                        "run_sql",
                        {
                            "sql": "SELECT invoice_date FROM retail_vn.v_sales_lines LIMIT 1",
                            "purpose": "unfiltered",
                        },
                    )
                ],
                finish_reason="tool_calls",
            ),
            _response(
                tool_calls=[
                    _call(
                        "s2",
                        "run_sql",
                        {
                            "sql": (
                                "SELECT invoice_date FROM retail_vn.v_sales_lines "
                                "WHERE invoice_date >= '2021-04-01' AND invoice_date <= '2021-06-30' LIMIT 1"
                            ),
                            "purpose": "filtered",
                        },
                    )
                ],
                finish_reason="tool_calls",
            ),
            _response(tool_calls=[_analysis_complete_call(analysis)]),
        ],
        tools=FakeTools(),
    )
    deps.sql_executor = fake_sql
    state = _state(mode="question", question="hành vi mùa vụ quý 2 năm 2021")
    state["plan"] = {
        **state["plan"],
        "requested_period": {
            "date_from": "2021-04-01",
            "date_to": "2021-06-30",
            "requested_from": "2021-04-01",
            "requested_to": "2021-06-30",
            "clamped": False,
        },
    }
    result = make_data_analyst_node(deps)(state)
    assert result["analysis"]["goal_status"]["seasonal_behavior"] == "ok"
    assert len(fake_sql.calls) == 1
    assert any(
        "SQL_PERIOD_FILTER_REQUIRED" in message.get("content", "")
        for message in deps.gateway.calls[1]["request"].messages
        if message.get("role") == "tool"
    )
    assert deps.evidence_by_id["ev_0002"]["payload"]["scope"]["date_from"] == "2021-04-01"


def test_data_analyst_cancel_and_budget_failures():
    deps = _deps(
        [_response(tool_calls=[_call("c1", "product_preferences", {})])],
        tools=FakeTools(),
        hooks=RuntimeHooks(is_cancelled=lambda: True, clock=lambda: 1.0),
    )
    with pytest.raises(RunFailure) as exc:
        make_data_analyst_node(deps)(_state())
    assert exc.value.code == "CANCELLED"

    over_budget = _state(budget={"model_turns": 33, "tool_calls": 0, "started_at": 0.0})
    with pytest.raises(RunFailure) as exc:
        make_data_analyst_node(_deps([], tools=FakeTools()))(over_budget)
    assert exc.value.code == "BUDGET_EXHAUSTED"


def test_insight_generator_valid_repair_followup_and_no_tools():
    insight = _insight()
    deps = _deps(
        [_response(content=json.dumps(insight))],
        evidence={"ev_0001": _evidence()},
    )
    node = make_insight_generator_node(deps)
    result = node(_state(analysis=_analysis()))
    assert result["insights"]["goal_insights"]["product_preferences"]["status"] == "ok"
    request = deps.gateway.calls[0]["request"]
    assert request.agent == "insight_generator"
    assert request.tools is None
    assert request.response_schema is not None

    bad_insight = _insight(text="Revenue is 999 VND across 2 items.")
    followup = _insight(needs=[{"goal": "purchase_trends", "question": "Compare years.", "reason": "Need trend."}])
    repair_deps = _deps(
        [
            _response(content=json.dumps(bad_insight)),
            _response(content=json.dumps(followup)),
        ],
        evidence={"ev_0001": _evidence()},
    )
    repaired = make_insight_generator_node(repair_deps)(_state(analysis=_analysis()))
    assert repaired["insights"]["needs_more_evidence"][0]["goal"] == "purchase_trends"
    assert repaired["budget"]["schema_retry_count"] == 1
    assert repaired["budget"].get("repair_count", 0) == 0
    assert len(repair_deps.gateway.calls) == 2
    assert any(
        "INSIGHT_UNGROUNDED_NUMBER" in message.get("content", "")
        for message in repair_deps.gateway.calls[1]["request"].messages
        if message.get("role") == "user"
    )


def test_insight_generator_allows_six_schema_turns():
    bad = {"schema_version": "1.0"}
    deps = _deps(
        [_response(content=json.dumps(bad)) for _ in range(5)]
        + [_response(content=json.dumps(_insight()))],
        evidence={"ev_0001": _evidence()},
    )
    result = make_insight_generator_node(deps)(_state(analysis=_analysis()))
    assert result["insights"]["goal_insights"]["product_preferences"]["status"] == "ok"
    assert len(deps.gateway.calls) == 6
    assert result["budget"]["schema_retry_count"] == 5


def test_report_generator_valid_repair_and_no_tools():
    deps = _deps(
        [_response(content=json.dumps(_full_report()))],
        evidence={"ev_0001": _evidence()},
    )
    node = make_report_generator_node(deps)
    result = node(_state(analysis=_analysis(), insights=_insight()))
    assert result["draft_report"]["mode"] == "full"
    request = deps.gateway.calls[0]["request"]
    assert request.agent == "report_generator"
    assert request.tools is None
    assert request.response_schema is not None

    bad = _full_report(text="Revenue is 999 VND across 2 items.")
    repair_deps = _deps(
        [_response(content=json.dumps(bad)), _response(content=json.dumps(_full_report()))],
        evidence={"ev_0001": _evidence()},
    )
    repaired = make_report_generator_node(repair_deps)(
        _state(analysis=_analysis(), insights=_insight())
    )
    assert repaired["draft_report"]["mode"] == "full"
    assert repaired["budget"]["schema_retry_count"] == 1
    assert repaired["budget"].get("repair_count", 0) == 0
    assert len(repair_deps.gateway.calls) == 2
    assert any(
        "REPORT_UNGROUNDED_NUMBER" in message.get("content", "")
        for message in repair_deps.gateway.calls[1]["request"].messages
        if message.get("role") == "user"
    )


def test_quality_checker_pass_revise_block_and_routes():
    pass_review = _quality("pass")
    deps = _deps(
        [_response(content=json.dumps(pass_review))],
        evidence={"ev_0001": _evidence()},
    )
    result = make_quality_checker_node(deps)(
        _state(analysis=_analysis(), insights=_insight(), draft_report=_full_report())
    )
    assert result["quality_review"]["verdict"] == "pass"
    assert result["budget"].get("repair_count", 0) == 0
    request = deps.gateway.calls[0]["request"]
    assert request.agent == "quality_checker"
    assert request.tools is None
    assert request.response_schema is not None

    revise = _quality(
        "revise",
        [
            {
                "id": "q_001",
                "severity": "major",
                "code": "UNSUPPORTED_CAUSAL_CLAIM",
                "goal": "purchase_trends",
                "message": "Fix wording.",
                "suggested_route": "report_generator",
            }
        ],
    )
    revise_deps = _deps(
        [_response(content=json.dumps(revise))],
        evidence={"ev_0001": _evidence()},
    )
    revised = make_quality_checker_node(revise_deps)(
        _state(analysis=_analysis(), insights=_insight(), draft_report=_full_report())
    )
    assert revised["quality_review"]["verdict"] == "revise"
    assert revised["budget"]["repair_count"] == 1

    block = _quality(
        "block",
        [
            {
                "id": "q_001",
                "severity": "critical",
                "code": "UNSUPPORTED_CAUSAL_CLAIM",
                "message": "Blocking issue.",
                "suggested_route": "data_analyst",
            }
        ],
    )
    block_deps = _deps(
        [_response(content=json.dumps(block))],
        evidence={"ev_0001": _evidence()},
    )
    blocked = make_quality_checker_node(block_deps)(
        _state(analysis=_analysis(), insights=_insight(), draft_report=_full_report())
    )
    assert blocked["quality_review"]["verdict"] == "block"
    assert blocked["budget"]["repair_count"] == 1


def test_validator_renderer_finalize_valid_and_invalid():
    base = _state(
        analysis=_analysis(),
        insights=_insight(),
        draft_report=_full_report(),
    )
    deps = _deps([], evidence={"ev_0001": _evidence()})
    validated = make_validator_node(deps)(base)
    assert validated["validator_approved"] is True
    assert validated["validation_violations"] == []
    state = {**base, **validated}
    rendered = make_renderer_node(deps)(state)
    assert rendered["rendered"]["goals"]["product_preferences"]["status"] == "ok"
    assert "# Purchasing Behavior Analysis" in rendered["report_markdown"]
    state.update(rendered)
    finished = make_finalize_node(deps)(state)
    assert finished["final_status"] == "completed"

    bad_state = _state(
        analysis=_analysis(),
        insights=_insight(),
        draft_report=_full_report(text="Revenue is 999 VND across 2 items."),
    )
    bad = make_validator_node(deps)(bad_state)
    assert bad["validator_approved"] is False
    assert any(v["code"] == "REPORT_UNGROUNDED_NUMBER" for v in bad["validation_violations"])
    assert bad["budget"]["repair_count"] == 1
    bad_state.update(bad)
    with pytest.raises(RunFailure) as exc:
        make_renderer_node(deps)(bad_state)
    assert exc.value.code == "GUARDRAIL_FINALIZE_BLOCKED"
    with pytest.raises(RunFailure) as exc:
        make_finalize_node(deps)(bad_state)
    assert exc.value.code == "GUARDRAIL_FINALIZE_BLOCKED"


def test_repair_feedback_and_quality_evidence_reach_agents():
    quality = _quality("revise")
    validation = [
        {"path": "report.goals.product_preferences", "code": "REPORT_GOAL_MISSING", "message": "bad"}
    ]
    state = _state(
        analysis=_analysis(),
        insights=_insight(),
        draft_report=_full_report(),
        quality_review=quality,
        validation_violations=validation,
    )

    report_deps = _deps([_response(content=json.dumps(_full_report()))], evidence={"ev_0001": _evidence()})
    make_report_generator_node(report_deps)(state)
    report_payload = json.loads(report_deps.gateway.calls[0]["request"].messages[1]["content"])
    assert report_payload["quality_review"] == quality
    assert report_payload["validation_violations"] == validation

    quality_deps = _deps([_response(content=json.dumps(_quality("pass")))], evidence={"ev_0001": _evidence()})
    make_quality_checker_node(quality_deps)(
        _state(
            analysis=_analysis(),
            insights=_insight(),
            draft_report=_full_report(),
            quality_review=quality,
        )
    )
    quality_payload = json.loads(quality_deps.gateway.calls[0]["request"].messages[1]["content"])
    assert quality_payload["evidence"][0]["evidence_id"] == "ev_0001"
    assert "data" in quality_payload["evidence"][0]
    assert "scope" not in quality_payload["evidence"][0]
    assert "meta" not in quality_payload["evidence"][0]
    assert quality_payload["previous_quality_review"] == quality

    insight_deps = _deps([_response(content=json.dumps(_insight()))], evidence={"ev_0001": _evidence()})
    make_insight_generator_node(insight_deps)(
        _state(analysis=_analysis(), validation_violations=validation, quality_review=quality)
    )
    insight_payload = json.loads(insight_deps.gateway.calls[0]["request"].messages[1]["content"])
    assert insight_payload["validation_violations"] == validation
    assert insight_payload["quality_review"] == quality


def test_gateway_errors_are_mapped_to_run_failures():
    deps = _deps([GatewayError("MODEL_TIMEOUT", "timed out")], evidence={"ev_0001": _evidence()})
    with pytest.raises(RunFailure) as exc:
        make_insight_generator_node(deps)(_state(analysis=_analysis()))
    assert exc.value.code == "MODEL_TIMEOUT"
