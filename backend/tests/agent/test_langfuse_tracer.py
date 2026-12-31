import time

import pytest

from app.analytics_agent.gateway import TokenUsage
from app.analytics_agent.observability import (
    LangfuseTracer,
    NoopTracer,
    TraceContext,
    redact_text,
    sanitize_payload,
)


class FakeState:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.entered = False
        self.exited = False

    def __enter__(self):
        self.entered = True
        return self

    def __exit__(self, exc_type, exc, tb):
        self.exited = True
        return False


class FakePropagation(FakeState):
    pass


class FakeClient:
    def __init__(self, *, trace_id="trace-1", fail=False, flush_sleep=0.0):
        self.trace_id = trace_id
        self.fail = fail
        self.flush_sleep = flush_sleep
        self.observations = []
        self.scores = []
        self.flush_calls = 0
        self.active = []
        self.events = []

    def start_as_current_observation(self, *, name, as_type="span", **kwargs):
        if self.fail:
            raise RuntimeError("langfuse start failed")
        record = {
            "name": name,
            "as_type": as_type,
            "kwargs": dict(kwargs),
            "updates": [],
        }
        self.observations.append(record)
        self.events.append(("start", name))
        client = self

        class CM:
            def __enter__(self):
                client.active.append(record)
                return self

            def __exit__(self, exc_type, exc, tb):
                client.events.append(("end", name))
                if client.active and client.active[-1] is record:
                    client.active.pop()
                return False

        return CM()

    def update_current_span(self, **kwargs):
        if self.fail:
            raise RuntimeError("update failed")
        if self.active:
            self.active[-1]["updates"].append(dict(kwargs))

    def get_current_trace_id(self):
        if self.fail:
            raise RuntimeError("trace id failed")
        return self.trace_id

    def create_score(self, **kwargs):
        if self.fail:
            raise RuntimeError("score failed")
        self.scores.append(dict(kwargs))

    def flush(self):
        if self.flush_sleep:
            time.sleep(self.flush_sleep)
        if self.fail:
            raise RuntimeError("flush failed")
        self.flush_calls += 1


_MISSING = object()


def _tracer(client=_MISSING, **overrides):
    kwargs = {
        "enabled": True,
        "client": FakeClient() if client is _MISSING else client,
        "propagate_factory": lambda **attrs: FakePropagation(**attrs),
        "content_mode": "redacted",
        "sample_rate": 1.0,
        "flush_timeout_seconds": 0.5,
    }
    kwargs.update(overrides)
    return LangfuseTracer(**kwargs)


def test_disabled_and_noop_tracer_is_noop():
    tracer = LangfuseTracer(enabled=False)
    ctx = tracer.start_run(run_id="run-1", user_id="u1")
    assert not ctx.enabled
    assert ctx.trace_id is None
    span = tracer.start_span(ctx, "node")
    tracer.end_span(span, output={"x": 1})
    tracer.record_generation(ctx, "gen", model="m", input="x", output="y")
    tracer.record_tool(ctx, "tool", tool="t", args={}, result={})
    tracer.record_guardrail(ctx, "g", boundary="report", decision="allow")
    tracer.record_score(ctx, "score", value=1)
    tracer.finish_run(ctx, status="completed")
    tracer.flush()
    assert tracer.graph_callbacks() == []

    noop = NoopTracer()
    ctx2 = noop.start_run(run_id="run-2")
    assert not ctx2.enabled
    noop.record_score(ctx2, "score", value=1)
    noop.flush()


def test_enabled_tracer_records_trace_spans_generation_tool_guardrail_score():
    client = FakeClient(trace_id="trace-abc")
    tracer = _tracer(client)
    ctx = tracer.start_run(
        run_id="run-1",
        user_id="user-1",
        metadata={"mode": "full", "graph_version": "graph-v2"},
        tags=["agent-v2", "full"],
    )
    assert ctx.enabled
    assert ctx.trace_id == "trace-abc"
    assert ctx.session_id == "run-1"

    span = tracer.start_span(ctx, "node.data_analyst", metadata={"step": 1})
    tracer.record_generation(
        ctx,
        "model.data_analyst",
        model="deepseek-v4.1-flash",
        input={"text": "hello"},
        output={"content": "ok"},
        usage=TokenUsage(input_tokens=10, cached_input_tokens=3, output_tokens=5, cost_usd=0.001),
        metadata={"variant": "low"},
    )
    tracer.record_tool(
        ctx,
        "tool.product_preferences",
        tool="product_preferences",
        args={"limit": 5},
        result={"value": 1},
        status="ok",
        elapsed_ms=12,
        evidence_id="ev_0001",
        row_count=1,
        truncated=False,
    )
    tracer.record_guardrail(
        ctx,
        "guardrail.sql_policy",
        boundary="tool_pre",
        decision="repair",
        code="SQL_POLICY_VIOLATION",
        severity="error",
        violations=[{"path": "sql", "code": "SQL_POLICY_VIOLATION", "message": "no writes"}],
        elapsed_ms=1,
    )
    tracer.record_score(
        ctx,
        "quality_checker.verdict",
        value="pass",
        metadata={"score": 92},
    )
    tracer.end_span(span, output={"done": True}, metadata={"status": "ok"})
    tracer.finish_run(ctx, status="completed")
    tracer.flush()

    names = [(obs["name"], obs["as_type"]) for obs in client.observations]
    assert ("analytics.run", "span") in names
    assert ("node.data_analyst", "span") in names
    assert ("model.data_analyst", "generation") in names
    assert ("tool.product_preferences", "tool") in names
    assert ("guardrail.sql_policy", "guardrail") in names

    root = next(obs for obs in client.observations if obs["name"] == "analytics.run")
    assert root["kwargs"]["metadata"]["run_id"] == "run-1"
    span_obs = next(obs for obs in client.observations if obs["name"] == "node.data_analyst")
    assert span_obs["kwargs"]["metadata"]["step"] == 1
    assert span_obs["updates"][-1]["output"] == {"done": True}

    gen = next(obs for obs in client.observations if obs["name"] == "model.data_analyst")
    assert gen["kwargs"]["model"] == "deepseek-v4.1-flash"
    assert gen["kwargs"]["usage_details"]["input"] == 10
    assert gen["kwargs"]["usage_details"]["output"] == 5
    assert gen["kwargs"]["usage_details"]["total"] == 15
    assert gen["kwargs"]["cost_details"]["total"] == pytest.approx(0.001)

    tool = next(obs for obs in client.observations if obs["name"] == "tool.product_preferences")
    assert tool["kwargs"]["metadata"]["status"] == "ok"
    assert tool["kwargs"]["metadata"]["evidence_id"] == "ev_0001"
    assert tool["kwargs"]["metadata"]["row_count"] == 1

    guardrail = next(obs for obs in client.observations if obs["name"] == "guardrail.sql_policy")
    assert guardrail["kwargs"]["metadata"]["decision"] == "repair"
    assert guardrail["kwargs"]["metadata"]["code"] == "SQL_POLICY_VIOLATION"

    assert client.scores[0]["name"] == "quality_checker.verdict"
    assert client.scores[0]["value"] == "pass"
    assert client.scores[0]["trace_id"] == "trace-abc"
    assert "session_id" not in client.scores[0]
    assert client.scores[0]["metadata"] == {"score": 92}
    assert client.flush_calls == 1
    assert ctx.enabled is False


def test_metadata_mode_sends_no_content():
    client = FakeClient()
    tracer = _tracer(client, content_mode="metadata")
    ctx = tracer.start_run(run_id="run-meta", user_id="u1")
    span = tracer.start_span(
        ctx, "node", input={"question": "SECRET_QUESTION"}, output={"answer": "SECRET_ANSWER"}
    )
    tracer.record_generation(
        ctx,
        "gen",
        model="m",
        input={"content": "SECRET_INPUT"},
        output={"content": "SECRET_OUTPUT"},
        usage=TokenUsage(input_tokens=1, output_tokens=2),
    )
    tracer.record_tool(ctx, "tool", tool="t", args={"q": "SECRET_ARGS"}, result={"r": "SECRET_RESULT"})
    tracer.end_span(span, output={"out": "SECRET_END"})
    tracer.finish_run(ctx, status="completed")
    tracer.flush()

    for obs in client.observations:
        assert obs["kwargs"].get("input") is None
        assert obs["kwargs"].get("output") is None
        for update in obs["updates"]:
            assert update.get("output") is None
    encoded = repr(client.observations)
    assert "SECRET_" not in encoded


@pytest.mark.parametrize("mode", ["redacted", "full"])
def test_redacted_and_full_strip_secrets_dsns_and_reasoning(mode):
    client = FakeClient()
    tracer = _tracer(client, content_mode=mode, secret_values=("supersecretvalue",))
    ctx = tracer.start_run(run_id="run-redact", user_id="u1")
    payload = {
        "text": "DSN postgresql://app_user:supersecretvalue@db/app_db and api_key=sk-1234567890",
        "reasoning_content": "hidden chain",
        "messages": [
            {
                "content": "Bearer abcdefghijklmnopqrstuvwxyz",
                "reasoning_content": "very hidden",
                "nested": {"secret": "supersecretvalue", "reasoning": "do not send"},
            }
        ],
    }
    tracer.start_span(ctx, "node.secret", input=payload, output=payload)
    tracer.record_generation(ctx, "gen.secret", model="m", input=payload, output=payload)
    tracer.record_tool(ctx, "tool.secret", tool="t", args=payload, result=payload)
    tracer.flush()

    encoded = repr(client.observations)
    assert "supersecretvalue" not in encoded
    assert "postgresql://" not in encoded
    assert "sk-1234567890" not in encoded
    assert "abcdefghijklmnopqrstuvwxyz" not in encoded
    assert "hidden chain" not in encoded
    assert "very hidden" not in encoded
    assert "do not send" not in encoded
    assert "reasoning_content" not in encoded
    assert "[REDACTED" in encoded


def test_redact_text_and_sanitize_payload_helpers():
    text = redact_text(
        "postgresql://u:p@host/db sk-1234567890 supersecretvalue " + "x" * 50,
        secret_values=("supersecretvalue",),
        max_length=40,
    )
    assert "postgresql://" not in text
    assert "sk-1234567890" not in text
    assert "supersecretvalue" not in text
    assert len(text) <= 40
    assert text.endswith("[truncated]")

    payload = sanitize_payload(
        {"reasoning_content": "hidden", "content": "postgresql://u:p@host/db", "ok": True},
        mode="redacted",
        secret_values=(),
    )
    assert payload is not None
    assert "reasoning_content" not in payload
    assert "postgresql://" not in payload["content"]
    assert sanitize_payload({"any": "content"}, mode="metadata") is None

    pii_text = redact_text(
        "email an@example.com customer_id: 42 phone 0912345678 role: MANAGER"
    )
    assert "an@example.com" not in pii_text
    assert "0912345678" not in pii_text
    assert "customer_id: 42" not in pii_text
    assert "role: MANAGER" not in pii_text
    pii_payload = sanitize_payload(
        {"customer_id": 12345, "email": "an@example.com", "username": "manager1", "role": "MANAGER", "note": "ok"},
        mode="redacted",
    )
    assert pii_payload is not None
    assert pii_payload["customer_id"] == "[REDACTED]"
    assert pii_payload["email"] == "[REDACTED]"
    assert pii_payload["username"] == "[REDACTED]"
    assert pii_payload["role"] == "[REDACTED]"


def test_fail_open_init_trace_and_export_and_bounded_flush():
    def broken_factory(**kwargs):
        raise RuntimeError("cannot init")

    tracer = _tracer(
        client=None,
        public_key="pk-test",
        secret_key="sk-test",
        client_factory=broken_factory,
    )
    ctx = tracer.start_run(run_id="run-init-fail")
    assert not ctx.enabled
    assert ctx.trace_id is None
    tracer.record_score(ctx, "score", value=1)
    tracer.flush()

    failing_client = FakeClient(fail=True)
    failing_tracer = _tracer(failing_client)
    ctx2 = failing_tracer.start_run(run_id="run-fail")
    assert not ctx2.enabled
    failing_tracer.record_generation(ctx2, "gen", model="m", input="x", output="y")
    failing_tracer.record_score(ctx2, "score", value=1)
    failing_tracer.flush()

    slow_client = FakeClient(flush_sleep=1.0)
    slow_tracer = _tracer(slow_client, flush_timeout_seconds=0.05)
    ctx3 = slow_tracer.start_run(run_id="run-slow")
    assert ctx3.enabled
    started = time.perf_counter()
    slow_tracer.flush()
    elapsed = time.perf_counter() - started
    assert elapsed < 0.5


def test_sampling_zero_and_one():
    zero_client = FakeClient()
    zero = _tracer(zero_client, sample_rate=0.0)
    ctx = zero.start_run(run_id="run-zero", user_id="u1")
    assert not ctx.enabled
    assert zero_client.observations == []
    zero.flush()

    one_client = FakeClient()
    one = _tracer(one_client, sample_rate=1.0)
    ctx2 = one.start_run(run_id="run-one", user_id="u1")
    assert ctx2.enabled
    assert one_client.observations
