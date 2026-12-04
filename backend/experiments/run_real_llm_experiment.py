"""Paired evaluation of fixed prompts on distinct validation and final test sets.

Live inference requires --live. Simulations never produce empirical attestations or deployments.
"""

import argparse
import hashlib
import json
import platform
from pathlib import Path
from backend.core.time import rfc3339, utcnow
from backend.schemas.evaluation_cases import validate_case_spec
from backend.services.real_llm_engine import RealLLMExecutionEngine
from backend.services.real_llm_evaluator import evaluate_real_llm_execution
from backend.services.simulation_engine import SimulatedLLMExecutionEngine
from backend.services.statistical_engine import (
    calculate_mcnemar_test,
    calculate_paired_bootstrap_ci,
    calculate_wilson_confidence_interval,
)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def load_dataset(path):
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    cases = document["cases"]
    if not document.get("version") or document.get("sha256") != digest(cases):
        raise ValueError("Dataset version or manifest hash mismatch")
    if len(cases) < 5 or len({c["query"].strip().casefold() for c in cases}) != len(cases):
        raise ValueError("At least five unique reviewed cases are required")
    for case in cases:
        validate_case_spec(case)
    return document


def run_protocol(baseline, candidate, validation, test_set, engine, simulation=False):
    if {c["query"].strip().casefold() for c in validation["cases"]} & {
        c["query"].strip().casefold() for c in test_set["cases"]
    }:
        raise ValueError("Validation and final test queries overlap")
    report = {
        "schema_version": 1,
        "provenance": "simulation" if simulation else "provider_inference",
        "created_at": rfc3339(utcnow()),
        "python": platform.python_version(),
        "evaluator_version": "structured-output-v2",
        "baseline_sha256": hashlib.sha256(baseline.encode()).hexdigest(),
        "candidate_sha256": hashlib.sha256(candidate.encode()).hexdigest(),
        "human_evaluation": "not_collected",
        "financial_cost_usd": None,
        "sets": {},
    }
    for label, dataset in [("validation", validation), ("final_test", test_set)]:
        records = []
        for case in dataset["cases"]:
            executions = [
                engine.execute_chat_completion(prompt, case["query"])
                for prompt in [baseline, candidate]
            ]
            if any(bool(result.get("simulation")) != simulation for result in executions):
                raise ValueError("Execution provenance does not match requested mode")
            outcomes = [evaluate_real_llm_execution(result, case)[0] for result in executions]
            records.append(
                {
                    "case": case,
                    "baseline": executions[0],
                    "candidate": executions[1],
                    "baseline_passed": outcomes[0],
                    "candidate_passed": outcomes[1],
                }
            )
        base = [r["baseline_passed"] for r in records]
        cand = [r["candidate_passed"] for r in records]
        report["sets"][label] = {
            "version": dataset["version"],
            "sha256": digest(dataset["cases"]),
            "total": len(records),
            "baseline_passed": sum(base),
            "candidate_passed": sum(cand),
            "delta_percentage_points": 100 * (sum(cand) - sum(base)) / len(base),
            "baseline_ci95": calculate_wilson_confidence_interval(sum(base), len(base)),
            "candidate_ci95": calculate_wilson_confidence_interval(sum(cand), len(cand)),
            "mcnemar": calculate_mcnemar_test(base, cand),
            "paired_delta_ci95": calculate_paired_bootstrap_ci(base, cand),
            "records": records,
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ["baseline", "candidate", "validation", "test-set", "output"]:
        parser.add_argument(f"--{name}", required=True, type=Path)
    parser.add_argument(
        "--provider", choices=["openai", "gemini", "claude", "ollama"], default="openai"
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--simulation", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Evidence output already exists; choose a new run path")
    engine = (
        SimulatedLLMExecutionEngine(seed=42)
        if args.simulation
        else RealLLMExecutionEngine(provider=args.provider)
    )
    report = run_protocol(
        args.baseline.read_text(encoding="utf-8"),
        args.candidate.read_text(encoding="utf-8"),
        load_dataset(args.validation),
        load_dataset(args.test_set),
        engine,
        args.simulation,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
    print(f"Recorded {report['provenance']} evidence at {args.output}; no deployment was changed.")


if __name__ == "__main__":
    main()
