"""LiteLLM SDK implementation of the v2 model gateway."""

from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import Callable, Mapping
from typing import Any

from pydantic import BaseModel, ValidationError

from .base import (
    AgentModelConfig,
    GatewayError,
    GatewayToolCall,
    ModelRequest,
    ModelResponse,
    TokenUsage,
)
from .pricing import compute_cost

_COMPLETION_FN = None


def _load_completion() -> Callable[..., Any]:
    global _COMPLETION_FN
    if _COMPLETION_FN is not None:
        return _COMPLETION_FN
    os.environ.setdefault("LITELLM_TELEMETRY", "False")
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    import litellm

    litellm.telemetry = False
    litellm.callbacks = []
    try:
        litellm.suppress_debug_info = True
    except Exception:
        pass
    _COMPLETION_FN = litellm.completion
    return _COMPLETION_FN


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _maybe_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _usage_to_dict(usage_obj: Any) -> dict[str, Any]:
    if usage_obj is None:
        return {}
    if hasattr(usage_obj, "model_dump"):
        try:
            data = usage_obj.model_dump()
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    if isinstance(usage_obj, Mapping):
        return dict(usage_obj)
    data: dict[str, Any] = {}
    for key in (
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "input_tokens",
        "output_tokens",
        "cost",
        "cached_tokens",
        "prompt_cache_hit_tokens",
        "prompt_tokens_details",
        "completion_tokens_details",
    ):
        value = _get(usage_obj, key, None)
        if value is not None:
            data[key] = value.model_dump() if hasattr(value, "model_dump") else value
    return data


def _nested_int(mapping: Any, key: str) -> int:
    if isinstance(mapping, Mapping):
        value = mapping.get(key)
    else:
        value = _get(mapping, key, None)
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _extract_usage(raw: Any, config: AgentModelConfig) -> TokenUsage:
    usage_raw = _usage_to_dict(_get(raw, "usage", None))
    prompt_tokens = int(
        usage_raw.get("prompt_tokens") or usage_raw.get("input_tokens") or 0
    )
    output_tokens = int(
        usage_raw.get("completion_tokens") or usage_raw.get("output_tokens") or 0
    )
    prompt_details = usage_raw.get("prompt_tokens_details") or {}
    cached = _nested_int(prompt_details, "cached_tokens")
    if not cached:
        try:
            cached = int(
                usage_raw.get("cached_tokens")
                or usage_raw.get("prompt_cache_hit_tokens")
                or 0
            )
        except (TypeError, ValueError):
            cached = 0
    cached = max(0, min(cached, prompt_tokens))
    completion_details = usage_raw.get("completion_tokens_details") or {}
    reasoning_tokens = _nested_int(completion_details, "reasoning_tokens")
    hidden = _get(raw, "_hidden_params", {}) or {}
    provider_cost = None
    for candidate in (
        _maybe_number(_get(hidden, "response_cost", None)),
        _maybe_number(usage_raw.get("cost")),
    ):
        if candidate is not None:
            provider_cost = candidate
            if candidate != 0:
                break
    cost = compute_cost(
        input_tokens=prompt_tokens,
        cached_input_tokens=cached,
        output_tokens=output_tokens,
        input_price_per_m=config.input_price_per_m,
        cache_read_price_per_m=config.cache_read_price_per_m,
        output_price_per_m=config.output_price_per_m,
    )
    return TokenUsage(
        input_tokens=prompt_tokens,
        cached_input_tokens=cached,
        output_tokens=output_tokens,
        cost_usd=cost,
        reasoning_tokens=reasoning_tokens,
        provider_cost_usd=provider_cost,
    )


def _classify_error(exc: Exception) -> tuple[str, bool, int | None]:
    status_raw = getattr(exc, "status_code", None)
    if status_raw is None:
        status_raw = getattr(exc, "http_status", None)
    status: int | None = None
    if isinstance(status_raw, int):
        status = status_raw
    elif isinstance(status_raw, str) and status_raw.isdigit():
        status = int(status_raw)
    name = type(exc).__name__.lower()
    message = str(exc).lower()
    if (
        "timeout" in name
        or "timeout" in message
        or "timed out" in message
        or isinstance(exc, TimeoutError)
    ):
        return "MODEL_TIMEOUT", True, status
    if status == 429 or "ratelimit" in name or "rate limit" in message:
        return "MODEL_RATE_LIMITED", True, status
    if status is not None and 400 <= status < 500:
        return "MODEL_HTTP_ERROR", False, status
    if status is not None and status >= 500:
        return "MODEL_HTTP_ERROR", True, status
    if any(token in name for token in ("badrequest", "authentication", "permission", "notfound")):
        return "MODEL_HTTP_ERROR", False, status
    if any(token in name for token in ("connection", "transport", "network")):
        return "MODEL_TRANSPORT_ERROR", True, status
    return "MODEL_TRANSPORT_ERROR", True, status


def _model_name(config: AgentModelConfig) -> str:
    if config.litellm_model:
        return config.litellm_model
    if config.provider in {"opencode-go", "openai", "openai-compatible"}:
        return f"openai/{config.model_id}"
    return f"{config.provider}/{config.model_id}"


class LiteLLMGateway:
    def __init__(
        self,
        *,
        completion: Callable[..., Any] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._completion = completion
        self._sleep = sleep

    def complete(self, request: ModelRequest, config: AgentModelConfig) -> ModelResponse:
        if not config.api_key:
            raise GatewayError("MODEL_NOT_CONFIGURED", "Model API key is not configured.")
        completion = self._completion or _load_completion()
        extra_headers = {
            "User-Agent": "analyze-agent/0.2",
            **dict(config.extra_headers or {}),
        }
        if config.session_id:
            extra_headers["x-opencode-session"] = config.session_id
        kwargs: dict[str, Any] = {
            "model": _model_name(config),
            "api_base": config.base_url,
            "api_key": config.api_key,
            "messages": request.messages,
            "max_tokens": config.max_output_tokens,
            "temperature": config.temperature,
            "reasoning_effort": config.variant,
            "extra_headers": extra_headers,
            "num_retries": 0,
            "timeout": config.timeout_seconds,
        }
        if request.tools:
            kwargs["tools"] = request.tools
            kwargs["tool_choice"] = "auto"
        if request.response_schema is not None:
            schema_obj = request.response_schema
            if isinstance(schema_obj, type) and issubclass(schema_obj, BaseModel):
                schema = schema_obj.model_json_schema()
                name = request.response_schema_name or schema_obj.__name__
            elif isinstance(schema_obj, Mapping):
                schema = dict(schema_obj)
                name = request.response_schema_name or "StructuredOutput"
            else:
                raise GatewayError(
                    "MODEL_OUTPUT_SCHEMA_INVALID",
                    "Unsupported response_schema; expected Pydantic model or JSON schema.",
                )
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": name, "strict": True, "schema": schema},
            }

        started = time.perf_counter()
        last_error: GatewayError | None = None
        raw: Any = None
        attempts = 0
        for attempt in range(config.max_retries + 1):
            attempts = attempt + 1
            try:
                raw = completion(**kwargs)
                break
            except Exception as exc:
                code, retryable, http_status = _classify_error(exc)
                last_error = GatewayError(
                    code,
                    str(exc)[:300] or "Model call failed.",
                    http_status=http_status,
                    retryable=retryable,
                )
                if not retryable or attempt >= config.max_retries:
                    raise last_error from exc
                self._sleep(0.5 * (2**attempt))
        if raw is None:
            raise last_error or GatewayError("MODEL_TRANSPORT_ERROR", "Model call failed.")

        usage = _extract_usage(raw, config)
        choices = _get(raw, "choices", None) or []
        if not choices:
            raise GatewayError("MODEL_BAD_RESPONSE", "Model response has no choices.", usage=usage)
        choice = choices[0]
        finish_reason = _get(choice, "finish_reason", None)
        if finish_reason == "length":
            raise GatewayError(
                "MODEL_OUTPUT_TRUNCATED",
                "Model output hit the output token limit.",
                usage=usage,
            )
        message = _get(choice, "message", None) or {}
        content = _get(message, "content", None)
        if not isinstance(content, str):
            content = None

        tool_calls: list[GatewayToolCall] = []
        for raw_call in _get(message, "tool_calls", None) or []:
            function = _get(raw_call, "function", None) or {}
            call_id = _get(raw_call, "id", None) or f"call_{uuid.uuid4().hex[:16]}"
            name = _get(function, "name", "") or ""
            arguments = _get(function, "arguments", None)
            if arguments is None:
                arguments_raw = "{}"
            elif isinstance(arguments, str):
                arguments_raw = arguments
            else:
                arguments_raw = json.dumps(arguments, ensure_ascii=False, sort_keys=True)
            tool_calls.append(
                GatewayToolCall(
                    id=str(call_id),
                    name=str(name),
                    arguments_raw=arguments_raw,
                )
            )

        parsed_output: Any = None
        if request.response_schema is not None:
            if not content or not content.strip():
                if request.defer_schema_validation:
                    parsed_output = None
                else:
                    raise GatewayError(
                        "MODEL_OUTPUT_SCHEMA_INVALID",
                        "Model returned empty structured output.",
                        usage=usage,
                    )
            else:
                try:
                    parsed_output = json.loads(content)
                except ValueError as exc:
                    if request.defer_schema_validation:
                        parsed_output = None
                    else:
                        raise GatewayError(
                            "MODEL_OUTPUT_SCHEMA_INVALID",
                            "Model structured output is not valid JSON.",
                            usage=usage,
                        ) from exc
                if parsed_output is not None:
                    schema_obj = request.response_schema
                    if isinstance(schema_obj, type) and issubclass(schema_obj, BaseModel):
                        try:
                            parsed_output = schema_obj.model_validate(parsed_output)
                        except ValidationError as exc:
                            if request.defer_schema_validation:
                                # Preserve the raw parsed JSON for the node repair loop/guardrails.
                                pass
                            else:
                                raise GatewayError(
                                    "MODEL_OUTPUT_SCHEMA_INVALID",
                                    "Model structured output failed schema validation.",
                                    usage=usage,
                                ) from exc

        raw_usage = _usage_to_dict(_get(raw, "usage", None))
        raw_usage = {
            key: value
            for key, value in raw_usage.items()
            if key not in {"reasoning_content", "reasoning"}
        }
        model_id = _get(raw, "model", None) or config.model_id
        return ModelResponse(
            content=content,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            usage=usage,
            latency_ms=int((time.perf_counter() - started) * 1000),
            model_id=str(model_id),
            provider=config.provider,
            variant=config.variant,
            parsed_output=parsed_output,
            raw_usage=raw_usage,
            attempts=attempts,
        )
