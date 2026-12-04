import json
from backend.services.real_llm_engine import RealLLMExecutionEngine
from backend.services.real_llm_evaluator import evaluate_real_llm_execution
from backend.schemas.evaluation_cases import validate_case_spec


def evaluate_candidate_on_living_benchmark(prompt_content, suite, engine=None):
    cases = list(suite.cases) if suite and not suite.is_demo else []
    if any(not c.is_validated or c.is_demo for c in cases):
        raise ValueError("Every case must be reviewed and belong to a production suite")
    if not cases:
        raise ValueError("At least one validated production benchmark case is required")
    engine = engine or RealLLMExecutionEngine()
    evidence = []
    by_arch = {}
    by_pattern = {}
    for c in cases:
        try:
            expected = json.loads(c.expected_output_criteria)
        except ValueError:
            raise ValueError(
                "Validated benchmark assertions must contain a structured JSON specification"
            ) from None
        if not isinstance(expected, dict):
            raise ValueError("Validated benchmark assertions must be an object")
        case = {
            "query": c.input_prompt,
            "assertion_type": c.assertion_type,
            "expected": expected,
            "category": expected.get("category"),
            "negative_constraint": c.negative_constraint,
        }
        validate_case_spec(case)
        execution = engine.execute_chat_completion(prompt_content, c.input_prompt)
        if execution.get("simulation"):
            raise ValueError("Simulation cannot satisfy a benchmark gate")
        passed, reason = evaluate_real_llm_execution(execution, case)
        evidence.append(
            {"case_id": str(c.id), "passed": passed, "reason": reason, "execution": execution}
        )
        for dest, key in [(by_arch, c.archetype), (by_pattern, str(c.pattern_id))]:
            pair = dest.setdefault(key, [0, 0])
            pair[0] += int(passed)
            pair[1] += 1
    count = sum(item["passed"] for item in evidence)
    return {
        "passed_count": count,
        "total_count": len(cases),
        "overall_score": 100 * count / len(cases),
        **{
            f"{key}_score": 100 * by_arch.get(arch, [0, 1])[0] / by_arch.get(arch, [0, 1])[1]
            for key, arch in [
                ("regression", "regression"),
                ("edge_case", "edge_case"),
                ("hard_negative", "hard_negative"),
            ]
        },
        "hard_negative_passed": by_arch.get("hard_negative", [0, 0])[0],
        "per_pattern_breakdown": {k: 100 * v[0] / v[1] for k, v in by_pattern.items()},
        "evidence": evidence,
    }
