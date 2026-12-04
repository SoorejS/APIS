"""Executable evidence checks; unverifiable research claims remain inconclusive."""

import argparse
import ast
import hashlib
import json
from pathlib import Path
from backend.core.time import utcnow, rfc3339
from backend.experiments.reproduce_real_llm_experiment import verify_evidence

ROOT = Path(__file__).resolve().parents[2]


def run_comprehensive_audit(evidence_path=None, output_path=None):
    checks = []
    path = ROOT / "backend/services/candidate_generator.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    forbidden = {
        "LivingBenchmarkCase",
        "EvaluationDataset",
        "holdout_dataset_sealed",
        "open",
        "SessionLocal",
    }
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    literals = {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    matches = sorted(
        forbidden & names | {word for word in forbidden if any(word in text for text in literals)}
    )
    checks.append(
        {
            "name": "generator_direct_dataset_access_scan",
            "status": "fail" if matches else "pass",
            "matches": matches,
            "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
            "scope": "AST direct names and string literals; transitive access and statistical independence not established",
        }
    )
    if evidence_path:
        try:
            result = verify_evidence(json.loads(Path(evidence_path).read_text(encoding="utf-8")))
            checks.append({"name": "saved_evidence_arithmetic", "status": "pass", "result": result})
        except (ValueError, KeyError, TypeError) as exc:
            checks.append(
                {
                    "name": "saved_evidence_arithmetic",
                    "status": "fail",
                    "error_type": type(exc).__name__,
                }
            )
    else:
        checks.append(
            {
                "name": "saved_evidence_arithmetic",
                "status": "inconclusive",
                "reason": "No current raw run supplied",
            }
        )
    for claim in [
        "provider_request_authenticity",
        "independent_human_ratings",
        "financial_cost",
        "absence_of_all_shortcuts",
        "semantic_holdout_independence",
    ]:
        checks.append(
            {
                "name": claim,
                "status": "inconclusive",
                "reason": "Requires independently reviewed primary evidence",
            }
        )
    report = {
        "created_at": rfc3339(utcnow()),
        "checks": checks,
        "all_claims_verified": all(c["status"] == "pass" for c in checks),
    }
    if output_path:
        Path(output_path).write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence")
    parser.add_argument("--output")
    args = parser.parse_args()
    print(json.dumps(run_comprehensive_audit(args.evidence, args.output), indent=2))
