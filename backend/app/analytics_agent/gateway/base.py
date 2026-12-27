"""Provider-agnostic model gateway contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel


class GatewayError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        http_status: int | None = None,
        retryable: bool = False,
        usage: "TokenUsage | None" = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.retryable = retryable
        self.usage = usage


@dataclass(slots=True)
class GatewayToolCall:
    id: str
    name: str
    arguments_raw: str


@dataclass(slots=True)
class TokenUsage:
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    reasoning_tokens: int = 0
    provider_cost_usd: float | None = None


@dataclass(slots=True)
class AgentModelConfig:
    agent: str
    provider: str = "opencode-go"
    model_id: str = "deepseek-v4.1-flash"
    model_alias: str = "primary"
    variant: str = "low"
    base_url: str = "https://opencode.ai/inference/go/openai/v1"
    api_key: str = ""
    max_output_tokens: int = 32768
    temperature: float = 0.0
    timeout_seconds: int = 120
    max_retries: int = 2
    session_id: str | None = None
    extra_headers: dict[str, str] = field(default_factory=dict)
    litellm_model: str | None = None
    input_price_per_m: float = 0.15
    cache_read_price_per_m: float = 0.003
    output_price_per_m: float = 0.60


@dataclass(slots=True)
class ModelRequest:
    agent: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    tools: list[dict[str, Any]] | None = None
    response_schema: type[BaseModel] | dict[str, Any] | None = None
    response_schema_name: str | None = None
    defer_schema_validation: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ModelResponse:
    content: str | None = None
    tool_calls: list[GatewayToolCall] = field(default_factory=list)
    finish_reason: str | None = None
    usage: TokenUsage = field(default_factory=TokenUsage)
    latency_ms: int = 0
    model_id: str = ""
    provider: str = ""
    variant: str = ""
    parsed_output: Any = None
    raw_usage: dict[str, Any] = field(default_factory=dict)
    attempts: int = 1


class ModelGateway(Protocol):
    def complete(self, request: ModelRequest, config: AgentModelConfig) -> ModelResponse: ...
