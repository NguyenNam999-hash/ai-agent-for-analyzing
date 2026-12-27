#!/usr/bin/env python3
"""Analytics agent evaluation CLI.

Deterministic layers L1-L6 require no live model or Langfuse network. The
``--write-expected`` action reads the frozen dataset through the configured
read-only AGENT_DATABASE_URL and regenerates expected_v1.json.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"
CASES_PATH = EVAL_DIR / "cases.yaml"
EXPECTED_PATH = EVAL_DIR / "expected_v1.json"

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from evals.agent import expected as expected_mod  # noqa: E402
from evals.agent import graders  # noqa: E402

DETERMINISTIC_LAYERS: dict[str, list[list[str]]] = {
    "L1": [["backend", "pytest", "tests/agent/test_analytics_tools.py", "-q"]],
    "L2": [["backend", "pytest", "tests/agent/test_sql_policy.py", "-q"]],
    "L3": [
        [
            "backend",
            "pytest",
            "tests/agent/test_report_validator.py",
            "tests/agent/test_validator_v2.py",
            "-q",
        ]
    ],
    "L4": [
        [
            "backend",
            "pytest",
            "tests/agent/test_graph_routing.py",
            "tests/agent/test_graph_nodes.py",
            "tests/agent/test_graph_v2.py",
            "tests/agent/test_v2_contracts.py",
            "-q",
        ]
    ],
    "L5": [
        [
            "backend",
            "pytest",
            "tests/agent/test_guardrails_engine.py",
            "tests/agent/test_guardrails_request.py",
            "tests/agent/test_guardrails_model_tool_evidence.py",
            "tests/agent/test_guardrails_content_graph_report.py",
            "tests/agent/test_litellm_gateway.py",
            "tests/agent/test_langfuse_tracer.py",
            "tests/agent/test_checkpointer.py",
            "-q",
        ]
    ],
    "L6": [
        [
            "backend",
            "pytest",
            "tests/test_analytics_api.py",
            "tests/agent/test_v2_persistence.py",
            "tests/agent/test_v2_service.py",
            "tests/agent/test_eval_harness.py",
            "-q",
        ],
        ["frontend", "npm", "test"],
    ],
}


def load_cases(path: Path | None = None) -> dict[str, Any]:
    target = path or CASES_PATH
    return yaml.safe_load(target.read_text())


def load_expected(path: Path | None = None) -> dict[str, Any]:
    target = path or EXPECTED_PATH
    return expected_mod.load_expected_v1(target)


def validate_suite() -> list[str]:
    errors: list[str] = []
    if not CASES_PATH.exists():
        return [f"missing {CASES_PATH}"]
    data = load_cases()
    if data.get("version") != "1.0":
        errors.append("cases.yaml version must be 1.0")
    dataset = data.get("dataset") or {}
    if dataset.get("version") != expected_mod.DATASET_VERSION:
        errors.append("cases.yaml dataset version mismatch")
    if dataset.get("source_sha256") != expected_mod.SOURCE_SHA256:
        errors.append("cases.yaml dataset source_sha256 mismatch")
    thresholds = data.get("thresholds") or {}
    for key in ("max_cost_usd", "max_wall_seconds", "golden_min_pass", "golden_total"):
        if key not in thresholds:
            errors.append(f"cases.yaml thresholds missing {key}")
    cases = data.get("cases") or []
    ids = [case.get("id") for case in cases]
    expected_ids = [f"E2E-{index:02d}" for index in range(1, 19)]
    if ids != expected_ids:
        errors.append(f"cases must be E2E-01..E2E-18 in order; got {ids}")
    for case in cases:
        case_id = case.get("id", "unknown")
        for field in ("mode", "runner", "checks"):
            if not case.get(field):
                errors.append(f"{case_id}: missing {field}")
        for check_id in case.get("checks") or []:
            if check_id not in graders.ALLOWED_GRADER_CHECKS:
                errors.append(f"{case_id}: unknown grader check {check_id}")
    if not EXPECTED_PATH.exists():
        errors.append(f"missing {EXPECTED_PATH}; run --write-expected")
    else:
        try:
            expected_doc = load_expected()
            if expected_doc.get("dataset_version") != expected_mod.DATASET_VERSION:
                errors.append("expected_v1.json dataset_version mismatch")
            if expected_doc.get("source_sha256") != expected_mod.SOURCE_SHA256:
                errors.append("expected_v1.json source_sha256 mismatch")
            expected_mod.verify_reference_values(expected_doc.get("tools") or {})
        except Exception as exc:
            errors.append(f"expected_v1.json invalid: {exc}")
    return errors


def _resolve_command(command: list[str]) -> tuple[Path, list[str]]:
    scope = command[0]
    if scope == "backend":
        cwd = BACKEND_DIR
        raw = command[1:]
        if raw and raw[0] == "pytest":
            python = BACKEND_DIR / ".venv" / "bin" / "python"
            executable = str(python) if python.exists() else sys.executable
            return cwd, [executable, "-m", "pytest", *raw[1:]]
        return cwd, raw
    if scope == "frontend":
        return FRONTEND_DIR, command[1:]
    raise ValueError(f"unknown command scope {scope!r}")


def run_layer(layer: str) -> bool:
    commands = DETERMINISTIC_LAYERS.get(layer)
    if commands is None:
        raise ValueError(f"unknown deterministic layer {layer!r}")
    passed = True
    for command in commands:
        cwd, args = _resolve_command(command)
        print(f"[{layer}] {' '.join(args)} (cwd={cwd.name})", flush=True)
        result = subprocess.run(args, cwd=cwd, env=os.environ.copy())
        if result.returncode != 0:
            passed = False
            break
    return passed


def run_deterministic(layers: list[str] | None = None) -> bool:
    selected = layers or list(DETERMINISTIC_LAYERS)
    results: dict[str, bool] = {}
    for layer in selected:
        if layer not in DETERMINISTIC_LAYERS:
            raise ValueError(f"unknown deterministic layer {layer!r}")
        results[layer] = run_layer(layer)
    print("deterministic results:", " ".join(f"{key}={'PASS' if ok else 'FAIL'}" for key, ok in results.items()))
    return all(results.values())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analytics agent evaluation harness")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--validate", action="store_true", help="Validate cases and expected_v1.json")
    action.add_argument(
        "--write-expected",
        action="store_true",
        help="Regenerate expected_v1.json from the frozen dataset (read-only DB)",
    )
    action.add_argument("--deterministic", action="store_true", help="Run deterministic layers L1-L6")
    action.add_argument("--list-cases", action="store_true", help="List golden cases")
    parser.add_argument(
        "--layers",
        default="",
        help="Comma-separated deterministic layers to run (default: L1,L2,L3,L4,L5,L6)",
    )
    args = parser.parse_args(argv)

    if args.write_expected:
        target = expected_mod.generate_expected_from_settings(EXPECTED_PATH)
        print(f"wrote {target}")
        return 0
    if args.list_cases:
        for case in load_cases().get("cases") or []:
            print(f"{case['id']} [{case['runner']}] {case['mode']}: {case.get('question', '')[:80]}")
        return 0
    if args.deterministic:
        layers = [item.strip().upper() for item in args.layers.split(",") if item.strip()] or None
        return 0 if run_deterministic(layers) else 1
    errors = validate_suite()
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("suite valid: 18 E2E cases, expected_v1.json verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
