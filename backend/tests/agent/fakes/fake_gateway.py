"""Scriptable ModelGateway test double for graph/node tests."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.analytics_agent.gateway import (
    AgentModelConfig,
    GatewayError,
    ModelRequest,
    ModelResponse,
)


class FakeGateway:
    def __init__(
        self,
        responses: list[ModelResponse | BaseException | Callable[[ModelRequest, AgentModelConfig], Any]] | None = None,
    ) -> None:
        self.responses = list(responses or [])
        self.calls: list[dict[str, Any]] = []

    def complete(self, request: ModelRequest, config: AgentModelConfig) -> ModelResponse:
        self.calls.append({"request": request, "config": config})
        if not self.responses:
            raise GatewayError("FAKE_GATEWAY_EXHAUSTED", "No scripted gateway response left.")
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        if callable(item):
            return item(request, config)
        return item
