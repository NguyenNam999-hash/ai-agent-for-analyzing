"""Phase 0 spike: Langfuse auth, LangGraph CallbackHandler, generation span, fail-open."""

from __future__ import annotations

import operator
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Annotated, TypedDict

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
    env = load_env(ROOT / "backend/.env")
    os.environ["LANGFUSE_PUBLIC_KEY"] = env["LANGFUSE_PUBLIC_KEY"]
    os.environ["LANGFUSE_SECRET_KEY"] = env["LANGFUSE_SECRET_KEY"]
    os.environ["LANGFUSE_HOST"] = env.get("LANGFUSE_BASE_URL") or env["LANGFUSE_HOST"]
    os.environ["LANGFUSE_TRACING_ENVIRONMENT"] = "phase0-spike"

    from langfuse import get_client, propagate_attributes
    from langfuse.langchain import CallbackHandler
    from langgraph.graph import END, START, StateGraph

    lf = get_client()
    print("host", env.get("LANGFUSE_BASE_URL") or env.get("LANGFUSE_HOST"))
    print("auth_check", lf.auth_check())

    handler = CallbackHandler()
    trace_id: str | None = None

    class State(TypedDict, total=False):
        x: int
        events: Annotated[list[str], operator.add]

    def fake_model_call(prompt: str) -> str:
        with lf.start_as_current_observation(
            name="model.data_analyst",
            as_type="generation",
            model="deepseek-v4.1-flash",
            input={"prompt": prompt},
            output={"content": "ok"},
            usage_details={"input": 10, "output": 5, "total": 15},
            cost_details={"total": 0.0001},
            metadata={"variant": "low", "agent": "data_analyst"},
        ):
            return "ok"

    def node_a(state: State) -> dict:
        fake_model_call("hello")
        return {"x": state.get("x", 0) + 1, "events": ["node_a"]}

    def node_b(state: State) -> dict:
        return {"events": ["node_b"]}

    builder = StateGraph(State)
    builder.add_node("node_a", node_a)
    builder.add_node("node_b", node_b)
    builder.add_edge(START, "node_a")
    builder.add_edge("node_a", "node_b")
    builder.add_edge("node_b", END)
    graph = builder.compile()
    session_id = "phase0-trace-" + uuid.uuid4().hex[:10]

    with propagate_attributes(
        trace_name="phase0.analytics.run",
        user_id="phase0-user",
        session_id=session_id,
        tags=["phase0", "agent-v2"],
        metadata={"run_id": session_id, "graph_version": "graph-v2"},
    ):
        with lf.start_as_current_observation(name="analytics.run", as_type="span"):
            result = graph.invoke(
                {"x": 0, "events": ["start"]},
                config={"callbacks": [handler], "run_name": "phase0-graph"},
            )
            trace_id = lf.get_current_trace_id()
            if trace_id:
                lf.create_score(name="phase0.completed", value=1.0, trace_id=trace_id)

    print("graph_result", result)
    print("trace_id", trace_id)
    print("trace_url", lf.get_trace_url(trace_id=trace_id) if trace_id else None)
    started = time.time()
    lf.flush()
    print("flush_s", round(time.time() - started, 2))

    if trace_id:
        # Langfuse ingestion is eventually consistent; allow a short poll.
        for _ in range(5):
            try:
                observations = lf.api.observations.get_many(trace_id=trace_id, limit=50)
                items = getattr(observations, "data", []) or []
                if items:
                    print(
                        "observations",
                        [
                            (getattr(item, "name", None), getattr(item, "type", None))
                            for item in items
                        ],
                    )
                    break
            except Exception as exc:  # pragma: no cover - diagnostic only
                print("observation_fetch_error", type(exc).__name__, str(exc)[:200])
                break
            time.sleep(1)

    if "--fail-open-check" in sys.argv:
        from langfuse import Langfuse

        bad = Langfuse(
            public_key="pk-lf-invalid",
            secret_key="sk-lf-invalid",
            host="http://127.0.0.1:9",
            timeout=2,
        )
        started = time.time()
        with bad.start_as_current_observation(name="phase0.failopen", as_type="span"):
            pass
        bad.flush()
        print("fail_open_flush_s", round(time.time() - started, 2))


if __name__ == "__main__":
    main()
