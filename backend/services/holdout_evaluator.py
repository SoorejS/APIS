import hashlib
import json
from pathlib import Path
from backend.services.real_llm_engine import RealLLMExecutionEngine
from backend.services.real_llm_evaluator import evaluate_real_llm_execution
from backend.services.statistical_engine import calculate_wilson_confidence_interval
from backend.schemas.evaluation_cases import validate_case_spec

DATA = Path(__file__).resolve().parents[1] / "data"


def load_sealed_holdout_cases():
    cases = json.loads((DATA / "holdout_dataset_sealed.json").read_text(encoding="utf-8"))
    manifest = json.loads((DATA / "holdout_manifest.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest()
    if digest != manifest["sha256_hash"]:
        raise ValueError("Holdout manifest hash mismatch")
    return cases


def evaluate_prompt_against_case(prompt_content, case, engine=None):
    result = (engine or RealLLMExecutionEngine()).execute_chat_completion(
        prompt_content, case.get("query", case.get("input_prompt", ""))
    )
    if result.get("simulation"):
        raise ValueError("Simulation is not permitted in a production holdout gate")
    return evaluate_real_llm_execution(result, case)[0]


def evaluate_sealed_holdout_rigorous(prompt_content, engine=None, cases=None):
    cases = load_sealed_holdout_cases() if cases is None else cases
    for case in cases:
        validate_case_spec(case)
    # Repeated queries are not independent samples.
    unique = {c["query"].strip().casefold(): c for c in cases}
    engine = engine or RealLLMExecutionEngine()
    results = []
    categories = {}
    archetypes = {}
    for case in unique.values():
        result = engine.execute_chat_completion(prompt_content, case["query"])
        if result.get("simulation"):
            raise ValueError("Simulation cannot satisfy a holdout gate")
        passed, reason = evaluate_real_llm_execution(result, case)
        results.append(
            {
                "case_id": case.get("id"),
                "query_hash": hashlib.sha256(case["query"].encode()).hexdigest(),
                "passed": passed,
                "reason": reason,
                "execution": result,
            }
        )
        for target, key in [
            (categories, case.get("category", "other")),
            (archetypes, case.get("archetype", "other")),
        ]:
            pair = target.setdefault(key, [0, 0])
            pair[0] += int(passed)
            pair[1] += 1
    count = sum(r["passed"] for r in results)
    total = len(results)
    if not total:
        raise ValueError("Holdout is empty")
    return {
        "holdout_passed": count,
        "holdout_total": total,
        "holdout_score": 100 * count / total,
        "confidence_interval_95": calculate_wilson_confidence_interval(count, total),
        "per_category_scores": {k: 100 * v[0] / v[1] for k, v in categories.items()},
        "per_archetype_scores": {k: 100 * v[0] / v[1] for k, v in archetypes.items()},
        "hard_negative_passed": archetypes.get("hard_negative", [0, 0])[0],
        "evidence": results,
        "dataset_hash": hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest(),
    }


evaluate_sealed_holdout = evaluate_sealed_holdout_rigorous
