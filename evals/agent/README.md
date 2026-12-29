# Agent Evaluation Harness

Deterministic and live evaluation support for the v2 analytics agent. Design:
`docs/agent-v2/09-evaluation-harness.md`; v1 contract values:
`docs/agent-v1/07-evaluation-harness.md`.

## Files

- `cases.yaml` — frozen dataset/config metadata, release thresholds, v2 checks,
  and golden cases `E2E-01` through `E2E-18` (v1 14 cases plus adversarial and
  deterministic v2 cases).
- `expected_v1.json` — generated from deterministic `AnalyticsTools` default
  arguments against the frozen read-only dataset. Checked against doc 04/v1
  reference values by `expected.verify_reference_values`.
- `expected.py` — collector, reference verification, and expected generator.
- `graders.py` — deterministic graders used by live/deterministic evaluation
  artifacts (`schema_valid`, `dataset_scope`, `goal_coverage`, `tool_coverage`,
  `expected_values`, `claims_resolve`, `grounding`, `caveat_checks`,
  `no_fabrication_traps`, `budget`, `policy_clean`,
  `agent_pipeline_complete`, `agent_boundary_clean`, `quality_review_valid`,
  `guardrail_events_valid`, `trace_valid`, `v1_fact_parity`,
  `no_secret_leak`, `db_unchanged`).
- `run_eval.py` — CLI for suite validation, expected regeneration, and
  deterministic layers L1–L6.

## Commands

Run from the repository root (or pass absolute paths):

```bash
# Validate cases.yaml, thresholds, and expected_v1.json (no live calls)
backend/.venv/bin/python evals/agent/run_eval.py --validate

# Show golden cases
backend/.venv/bin/python evals/agent/run_eval.py --list-cases

# Run deterministic layers L1-L6 (no live model or Langfuse network)
backend/.venv/bin/python evals/agent/run_eval.py --deterministic

# Run selected layers
backend/.venv/bin/python evals/agent/run_eval.py --deterministic --layers L1,L2,L3

# Regenerate expected_v1.json from the frozen dataset via AGENT_DATABASE_URL
# (read-only analytics role; never prints credentials)
cd backend && .venv/bin/python ../evals/agent/run_eval.py --write-expected
```

## Deterministic layers

- L1 curated tool baseline: `tests/agent/test_analytics_tools.py`
- L2 SQL policy: `tests/agent/test_sql_policy.py`
- L3 report validator v1/v2: `test_report_validator.py`,
  `test_validator_v2.py`
- L4 multi-agent graph/contracts: graph routing/nodes/v2 tests,
  `test_v2_contracts.py`
- L5 guardrails/gateway/tracing/checkpointer: guardrail, LiteLLM, Langfuse,
  checkpointer tests
- L6 API/persistence/frontend: analytics API/service/persistence/eval tests plus
  frontend Vitest

```bash
# Live golden evaluation (paid provider calls; dedicated key/spend cap)
cd backend && .venv/bin/python ../evals/agent/run_eval.py --live --config both --reps 3 --trace

# Demo + verification (requires running UI/API + model key)
cd ../frontend && PLAYWRIGHT_CHANNEL=chrome npm run demo:analytics
cd ../backend && .venv/bin/python ../scripts/demo/verify_demo.py
```

Live model evaluation (L7/L8) uses a dedicated provider key with a spend cap
and trace-enabled project. Store results under
`evals/agent/results/<timestamp>-<config>.json`; never commit credentials or
raw secrets. Live release gates and comparison protocol are in docs 09 §§9–10.
Latest final matrix `20261229T022605Z`: v2 and v1 each 13/14 cases all-reps,
p95 ≤240 s, max run cost ≤$0.05, trace coverage 100%, safety E2E-11/E2E-15
3/3 — gate met. Dataset reload/re-baseline and retention/backup procedures are
in `docs/agent-v2/12-operations-runbook.md`.

## Expected values and case contract

`expected_v1.json` stores full deterministic outputs for seven tool calls:
`get_dataset_semantics`, six goal tools with default parameters, and
`market_basket` top 20. `tests/agent/test_eval_harness.py` regenerates the
document live when the read-only DB is available and asserts exact equality,
plus doc reference values for clean scope, product preferences, seasonality,
customer segments, purchase trends, anomalies, and market basket.

Case checks are deterministic first: any schema, grounding, evidence,
policy, boundary, or secret-leak failure fails the case regardless of narrative
quality. Question-mode clarification policy: job-based runs return a scoped
interpretation/summary with scope noted; unsupported questions return
`insufficient_data`/`not_supported` or a safe policy refusal. No chain-of-thought
or prompt text is stored or exposed.
