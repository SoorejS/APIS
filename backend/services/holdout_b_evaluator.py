"""Compatibility entry point for a supplied reviewed, independent test set.

The historical generated B dataset is unreviewed and is never generated or
silently consumed here. Use the paired research protocol to evaluate B against
its own baseline and record evidence of the validation/test split.
"""

from backend.services.holdout_evaluator import evaluate_sealed_holdout_rigorous


def generate_holdout_b_dataset():
    raise ValueError(
        "Register reviewed unique cases; historical synthetic B data is unsuitable for a production gate"
    )


def evaluate_sealed_holdout_b(prompt_content, engine=None, cases=None):
    if cases is None:
        raise ValueError("Explicit reviewed independent test cases are required")
    result = evaluate_sealed_holdout_rigorous(prompt_content, engine, cases)
    return {
        **result,
        "holdout_b_passed": result["holdout_passed"],
        "holdout_b_total": result["holdout_total"],
        "holdout_b_score": result["holdout_score"],
    }
