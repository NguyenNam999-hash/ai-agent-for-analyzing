"""Phase 0 live parity spike for LiteLLM -> OpenCode Go / DeepSeek."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def main() -> None:
    env = {**load_env(ROOT / "backend/.env"), **load_env(ROOT / "backend/.llm.env")}
    api_key = env.get("LLM_API_KEY")
    if not api_key:
        raise SystemExit("LLM_API_KEY is required in backend/.llm.env")

    os.environ["LITELLM_TELEMETRY"] = "False"
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    import litellm

    litellm.telemetry = False
    litellm.callbacks = []
    litellm.suppress_debug_info = True

    base_url = env.get("LLM_BASE_URL") or "https://opencode.ai/inference/go/openai/v1"
    model_id = env.get("LLM_MODEL") or "deepseek-v4.1-flash"
    model = f"openai/{model_id}"
    common = {
        "model": model,
        "api_base": base_url,
        "api_key": api_key,
        "reasoning_effort": os.getenv("AGENT_MODEL_VARIANT", "low"),
        "extra_headers": {
            "User-Agent": "analyze-agent-phase0",
            "x-opencode-session": "phase0-litellm-parity",
        },
        "num_retries": 0,
        "timeout": 60,
    }
    print(f"model={model} api_base={base_url} key_set={bool(api_key)}")

    # 1. Basic completion + reasoning field + usage.
    started = time.time()
    response = litellm.completion(
        **common,
        messages=[{"role": "user", "content": "Reply with exactly: PHASE0_OK"}],
        max_tokens=64,
    )
    message = response.choices[0].message
    usage = response.usage.model_dump()
    print(
        "smoke",
        "elapsed_s=", round(time.time() - started, 2),
        "finish=", response.choices[0].finish_reason,
        "content=", repr(message.content),
        "reasoning_present=", bool(getattr(message, "reasoning_content", None)),
        "prompt_tokens=", usage.get("prompt_tokens"),
        "completion_tokens=", usage.get("completion_tokens"),
        "cached_tokens=", (usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
        "cost_attr=", getattr(response.usage, "cost", None),
        "hidden_cost=", getattr(response, "_hidden_params", {}).get("response_cost"),
    )

    # 2. Multiple tool calls in one turn + tool-result round trip.
    tools = [
        {
            "type": "function",
            "function": {
                "name": "lookup_metric",
                "description": "Return a metric value.",
                "parameters": {
                    "type": "object",
                    "properties": {"metric": {"type": "string"}},
                    "required": ["metric"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "complete_analysis",
                "description": "Finish analysis.",
                "parameters": {
                    "type": "object",
                    "properties": {"status": {"type": "string"}},
                    "required": ["status"],
                    "additionalProperties": False,
                },
            },
        },
    ]
    multi = litellm.completion(
        **common,
        messages=[
            {
                "role": "user",
                "content": (
                    "Call lookup_metric with metric=\"revenue\", then call "
                    "complete_analysis with status=\"ok\". Call both tools in this same turn."
                ),
            }
        ],
        tools=tools,
        tool_choice="auto",
        max_tokens=256,
    )
    multi_message = multi.choices[0].message
    calls = multi_message.tool_calls or []
    print(
        "multi_tool",
        "count=", len(calls),
        "names=", [call.function.name for call in calls],
        "finish=", multi.choices[0].finish_reason,
    )

    # 3. Tool call round trip with tool result observation.
    if calls:
        first = calls[0]
        messages = [
            {"role": "user", "content": "What is the metric value?"},
            multi_message.model_dump(),
            {
                "role": "tool",
                "tool_call_id": first.id,
                "name": first.function.name,
                "content": json.dumps({"ok": True, "value": 591028663200}),
            },
        ]
        roundtrip = litellm.completion(
            **common, messages=messages, tools=tools, tool_choice="auto", max_tokens=128
        )
        print(
            "tool_roundtrip",
            "finish=", roundtrip.choices[0].finish_reason,
            "content=", repr(roundtrip.choices[0].message.content),
            "tool_calls=", len(roundtrip.choices[0].message.tool_calls or []),
        )

    # 4. Structured output / strict JSON schema.
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "verdict": {"type": "string", "enum": ["pass", "revise", "block"]},
            "score": {"type": "integer", "minimum": 0, "maximum": 100},
            "summary": {"type": "string"},
        },
        "required": ["verdict", "score", "summary"],
    }
    structured = litellm.completion(
        **common,
        messages=[
            {
                "role": "user",
                "content": "Review a report as pass with score 92 and a short summary.",
            }
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "QualityReview", "strict": True, "schema": schema},
        },
        max_tokens=1024,
    )
    content = structured.choices[0].message.content
    print(
        "structured",
        "finish=", structured.choices[0].finish_reason,
        "parsed=", json.loads(content) if content else None,
    )


if __name__ == "__main__":
    main()
