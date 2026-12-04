"""Verify saved evidence, rather than asserting an unmeasured historical score."""

import argparse
import json
from pathlib import Path
from backend.experiments.run_real_llm_experiment import digest
from backend.services.real_llm_evaluator import evaluate_real_llm_execution
from backend.services.statistical_engine import (
    calculate_mcnemar_test,
    calculate_wilson_confidence_interval,
    calculate_paired_bootstrap_ci,
)


def verify_evidence(report):
    if set(report.get("sets", {})) != {"validation", "final_test"} or report.get(
        "provenance"
    ) not in {"simulation", "provider_inference"}:
        raise ValueError("Missing protocol sets or provenance")
    queries = []
    for name, group in report["sets"].items():
        records = group["records"]
        if len(records) < 5 or len({r["case"]["query"].strip().casefold() for r in records}) != len(
            records
        ):
            raise ValueError("Insufficient or repeated observations")
        queries.append({r["case"]["query"].strip().casefold() for r in records})
        if group["sha256"] != digest([r["case"] for r in records]):
            raise ValueError("Dataset hash differs from evidence")
        for arm in ["baseline", "candidate"]:
            observed = [evaluate_real_llm_execution(r[arm], r["case"])[0] for r in records]
            if any(
                bool(r[arm].get("simulation")) != (report["provenance"] == "simulation")
                for r in records
            ):
                raise ValueError("Inconsistent execution provenance")
            if (
                any(value != r[f"{arm}_passed"] for value, r in zip(observed, records, strict=True))
                or sum(observed) != group[f"{arm}_passed"]
            ):
                raise ValueError(f"{name}: recomputed outcomes differ")
        if len(records) != group["total"]:
            raise ValueError("Evidence denominator mismatch")
        delta = 100 * (group["candidate_passed"] - group["baseline_passed"]) / len(records)
        if abs(delta - group["delta_percentage_points"]) > 1e-9:
            raise ValueError("Reported delta mismatch")
        base = [r["baseline_passed"] for r in records]
        cand = [r["candidate_passed"] for r in records]
        recomputed = {
            "baseline_ci95": calculate_wilson_confidence_interval(sum(base), len(base)),
            "candidate_ci95": calculate_wilson_confidence_interval(sum(cand), len(cand)),
            "mcnemar": calculate_mcnemar_test(base, cand),
            "paired_delta_ci95": calculate_paired_bootstrap_ci(base, cand),
        }
        for key, value in recomputed.items():
            if json.dumps(value, sort_keys=True) != json.dumps(group[key], sort_keys=True):
                raise ValueError("Reported statistics mismatch")
    if queries[0] & queries[1]:
        raise ValueError("Validation and final test overlap")
    return {
        "status": "verified_arithmetic",
        "provenance": report["provenance"],
        "provider_requests_independently_verified": False,
        "human_study_verified": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(verify_evidence(json.loads(args.evidence.read_text(encoding="utf-8"))), indent=2)
    )


if __name__ == "__main__":
    main()
