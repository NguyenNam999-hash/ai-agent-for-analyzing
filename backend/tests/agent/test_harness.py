import json

import pytest

from app.analytics_agent.contracts import GOAL_KEYS
from app.analytics_agent.errors import RunFailure
from app.analytics_agent.harness import AnalyticsHarness, HarnessHooks, HarnessLimits
from app.analytics_agent.model_gateway import (
    ModelConfig,
    ModelResponse,
    ToolCall,
    TokenUsage,
)
from app.analytics_agent.sql_executor import SqlExecutor


class FakeModelClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def complete(self, *, messages, tools, config, session_id):
        self.calls.append({"messages": list(messages), "tools": tools, "config": config, "session_id": session_id})
        return self.responses.pop(0)


def _config():
    return ModelConfig(
        provider="opencode-go",
        model_id="deepseek-v4.1-flash",
        variant="low",
        base_url="http://example.invalid",
        api_key="test",
    )


def _harness(client, *, limits=None):
    harness = AnalyticsHarness(
        model_client=client,
        model_config=_config(),
        sql_executor=SqlExecutor(None),
        dataset_version="retail_vn_online_retail_ii@1.0.0",
        limits=limits or HarnessLimits(max_steps=6, max_tool_calls=10, max_repairs=2, cost_limit_usd=1.0),
    )
    harness.tools.dispatch = lambda name, args: {"value": 42, "label": "answer"}  # type: ignore[method-assign]
    harness.tools.scope = lambda: {"dataset_version": "retail_vn_online_retail_ii@1.0.0"}  # type: ignore[method-assign]
    return harness


def _question_report(*, path="/data/value", text="The value is 42."):
    goals = {
        key: {
            "status": "not_requested",
            "summary": "",
            "findings": [],
            "tables": [],
            "charts": [],
            "limitations": [],
        }
        for key in GOAL_KEYS
    }
    goals["product_preferences"] = {
        "status": "ok",
        "summary": "Answer summary.",
        "findings": [{"text": text, "claims": [{"evidence_id": "ev_0001", "path": path}]}],
        "tables": [],
        "charts": [],
        "limitations": [],
    }
    return {
        "schema_version": "1.0",
        "mode": "question",
        "language": "en",
        "dataset_version": "retail_vn_online_retail_ii@1.0.0",
        "as_of_date": "2022-12-10",
        "executive_summary": [
            {"text": text, "claims": [{"evidence_id": "ev_0001", "path": path}]}
        ],
        "goals": goals,
        "methodology_notes": [],
        "limitations": [],
    }


def _call(call_id, name, args):
    return ToolCall(id=call_id, name=name, arguments_raw=json.dumps(args))


def test_repair_loop_turns_invalid_report_into_valid_one():
    usage = TokenUsage(input_tokens=20, output_tokens=10, cost_usd=0.001)
    responses = [
        ModelResponse(content="", tool_calls=[_call("c1", "get_dataset_semantics", {})], finish_reason="tool_calls", usage=usage),
        ModelResponse(
            content="",
            tool_calls=[_call("c2", "finalize_report", {"report": _question_report(path="/data/missing")})],
            finish_reason="tool_calls",
            usage=usage,
        ),
        ModelResponse(
            content="",
            tool_calls=[_call("c3", "finalize_report", {"report": _question_report()})],
            finish_reason="tool_calls",
            usage=usage,
        ),
    ]
    client = FakeModelClient(responses)
    harness = _harness(client)
    stored = []
    result = harness.run(
        run_id="run-1",
        mode="question",
        question="What is the value?",
        language="en",
        hooks=HarnessHooks(persist_evidence=lambda record: stored.append(record)),
    )
    assert result.step_count == 3
    assert result.tool_call_count == 3
    assert len(stored) == 1
    assert stored[0]["id"] == "ev_0001"
    assert result.report.goals.product_preferences.status == "ok"
    assert result.rendered["goals"]["product_preferences"]["findings"][0]["citations"]
    assert "# Purchasing Behavior Analysis" in result.markdown
    # The second model call saw the validation error from the first finalize.
    second_call_messages = client.calls[1]["messages"]
    assert any(message.get("role") == "tool" and "ev_0001" in message.get("content", "") for message in second_call_messages)
    third_call_messages = client.calls[2]["messages"]
    assert any("REPORT_VALIDATION_FAILED" in message.get("content", "") for message in third_call_messages)


def test_missing_tool_calls_fail_after_one_reminder():
    usage = TokenUsage(input_tokens=10, output_tokens=5, cost_usd=0.0001)
    client = FakeModelClient(
        [
            ModelResponse(content="plain answer", tool_calls=[], finish_reason="stop", usage=usage),
            ModelResponse(content="plain again", tool_calls=[], finish_reason="stop", usage=usage),
        ]
    )
    harness = _harness(client)
    with pytest.raises(RunFailure) as exc:
        harness.run(run_id="run-2", mode="question", question="q", language="en")
    assert exc.value.code == "NO_TOOL_CALL"
    assert len(client.calls) == 2


def test_budget_exhaustion_is_a_failure_not_a_partial_report():
    usage = TokenUsage(input_tokens=10, output_tokens=5, cost_usd=0.0001)
    client = FakeModelClient(
        [ModelResponse(content="", tool_calls=[_call("c1", "get_dataset_semantics", {})], finish_reason="tool_calls", usage=usage)]
    )
    harness = _harness(client, limits=HarnessLimits(max_steps=1, max_tool_calls=3, max_repairs=1, cost_limit_usd=1.0))
    with pytest.raises(RunFailure) as exc:
        harness.run(run_id="run-3", mode="question", question="q", language="en")
    assert exc.value.code == "BUDGET_EXHAUSTED"


def test_cost_limit_fails_before_accepting_completion():
    usage = TokenUsage(input_tokens=1000, output_tokens=1000, cost_usd=0.2)
    client = FakeModelClient(
        [
            ModelResponse(
                content="",
                tool_calls=[_call("c1", "finalize_report", {"report": _question_report()})],
                finish_reason="tool_calls",
                usage=usage,
            )
        ]
    )
    harness = _harness(client, limits=HarnessLimits(max_steps=2, max_tool_calls=3, max_repairs=1, cost_limit_usd=0.05))
    with pytest.raises(RunFailure) as exc:
        harness.run(run_id="run-4", mode="question", question="q", language="en")
    assert exc.value.code == "COST_BUDGET_EXCEEDED"
