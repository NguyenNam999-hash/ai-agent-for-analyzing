"""Fail-open Langfuse tracer for graph, agent, tool, guardrail and score events."""

from __future__ import annotations

import hashlib
import logging
import os
import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from .alerts import emit_alert
from .redaction import ContentMode, sanitize_payload

logger = logging.getLogger("app.analytics")


@dataclass
class TraceContext:
    run_id: str | None = None
    user_id: str | None = None
    session_id: str | None = None
    trace_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    enabled: bool = False
    _root_cm: Any = field(default=None, repr=False, compare=False)
    _propagate_cm: Any = field(default=None, repr=False, compare=False)


@dataclass
class SpanHandle:
    name: str
    context: TraceContext | None = None
    cm: Any = field(default=None, repr=False, compare=False)
    enabled: bool = False


class Tracer(Protocol):
    def start_run(self, *, run_id: str, user_id: str | None = None, metadata: dict[str, Any] | None = None, tags: list[str] | None = None) -> TraceContext: ...
    def start_span(self, ctx: TraceContext, name: str, *, as_type: str = "span", metadata: dict[str, Any] | None = None, input: Any = None, output: Any = None) -> SpanHandle: ...
    def end_span(self, handle: SpanHandle, *, output: Any = None, metadata: dict[str, Any] | None = None, status_message: str | None = None, level: str | None = None) -> None: ...
    def finish_run(self, ctx: TraceContext, *, status: str | None = None, error_code: str | None = None, metadata: dict[str, Any] | None = None) -> None: ...
    def record_generation(self, ctx: TraceContext, name: str, *, model: str, input: Any = None, output: Any = None, usage: Any = None, cost_usd: float | None = None, metadata: dict[str, Any] | None = None) -> None: ...
    def record_tool(self, ctx: TraceContext, name: str, *, tool: str, args: Any = None, result: Any = None, status: str | None = None, error_code: str | None = None, elapsed_ms: int | None = None, evidence_id: str | None = None, sql_hash: str | None = None, row_count: int | None = None, truncated: bool | None = None, metadata: dict[str, Any] | None = None) -> None: ...
    def record_guardrail(self, ctx: TraceContext, name: str, *, boundary: str, decision: str, code: str | None = None, severity: str | None = None, violations: list[Any] | None = None, metadata: dict[str, Any] | None = None, elapsed_ms: int | None = None) -> None: ...
    def record_score(self, ctx: TraceContext, name: str, *, value: Any, comment: str | None = None, metadata: dict[str, Any] | None = None, data_type: str | None = None) -> None: ...
    def flush(self) -> None: ...
    def graph_callbacks(self) -> list[Any]: ...


class NoopTracer:
    def start_run(self, *, run_id: str, user_id: str | None = None, metadata: dict[str, Any] | None = None, tags: list[str] | None = None) -> TraceContext:
        return TraceContext(
            run_id=run_id,
            user_id=user_id,
            session_id=run_id,
            metadata=dict(metadata or {}),
            tags=list(tags or []),
            enabled=False,
        )

    def start_span(self, ctx: TraceContext, name: str, *, as_type: str = "span", metadata: dict[str, Any] | None = None, input: Any = None, output: Any = None) -> SpanHandle:
        return SpanHandle(name=name, context=ctx, enabled=False)

    def end_span(self, handle: SpanHandle, *, output: Any = None, metadata: dict[str, Any] | None = None, status_message: str | None = None, level: str | None = None) -> None:
        return None

    def finish_run(self, ctx: TraceContext, *, status: str | None = None, error_code: str | None = None, metadata: dict[str, Any] | None = None) -> None:
        return None

    def record_generation(self, ctx: TraceContext, name: str, *, model: str, input: Any = None, output: Any = None, usage: Any = None, cost_usd: float | None = None, metadata: dict[str, Any] | None = None) -> None:
        return None

    def record_tool(self, ctx: TraceContext, name: str, *, tool: str, args: Any = None, result: Any = None, status: str | None = None, error_code: str | None = None, elapsed_ms: int | None = None, evidence_id: str | None = None, sql_hash: str | None = None, row_count: int | None = None, truncated: bool | None = None, metadata: dict[str, Any] | None = None) -> None:
        return None

    def record_guardrail(self, ctx: TraceContext, name: str, *, boundary: str, decision: str, code: str | None = None, severity: str | None = None, violations: list[Any] | None = None, metadata: dict[str, Any] | None = None, elapsed_ms: int | None = None) -> None:
        return None

    def record_score(self, ctx: TraceContext, name: str, *, value: Any, comment: str | None = None, metadata: dict[str, Any] | None = None, data_type: str | None = None) -> None:
        return None

    def flush(self) -> None:
        return None

    def graph_callbacks(self) -> list[Any]:
        return []


def _default_client_factory(**kwargs: Any) -> Any:
    public_key = kwargs.get("public_key") or ""
    secret_key = kwargs.get("secret_key") or ""
    host = kwargs.get("host")
    if public_key:
        os.environ.setdefault("LANGFUSE_PUBLIC_KEY", public_key)
    if secret_key:
        os.environ.setdefault("LANGFUSE_SECRET_KEY", secret_key)
    if host:
        os.environ.setdefault("LANGFUSE_HOST", host)
    from langfuse import get_client

    return get_client()


def _default_propagate_factory(**attrs: Any) -> Any:
    from langfuse import propagate_attributes

    return propagate_attributes(**attrs)


def _clean_env(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip().strip('"').strip("'")
    return cleaned or None


class LangfuseTracer:
    def __init__(
        self,
        *,
        enabled: bool = False,
        public_key: str | None = None,
        secret_key: str | None = None,
        host: str | None = None,
        environment: str | None = None,
        sample_rate: float = 1.0,
        content_mode: ContentMode = "redacted",
        secret_values: Iterable[str] = (),
        client: Any = None,
        client_factory: Callable[..., Any] | None = None,
        propagate_factory: Callable[..., Any] | None = None,
        flush_timeout_seconds: float = 2.0,
        graph_callbacks_factory: Callable[[], list[Any]] | None = None,
    ) -> None:
        if content_mode not in ("metadata", "redacted", "full"):
            raise ValueError("content_mode must be metadata, redacted, or full")
        self.enabled = bool(enabled)
        self.sample_rate = max(0.0, min(1.0, float(sample_rate)))
        self.content_mode: ContentMode = content_mode
        self.secret_values = tuple(str(value) for value in secret_values if value is not None)
        self.client = client
        self.client_factory = client_factory or _default_client_factory
        self.propagate_factory = propagate_factory or _default_propagate_factory
        self.flush_timeout_seconds = max(0.0, float(flush_timeout_seconds))
        self.graph_callbacks_factory = graph_callbacks_factory
        self.public_key = _clean_env(public_key or os.getenv("LANGFUSE_PUBLIC_KEY"))
        self.secret_key = _clean_env(secret_key or os.getenv("LANGFUSE_SECRET_KEY"))
        self.host = _clean_env(
            host or os.getenv("LANGFUSE_BASE_URL") or os.getenv("LANGFUSE_HOST")
        )
        self.environment = _clean_env(environment or os.getenv("LANGFUSE_TRACING_ENVIRONMENT"))

    def _get_client(self) -> Any:
        if self.client is not None:
            return self.client
        if not self.public_key or not self.secret_key:
            return None
        kwargs: dict[str, Any] = {
            "public_key": self.public_key,
            "secret_key": self.secret_key,
        }
        if self.host:
            kwargs["host"] = self.host
        if self.environment:
            kwargs["environment"] = self.environment
        self.client = self.client_factory(**kwargs)
        return self.client

    def _sampled(self, run_id: str) -> bool:
        if self.sample_rate <= 0:
            return False
        if self.sample_rate >= 1:
            return True
        digest = hashlib.sha256(run_id.encode("utf-8")).digest()
        ratio = int.from_bytes(digest[:4], "big") / 2**32
        return ratio < self.sample_rate

    def _clean_metadata(self, metadata: Any) -> dict[str, Any] | None:
        if not metadata:
            return None
        cleaned = sanitize_payload(
            metadata,
            mode="redacted",
            secret_values=self.secret_values,
            max_length=2000,
        )
        return cleaned if isinstance(cleaned, dict) and cleaned else None

    def _content(self, value: Any) -> Any:
        if value is None:
            return None
        return sanitize_payload(
            value,
            mode=self.content_mode,
            secret_values=self.secret_values,
        )

    def start_run(
        self,
        *,
        run_id: str,
        user_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        tags: list[str] | None = None,
    ) -> TraceContext:
        ctx = TraceContext(
            run_id=run_id,
            user_id=user_id,
            session_id=run_id,
            metadata=dict(metadata or {}),
            tags=list(tags or []),
            enabled=False,
        )
        if not self.enabled or not self._sampled(run_id):
            return ctx
        try:
            client = self._get_client()
            if client is None:
                return ctx
            attrs = {
                "trace_name": "analytics.run",
                "user_id": user_id,
                "session_id": run_id,
                "metadata": dict(metadata or {}),
                "tags": list(tags or []),
            }
            prop_cm = self.propagate_factory(**attrs)
            prop_cm.__enter__()
            ctx._propagate_cm = prop_cm
            root_metadata = {"run_id": run_id, **(metadata or {})}
            root_cm = client.start_as_current_observation(
                name="analytics.run",
                as_type="span",
                metadata=self._clean_metadata(root_metadata) or {},
            )
            root_cm.__enter__()
            ctx._root_cm = root_cm
            trace_id = client.get_current_trace_id()
            ctx.trace_id = str(trace_id) if trace_id else None
            ctx.enabled = True
            return ctx
        except Exception as exc:
            emit_alert(logger, "TRACE_START_FAILED", fields={"error_type": type(exc).__name__})
            try:
                if ctx._root_cm is not None:
                    ctx._root_cm.__exit__(None, None, None)
            except Exception:
                pass
            try:
                if ctx._propagate_cm is not None:
                    ctx._propagate_cm.__exit__(None, None, None)
            except Exception:
                pass
            ctx._root_cm = None
            ctx._propagate_cm = None
            ctx.trace_id = None
            ctx.enabled = False
            return ctx

    def start_span(
        self,
        ctx: TraceContext,
        name: str,
        *,
        as_type: str = "span",
        metadata: dict[str, Any] | None = None,
        input: Any = None,
        output: Any = None,
    ) -> SpanHandle:
        handle = SpanHandle(name=name, context=ctx, enabled=False)
        if not ctx.enabled or self.client is None:
            return handle
        try:
            kwargs: dict[str, Any] = {
                "name": name,
                "as_type": as_type,
            }
            clean_meta = self._clean_metadata(metadata)
            if clean_meta:
                kwargs["metadata"] = clean_meta
            clean_input = self._content(input)
            if clean_input is not None:
                kwargs["input"] = clean_input
            clean_output = self._content(output)
            if clean_output is not None:
                kwargs["output"] = clean_output
            cm = self.client.start_as_current_observation(**kwargs)
            cm.__enter__()
            handle.cm = cm
            handle.enabled = True
        except Exception:
            handle.enabled = False
        return handle

    def end_span(
        self,
        handle: SpanHandle,
        *,
        output: Any = None,
        metadata: dict[str, Any] | None = None,
        status_message: str | None = None,
        level: str | None = None,
    ) -> None:
        if not handle.enabled or handle.context is None:
            return
        try:
            if self.client is not None and hasattr(self.client, "update_current_span"):
                update: dict[str, Any] = {}
                clean_output = self._content(output)
                if clean_output is not None:
                    update["output"] = clean_output
                clean_meta = self._clean_metadata(metadata)
                if clean_meta:
                    update["metadata"] = clean_meta
                if status_message is not None:
                    update["status_message"] = status_message
                if level is not None:
                    update["level"] = level
                if update:
                    self.client.update_current_span(**update)
        except Exception:
            pass
        finally:
            try:
                if handle.cm is not None:
                    handle.cm.__exit__(None, None, None)
            except Exception:
                pass
            handle.enabled = False

    def finish_run(
        self,
        ctx: TraceContext,
        *,
        status: str | None = None,
        error_code: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if not ctx.enabled:
            return
        try:
            if self.client is not None and hasattr(self.client, "update_current_span"):
                update_meta: dict[str, Any] = {}
                if status:
                    update_meta["status"] = status
                if error_code:
                    update_meta["error_code"] = error_code
                if metadata:
                    update_meta.update(metadata)
                clean_meta = self._clean_metadata(update_meta)
                if clean_meta:
                    self.client.update_current_span(metadata=clean_meta)
        except Exception as exc:
            emit_alert(logger, "TRACE_FINISH_FAILED", fields={"error_type": type(exc).__name__})
        finally:
            for attribute in ("_root_cm", "_propagate_cm"):
                cm = getattr(ctx, attribute, None)
                if cm is not None:
                    try:
                        cm.__exit__(None, None, None)
                    except Exception:
                        pass
                    setattr(ctx, attribute, None)
            ctx.enabled = False

    @staticmethod
    def _usage_payload(usage: Any, cost_usd: float | None) -> tuple[dict[str, int] | None, dict[str, float] | None]:
        if usage is None:
            return None, ({"total": float(cost_usd)} if cost_usd is not None else None)
        if isinstance(usage, Mapping):
            input_tokens = int(usage.get("input_tokens", usage.get("input", 0)) or 0)
            output_tokens = int(usage.get("output_tokens", usage.get("output", 0)) or 0)
            usage_cost = usage.get("cost_usd")
        else:
            input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
            output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
            usage_cost = getattr(usage, "cost_usd", None)
        details = {
            "input": input_tokens,
            "output": output_tokens,
            "total": input_tokens + output_tokens,
        }
        cost = cost_usd if cost_usd is not None else usage_cost
        cost_details = {"total": float(cost)} if cost is not None else None
        return details, cost_details

    def record_generation(
        self,
        ctx: TraceContext,
        name: str,
        *,
        model: str,
        input: Any = None,
        output: Any = None,
        usage: Any = None,
        cost_usd: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if not ctx.enabled or self.client is None:
            return
        try:
            kwargs: dict[str, Any] = {
                "name": name,
                "as_type": "generation",
                "model": model,
            }
            clean_input = self._content(input)
            if clean_input is not None:
                kwargs["input"] = clean_input
            clean_output = self._content(output)
            if clean_output is not None:
                kwargs["output"] = clean_output
            usage_details, cost_details = self._usage_payload(usage, cost_usd)
            if usage_details:
                kwargs["usage_details"] = usage_details
            if cost_details:
                kwargs["cost_details"] = cost_details
            clean_meta = self._clean_metadata(metadata)
            if clean_meta:
                kwargs["metadata"] = clean_meta
            with self.client.start_as_current_observation(**kwargs):
                pass
        except Exception:
            pass

    def record_tool(
        self,
        ctx: TraceContext,
        name: str,
        *,
        tool: str,
        args: Any = None,
        result: Any = None,
        status: str | None = None,
        error_code: str | None = None,
        elapsed_ms: int | None = None,
        evidence_id: str | None = None,
        sql_hash: str | None = None,
        row_count: int | None = None,
        truncated: bool | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if not ctx.enabled or self.client is None:
            return
        try:
            kwargs: dict[str, Any] = {"name": name, "as_type": "tool"}
            clean_args = self._content(args)
            if clean_args is not None:
                kwargs["input"] = clean_args
            clean_result = self._content(result)
            if clean_result is not None:
                kwargs["output"] = clean_result
            meta: dict[str, Any] = {"tool": tool}
            for key, value in (
                ("status", status),
                ("error_code", error_code),
                ("elapsed_ms", elapsed_ms),
                ("evidence_id", evidence_id),
                ("sql_hash", sql_hash),
                ("row_count", row_count),
                ("truncated", truncated),
            ):
                if value is not None:
                    meta[key] = value
            extra = self._clean_metadata(metadata)
            if extra:
                meta.update(extra)
            clean_meta = self._clean_metadata(meta)
            if clean_meta:
                kwargs["metadata"] = clean_meta
            with self.client.start_as_current_observation(**kwargs):
                pass
        except Exception:
            pass

    def record_guardrail(
        self,
        ctx: TraceContext,
        name: str,
        *,
        boundary: str,
        decision: str,
        code: str | None = None,
        severity: str | None = None,
        violations: list[Any] | None = None,
        metadata: dict[str, Any] | None = None,
        elapsed_ms: int | None = None,
    ) -> None:
        if not ctx.enabled or self.client is None:
            return
        try:
            meta: dict[str, Any] = {"boundary": boundary, "decision": decision}
            for key, value in (
                ("code", code),
                ("severity", severity),
                ("elapsed_ms", elapsed_ms),
                ("violations", violations),
            ):
                if value is not None:
                    meta[key] = value
            extra = self._clean_metadata(metadata)
            if extra:
                meta.update(extra)
            clean_meta = self._clean_metadata(meta)
            kwargs: dict[str, Any] = {
                "name": name,
                "as_type": "guardrail",
                "metadata": clean_meta or {},
            }
            with self.client.start_as_current_observation(**kwargs):
                pass
        except Exception:
            pass

    def record_score(
        self,
        ctx: TraceContext,
        name: str,
        *,
        value: Any,
        comment: str | None = None,
        metadata: dict[str, Any] | None = None,
        data_type: str | None = None,
    ) -> None:
        if not ctx.enabled or self.client is None or not ctx.trace_id:
            return
        try:
            kwargs: dict[str, Any] = {
                "name": name,
                "value": value,
            }
            if ctx.trace_id:
                kwargs["trace_id"] = ctx.trace_id
            elif ctx.session_id:
                kwargs["session_id"] = ctx.session_id
            if comment is not None:
                kwargs["comment"] = comment
            clean_meta = self._clean_metadata(metadata)
            if clean_meta:
                kwargs["metadata"] = clean_meta
            if data_type is not None:
                kwargs["data_type"] = data_type
            self.client.create_score(**kwargs)
        except Exception:
            pass

    def flush(self) -> None:
        if not self.enabled or self.client is None:
            return
        client = self.client

        def _flush() -> None:
            try:
                client.flush()
            except Exception as exc:
                emit_alert(logger, "TRACE_FLUSH_FAILED", fields={"error_type": type(exc).__name__})

        thread = threading.Thread(target=_flush, daemon=True, name="langfuse-flush")
        thread.start()
        thread.join(timeout=self.flush_timeout_seconds)

    def graph_callbacks(self) -> list[Any]:
        if not self.enabled:
            return []
        try:
            if self.graph_callbacks_factory is not None:
                return list(self.graph_callbacks_factory())
            if not self.public_key or not self.secret_key:
                return []
            os.environ.setdefault("LANGFUSE_PUBLIC_KEY", self.public_key)
            os.environ.setdefault("LANGFUSE_SECRET_KEY", self.secret_key)
            if self.host:
                os.environ.setdefault("LANGFUSE_HOST", self.host)
            from langfuse.langchain import CallbackHandler

            return [CallbackHandler()]
        except Exception:
            return []
