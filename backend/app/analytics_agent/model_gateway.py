"""Frozen v1 OpenCode Go / DeepSeek chat-completions adapter with tool calling.

Used only by `AGENT_ORCHESTRATOR=legacy_loop` rollback runs; v2 model calls
go through `gateway/litellm_gateway.py`.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx


class ModelClientError(Exception):
    def __init__(self, code: str, message: str, *, http_status: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


@dataclass(slots=True)
class ModelConfig:
    provider: str
    model_id: str
    variant: str
    base_url: str
    api_key: str
    max_output_tokens: int = 8192
    temperature: float = 0.0
    timeout_seconds: int = 60
    max_retries: int = 2
    input_price_per_m: float = 0.15
    cache_read_price_per_m: float = 0.003
    output_price_per_m: float = 0.60


@dataclass(slots=True)
class ToolCall:
    id: str
    name: str
    arguments_raw: str


@dataclass(slots=True)
class TokenUsage:
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


@dataclass(slots=True)
class ModelResponse:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str | None = None
    usage: TokenUsage = field(default_factory=TokenUsage)
    latency_ms: int = 0
    raw_usage: dict[str, Any] = field(default_factory=dict)


class ModelClient(Protocol):
    def complete(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        config: ModelConfig,
        session_id: str,
    ) -> ModelResponse: ...


def _compute_cost(usage: dict[str, Any], config: ModelConfig) -> TokenUsage:
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    details = usage.get("prompt_tokens_details") or {}
    cached = int(details.get("cached_tokens") or 0)
    cached = max(0, min(cached, prompt_tokens))
    uncached = prompt_tokens - cached
    cost = (
        uncached * config.input_price_per_m
        + cached * config.cache_read_price_per_m
        + completion_tokens * config.output_price_per_m
    ) / 1_000_000
    return TokenUsage(
        input_tokens=prompt_tokens,
        cached_input_tokens=cached,
        output_tokens=completion_tokens,
        cost_usd=round(cost, 8),
    )


class OpenCodeGoClient:
    """Synchronous client for OpenCode Go OpenAI-compatible chat completions."""

    def __init__(self, *, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = transport

    def complete(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        config: ModelConfig,
        session_id: str,
    ) -> ModelResponse:
        url = config.base_url.rstrip("/") + "/chat/completions"
        payload: dict[str, Any] = {
            "model": config.model_id,
            "messages": messages,
            "temperature": config.temperature,
            "max_tokens": config.max_output_tokens,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if config.variant:
            payload["reasoning_effort"] = config.variant
        headers = {
            "Authorization": f"Bearer {config.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "analyze-agent/0.1",
            "x-opencode-session": session_id,
        }
        started = time.perf_counter()
        last_error: ModelClientError | None = None
        client_kwargs: dict[str, Any] = {"timeout": config.timeout_seconds}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        for attempt in range(config.max_retries + 1):
            try:
                with httpx.Client(**client_kwargs) as client:
                    response = client.post(url, json=payload, headers=headers)
                if response.status_code >= 400:
                    retryable = response.status_code == 429 or response.status_code >= 500
                    try:
                        body = response.json()
                        message = str(
                            body.get("error", {}).get("message")
                            if isinstance(body.get("error"), dict)
                            else body.get("error") or body
                        )[:300]
                    except Exception:
                        message = response.text[:300]
                    error = ModelClientError(
                        "MODEL_RATE_LIMITED" if response.status_code == 429 else "MODEL_HTTP_ERROR",
                        f"Model provider returned HTTP {response.status_code}: {message}",
                        http_status=response.status_code,
                    )
                    if not retryable or attempt >= config.max_retries:
                        raise error
                    last_error = error
                    time.sleep(0.5 * (2**attempt))
                    continue
                data = response.json()
                choices = data.get("choices") or []
                if not choices:
                    raise ModelClientError("MODEL_BAD_RESPONSE", "Model response has no choices.")
                choice = choices[0]
                message = choice.get("message") or {}
                calls: list[ToolCall] = []
                for raw_call in message.get("tool_calls") or []:
                    function = raw_call.get("function") or {}
                    arguments = function.get("arguments")
                    if arguments is None:
                        arguments = "{}"
                    if not isinstance(arguments, str):
                        arguments = str(arguments)
                    calls.append(
                        ToolCall(
                            id=str(raw_call.get("id") or f"call_{uuid.uuid4().hex[:16]}"),
                            name=str(function.get("name") or ""),
                            arguments_raw=arguments,
                        )
                    )
                usage_raw = data.get("usage") or {}
                usage = _compute_cost(usage_raw, config)
                # Provider-reported list cost is recorded for comparison only.
                opencode = usage_raw.get("opencode") if isinstance(usage_raw, dict) else None
                if isinstance(opencode, dict) and opencode.get("list_cost") is not None:
                    usage_raw = {**usage_raw, "provider_list_cost": opencode.get("list_cost")}
                return ModelResponse(
                    content=message.get("content") if isinstance(message.get("content"), str) else None,
                    tool_calls=calls,
                    finish_reason=choice.get("finish_reason"),
                    usage=usage,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    raw_usage=usage_raw,
                )
            except ModelClientError:
                raise
            except httpx.TimeoutException as exc:
                last_error = ModelClientError("MODEL_TIMEOUT", "Model request timed out.")
                if attempt >= config.max_retries:
                    raise last_error from exc
                time.sleep(0.5 * (2**attempt))
            except httpx.HTTPError as exc:
                last_error = ModelClientError("MODEL_TRANSPORT_ERROR", "Model request failed.")
                if attempt >= config.max_retries:
                    raise last_error from exc
                time.sleep(0.5 * (2**attempt))
            except ValueError as exc:
                raise ModelClientError("MODEL_BAD_RESPONSE", "Model response was not valid JSON.") from exc
        raise last_error or ModelClientError("MODEL_TRANSPORT_ERROR", "Model call failed.")
