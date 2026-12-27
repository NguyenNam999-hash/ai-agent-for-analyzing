"""Phase 0 spike: LangGraph sync graph + PostgresSaver in an isolated schema."""

from __future__ import annotations

import operator
import uuid
from pathlib import Path
from typing import Annotated, TypedDict

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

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


class EventState(TypedDict, total=False):
    x: int
    events: Annotated[list[str], operator.add]
    done: bool


class PydanticState(BaseModel):
    x: int = 0


def main() -> None:
    env = load_env(ROOT / "backend/.env")
    dsn = env["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
    import psycopg

    schema = "phase0_spike_" + uuid.uuid4().hex[:10]
    admin = psycopg.connect(dsn, autocommit=True)
    admin.execute(f'CREATE SCHEMA "{schema}"')
    print("schema", schema)
    try:
        conn = psycopg.connect(dsn, autocommit=True, options=f"-c search_path={schema},public")
        saver = PostgresSaver(conn)
        saver.setup()

        def inc(state: EventState) -> dict:
            return {"x": state.get("x", 0) + 1, "events": ["inc"]}

        def note(state: EventState) -> dict:
            return {"events": ["note"], "done": True}

        builder = StateGraph(EventState)
        builder.add_node("inc", inc)
        builder.add_node("note", note)
        builder.add_edge(START, "inc")
        builder.add_edge("inc", "note")
        builder.add_edge("note", END)
        graph = builder.compile(checkpointer=saver)
        config = {
            "configurable": {"thread_id": "phase0-" + uuid.uuid4().hex},
            "recursion_limit": 10,
        }
        result = graph.invoke({"x": 0, "events": ["start"]}, config)
        state = graph.get_state(config)
        print("invoke", result, "next", state.next)

        tables = [
            row[0]
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema=%s ORDER BY 1",
                (schema,),
            ).fetchall()
        ]
        checkpoint_rows = conn.execute(
            f'SELECT count(*) FROM "{schema}".checkpoints'
        ).fetchone()[0]
        blob_rows = conn.execute(
            f'SELECT count(*) FROM "{schema}".checkpoint_blobs'
        ).fetchone()[0]
        print("tables", tables, "checkpoint_rows", checkpoint_rows, "blob_rows", blob_rows)

        class LoopState(TypedDict, total=False):
            n: int

        def loop(state: LoopState) -> dict:
            return {"n": state.get("n", 0) + 1}

        loop_builder = StateGraph(LoopState)
        loop_builder.add_node("loop", loop)
        loop_builder.add_edge(START, "loop")
        loop_builder.add_conditional_edges("loop", lambda _: "loop")
        try:
            loop_builder.compile(checkpointer=saver).invoke(
                {"n": 0},
                {
                    "configurable": {"thread_id": "phase0-loop-" + uuid.uuid4().hex},
                    "recursion_limit": 4,
                },
            )
            print("recursion_limit", "NO_ERROR")
        except GraphRecursionError:
            print("recursion_limit", "GraphRecursionError")

        # Pydantic state + sync graph invocation inside a worker-like thread.
        pydantic_builder = StateGraph(PydanticState)
        pydantic_builder.add_node("inc", lambda s: {"x": s.x + 1})
        pydantic_builder.add_edge(START, "inc")
        pydantic_builder.add_edge("inc", END)
        pydantic_result = pydantic_builder.compile().invoke({"x": 1})
        print("pydantic_state", pydantic_result)
        conn.close()
    finally:
        admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        admin.close()
        print("schema_dropped", schema)


if __name__ == "__main__":
    main()
