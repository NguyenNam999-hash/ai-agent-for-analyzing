# Phase 0 Spikes (v2)

Reproducible throwaway spikes for `docs/agent-v2/10-delivery-plan.md` Phase 0.
They load `backend/.env` and `backend/.llm.env`; they never print secrets.

## Spike environment

```bash
mkdir -p /tmp/phase0 && cd /tmp/phase0
uv venv --python 3.12 spike-venv
uv pip install --python spike-venv/bin/python \
  langgraph langgraph-checkpoint-postgres 'psycopg[binary]' litellm langfuse
```

Observed resolved versions on 2026-12-27 (spike venv):

- `langgraph==1.3.6` (MIT)
- `langgraph-checkpoint-postgres==3.3.0` (MIT)
- `langgraph-checkpoint==4.4.2` (MIT)
- `langchain-core==1.9.7` (MIT)
- `litellm==1.115.1` (MIT)
- `langfuse==5.3.0` (MIT)
- `psycopg[binary]==3.2.3` (existing app pin; checkpointer re-verified with it; LGPL-3.0-only)

## Run

From repository root, using the spike venv:

```bash
SPIKE_PY=/tmp/phase0/spike-venv/bin/python
$SPIKE_PY scripts/phase0/check_versions.py
$SPIKE_PY scripts/phase0/litellm_parity.py
$SPIKE_PY scripts/phase0/langgraph_postgres.py
$SPIKE_PY scripts/phase0/langfuse_trace.py
```

`litellm_parity.py` makes real provider calls (small token caps) and needs
`LLM_API_KEY` in `backend/.llm.env` plus outbound network.
`langgraph_postgres.py` creates and drops a temporary `phase0_spike_*` schema in
the app database.
`langfuse_trace.py` uses `LANGFUSE_*` credentials from `backend/.env`; pass
`--fail-open-check` to also check bad-host flush behavior.
