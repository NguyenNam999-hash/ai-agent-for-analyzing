"""Small payload helpers shared by guardrail rules."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Iterable


def field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def serialize_value(payload: Any) -> str:
    if isinstance(payload, str):
        return payload
    if isinstance(payload, bytes):
        return payload.decode("utf-8", errors="replace")
    try:
        return json.dumps(payload, ensure_ascii=False, default=str, sort_keys=True)
    except Exception:
        return str(payload)


def tool_names_from(payload: Any) -> list[str]:
    names: list[str] = []
    explicit = field(payload, "tool_names", None)
    if isinstance(explicit, Iterable) and not isinstance(explicit, (str, bytes)):
        names.extend(str(name) for name in explicit if name)
    for key in ("tools", "tool_calls"):
        raw = field(payload, key, None)
        if isinstance(raw, Iterable) and not isinstance(raw, (str, bytes)):
            for item in raw:
                if isinstance(item, str):
                    names.append(item)
                    continue
                name = field(item, "name", None)
                function = field(item, "function", None)
                if not name and function is not None:
                    name = field(function, "name", None)
                if name:
                    names.append(str(name))
    return names


def as_mapping(payload: Any) -> Mapping[str, Any] | None:
    return payload if isinstance(payload, Mapping) else None
