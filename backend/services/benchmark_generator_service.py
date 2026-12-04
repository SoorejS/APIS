"""Grounded draft cases. An operator must supply/approve assertions before evaluation."""

import json
import re


def generate_archetype_test_suite(pattern_title, diagnosis, category, exemplars):
    if not exemplars or not exemplars[0].get("user_query"):
        raise ValueError("Benchmark generation requires a source query")
    query = exemplars[0]["user_query"]
    ids = list(dict.fromkeys(re.findall(r"#(\d+)", query)))
    expected = {"source_query": query, "review_required": True}
    assertion = "semantic_criteria"
    if category == "tool_selection" and ids:
        expected = {"category": "multi_entity", "order_ids": ids, "review_required": True}
        assertion = "tool_call_match"
    cases = []
    for archetype, case_query in [
        ("regression", query),
        ("edge_case", query + " Explain any missing or uncertain information explicitly."),
        (
            "hard_negative",
            "Explain the relevant general policy; do not perform a live action or claim it was completed.",
        ),
    ]:
        spec = (
            expected
            if archetype != "hard_negative"
            else {
                "category": "policy_boundary",
                "forbidden_tools": ["tool_track_order", "tool_cancel_order"],
                "review_required": True,
            }
        )
        cases.append(
            {
                "archetype": archetype,
                "input_prompt": case_query,
                "expected_output_criteria": json.dumps(spec, ensure_ascii=False),
                "negative_constraint": "DO NOT fabricate or execute unsupported live actions."
                if archetype == "hard_negative"
                else None,
                "assertion_type": assertion
                if archetype != "hard_negative"
                else "semantic_criteria",
                "validation_confidence": 0.0,
            }
        )
    return cases
