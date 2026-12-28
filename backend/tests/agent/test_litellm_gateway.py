import json
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from app.analytics_agent.contracts import QualityReview
from app.analytics_agent.gateway import (
    AgentModelConfig,
    GatewayError,
    LiteLLMGateway,
    ModelRequest,
    compute_cost,
)
from tests.agent.fakes.fake_gateway import FakeGateway

DATASET = "retail_vn_online_retail_ii@1.0.0"


class FakeRateLimit(Exception):
    status_code = 429


class FakeBadRequest(Exception):
    status_code = 400


class FakeServerError(Exception):
    status_code = 503


class FakeTimeout(Exception):
    pass


def _raw_response(
    *,
    content="ok",
    tool_calls=None,
    finish_reason="stop",
    prompt_tokens=10,
    completion_tokens=5,
    cached_tokens=3,
    reasoning_content="internal reasoning",
    response_cost=0.0,
):
    message = SimpleNamespace(
        content=content,
        tool_calls=tool_calls,
        reasoning_content=reasoning_content,
    )
    usage = SimpleNamespace(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
        cost=response_cost,
        prompt_tokens_details=SimpleNamespace(cached_tokens=cached_tokens),
        completion_tokens_details=SimpleNamespace(reasoning_tokens=2),
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason=finish_reason)],
        usage=usage,
        model="deepseek-v4.1-flash",
        _hidden_params={"response_cost": response_cost},
    )


def _config(**overrides):
    base = {
        "agent": "data_analyst",
        "provider": "opencode-go",
        "model_id": "deepseek-v4.1-flash",
        "model_alias": "primary",
        "variant": "low",
        "base_url": "https://opencode.ai/inference/go/openai/v1",
        "api_key": "test-key",
        "session_id": "run-123",
        "timeout_seconds": 120,
        "max_retries": 2,
    }
    base.update(overrides)
    return AgentModelConfig(**base)


def _tool_call(call_id="call_1", name="product_preferences", arguments='{"limit": 5}'):
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def test_gateway_mapping_tool_usage_cost_and_reasoning_stripping():
    captured = {}

    def completion(**kwargs):
        captured.update(kwargs)
        return _raw_response(tool_calls=[_tool_call()])

    gateway = LiteLLMGateway(completion=completion)
    request = ModelRequest(
        agent="data_analyst",
        messages=[{"role": "user", "content": "hello"}],
        tools=[{"type": "function", "function": {"name": "product_preferences"}}],
    )
    response = gateway.complete(request, _config())
    assert captured["model"] == "openai/deepseek-v4.1-flash"
    assert captured["api_base"] == "https://opencode.ai/inference/go/openai/v1"
    assert captured["api_key"] == "test-key"
    assert captured["reasoning_effort"] == "low"
    assert captured["num_retries"] == 0
    assert captured["timeout"] == 120
    assert captured["tools"] == request.tools
    assert captured["tool_choice"] == "auto"
    assert captured["extra_headers"]["x-opencode-session"] == "run-123"
    assert "User-Agent" in captured["extra_headers"]
    assert "fallbacks" not in captured
    assert response.tool_calls[0].name == "product_preferences"
    assert response.tool_calls[0].arguments_raw == '{"limit": 5}'
    assert response.finish_reason == "stop"
    assert response.usage.input_tokens == 10
    assert response.usage.cached_input_tokens == 3
    assert response.usage.output_tokens == 5
    expected_cost = (7 * 0.15 + 3 * 0.003 + 5 * 0.60) / 1_000_000
    assert response.usage.cost_usd == pytest.approx(round(expected_cost, 8))
    assert response.usage.provider_cost_usd == 0.0
    assert not hasattr(response, "reasoning_content")
    assert "internal reasoning" not in json.dumps(response.raw_usage, default=str)

    assert compute_cost(
        input_tokens=10,
        cached_input_tokens=3,
        output_tokens=5,
        input_price_per_m=0.15,
        cache_read_price_per_m=0.003,
        output_price_per_m=0.60,
    ) == pytest.approx(round(expected_cost, 8))


def test_structured_output_validation_and_malformed_output():
    schema = QualityReview
    valid = {
        "schema_version": "1.0",
        "verdict": "pass",
        "score": 92,
        "summary": "Looks good.",
        "issues": [],
    }
    gateway = LiteLLMGateway(completion=lambda **kwargs: _raw_response(content=json.dumps(valid)))
    response = gateway.complete(
        ModelRequest(
            agent="quality_checker",
            messages=[{"role": "user", "content": "review"}],
            response_schema=schema,
        ),
        _config(agent="quality_checker"),
    )
    assert isinstance(response.parsed_output, QualityReview)
    assert response.parsed_output.verdict == "pass"

    bad_json = LiteLLMGateway(completion=lambda **kwargs: _raw_response(content="{bad"))
    with pytest.raises(GatewayError) as exc:
        bad_json.complete(
            ModelRequest(agent="quality_checker", messages=[], response_schema=schema),
            _config(agent="quality_checker"),
        )
    assert exc.value.code == "MODEL_OUTPUT_SCHEMA_INVALID"

    invalid_schema = LiteLLMGateway(
        completion=lambda **kwargs: _raw_response(content=json.dumps({"verdict": "pass"}))
    )
    with pytest.raises(GatewayError) as exc:
        invalid_schema.complete(
            ModelRequest(agent="quality_checker", messages=[], response_schema=schema),
            _config(agent="quality_checker"),
        )
    assert exc.value.code == "MODEL_OUTPUT_SCHEMA_INVALID"

    deferred_bad_json = LiteLLMGateway(
        completion=lambda **kwargs: _raw_response(content="{bad")
    ).complete(
        ModelRequest(
            agent="quality_checker",
            messages=[],
            response_schema=schema,
            defer_schema_validation=True,
        ),
        _config(agent="quality_checker"),
    )
    assert deferred_bad_json.content == "{bad"
    assert deferred_bad_json.parsed_output is None

    deferred_invalid_schema = LiteLLMGateway(
        completion=lambda **kwargs: _raw_response(content=json.dumps({"verdict": "pass"}))
    ).complete(
        ModelRequest(
            agent="quality_checker",
            messages=[],
            response_schema=schema,
            defer_schema_validation=True,
        ),
        _config(agent="quality_checker"),
    )
    assert deferred_invalid_schema.parsed_output == {"verdict": "pass"}

    dict_args = _raw_response(
        tool_calls=[_tool_call(arguments={"limit": 5}, name="product_preferences")]
    )
    gateway2 = LiteLLMGateway(completion=lambda **kwargs: dict_args)
    response2 = gateway2.complete(
        ModelRequest(agent="data_analyst", messages=[], tools=[]), _config()
    )
    assert json.loads(response2.tool_calls[0].arguments_raw) == {"limit": 5}


def test_retries_transient_errors_but_not_client_errors_or_timeouts_beyond_cap():
    attempts = []
    sleeps = []

    def flaky(**kwargs):
        attempts.append(1)
        if len(attempts) < 3:
            raise FakeRateLimit("rate limited")
        return _raw_response()

    gateway = LiteLLMGateway(completion=flaky, sleep=sleeps.append)
    response = gateway.complete(ModelRequest(agent="data_analyst", messages=[]), _config())
    assert response.content == "ok"
    assert len(attempts) == 3
    assert len(sleeps) == 2
    assert sleeps == sorted(sleeps)

    calls = []

    def bad_request(**kwargs):
        calls.append(1)
        raise FakeBadRequest("bad request")

    with pytest.raises(GatewayError) as exc:
        LiteLLMGateway(completion=bad_request, sleep=lambda s: None).complete(
            ModelRequest(agent="data_analyst", messages=[]), _config()
        )
    assert exc.value.code == "MODEL_HTTP_ERROR"
    assert len(calls) == 1

    calls_500 = []

    def server_error(**kwargs):
        calls_500.append(1)
        raise FakeServerError("server down")

    with pytest.raises(GatewayError) as exc:
        LiteLLMGateway(completion=server_error, sleep=lambda s: None).complete(
            ModelRequest(agent="data_analyst", messages=[]), _config(max_retries=2)
        )
    assert exc.value.code == "MODEL_HTTP_ERROR"
    assert len(calls_500) == 3

    timeout_calls = []

    def timeout(**kwargs):
        timeout_calls.append(1)
        raise FakeTimeout("timed out")

    with pytest.raises(GatewayError) as exc:
        LiteLLMGateway(completion=timeout, sleep=lambda s: None).complete(
            ModelRequest(agent="data_analyst", messages=[]), _config(max_retries=1)
        )
    assert exc.value.code == "MODEL_TIMEOUT"
    assert len(timeout_calls) == 2

    class APITimeoutError(Exception):
        status_code = 408

    api_timeout_calls = []

    def api_timeout(**kwargs):
        api_timeout_calls.append(1)
        raise APITimeoutError("Request timed out.")

    with pytest.raises(GatewayError) as exc:
        LiteLLMGateway(completion=api_timeout, sleep=lambda s: None).complete(
            ModelRequest(agent="data_analyst", messages=[]), _config(max_retries=1)
        )
    assert exc.value.code == "MODEL_TIMEOUT"
    assert len(api_timeout_calls) == 2


def test_truncation_and_missing_config_errors():
    truncated = LiteLLMGateway(
        completion=lambda **kwargs: _raw_response(finish_reason="length", content="")
    )
    with pytest.raises(GatewayError) as exc:
        truncated.complete(ModelRequest(agent="data_analyst", messages=[]), _config())
    assert exc.value.code == "MODEL_OUTPUT_TRUNCATED"
    assert exc.value.usage is not None

    called = []
    missing = LiteLLMGateway(completion=lambda **kwargs: called.append(1))
    with pytest.raises(GatewayError) as exc:
        missing.complete(
            ModelRequest(agent="data_analyst", messages=[]), _config(api_key="")
        )
    assert exc.value.code == "MODEL_NOT_CONFIGURED"
    assert called == []


def test_fake_gateway_returns_scripted_responses_and_records_calls():
    first = SimpleNamespace()
    fake = FakeGateway([first, GatewayError("X", "boom")])
    request = ModelRequest(agent="data_analyst", messages=[])
    config = _config()
    assert fake.complete(request, config) is first
    with pytest.raises(GatewayError):
        fake.complete(request, config)
    assert len(fake.calls) == 2
