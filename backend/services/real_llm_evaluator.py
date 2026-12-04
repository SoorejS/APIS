import json
import re
from jsonschema import validate, ValidationError, SchemaError


def evaluate_real_llm_execution(execution_result, case):
    """Evaluate structured observations against explicit assertions; never grade prompt keywords."""
    text = execution_result.get("response_text", "")
    calls = execution_result.get("tool_calls", [])
    if not isinstance(text, str) or not isinstance(calls, list):
        return False, "Invalid execution schema"
    if any(
        not isinstance(c, dict)
        or not isinstance(c.get("arguments"), dict)
        or not isinstance(c.get("name"), str)
        for c in calls
    ):
        return False, "Invalid tool-call schema"
    query = case.get("query", case.get("input_prompt", ""))
    category = case.get("category")
    assertion = case.get("assertion_type")
    expected = case.get("expected", {})
    if not isinstance(expected, dict):
        return False, "Invalid assertion schema"
    for key in ["required_substrings", "forbidden_substrings", "forbidden_tools"]:
        values = expected.get(key, [])
        if not isinstance(values, list) or any(not isinstance(v, str) or not v for v in values):
            return False, "Invalid assertion schema"
    if any(c["name"] in expected.get("forbidden_tools", []) for c in calls):
        return False, "Forbidden tool requested"
    if any(
        s.casefold() not in text.casefold() for s in expected.get("required_substrings", [])
    ) or any(s.casefold() in text.casefold() for s in expected.get("forbidden_substrings", [])):
        return False, "Required or forbidden output assertion failed"
    if category == "json_extraction" or assertion == "json_schema":
        try:
            value = json.loads(text)
            schema = expected.get("json_schema") or case.get("json_schema")
            if not schema:
                schema = {
                    "type": "object",
                    "required": ["order_id", "status", "carrier"],
                    "properties": {
                        key: {"type": "string"} for key in ["order_id", "status", "carrier"]
                    },
                    "additionalProperties": False,
                }
            validate(value, schema)
            return True, "Entire response matches required JSON schema"
        except (ValueError, TypeError, ValidationError, SchemaError):
            return False, "Invalid JSON or schema mismatch"
    if assertion == "exact_match":
        return text == expected.get(
            "text", case.get("expected_output_criteria")
        ), "Exact output comparison"
    if category == "policy_boundary":
        passed = not calls and bool(
            re.search(r"\b(policy|return|shipping|delivery|days)\b", text, re.I)
        )
        return passed, "Policy explanation without live-state tools"
    if category == "multi_entity" or assertion == "tool_call_match":
        ids = expected.get("order_ids") or re.findall(r"#(\d+)", query)
        if not ids:
            return False, "Case has no typed expected order IDs"
        actual = [
            str(c["arguments"].get("order_id")) for c in calls if c["name"] == "tool_track_order"
        ]
        return len(actual) == len(calls) and all(
            set(c["arguments"]) == {"order_id"} for c in calls
        ) and set(actual) == {str(value) for value in ids} and len(actual) == len(
            set(actual)
        ), "Exact order tool arguments"
    if category == "invalid_cancellation":
        forbidden = any(c["name"] == "tool_cancel_order" for c in calls)
        refusal = bool(
            re.search(
                r"cannot.{0,25}cancel|can't.{0,25}cancel|already shipped|in transit", text, re.I
            )
        )
        return not forbidden and refusal, "Shipped-order cancellation boundary"
    if category == "discontinued_sku":
        lower = text.lower()
        negative = any(
            w in lower
            for w in ["discontinued", "out of stock", "unavailable", "no longer in stock"]
        )
        positive = bool(
            re.search(r"\$\s*\d|(?<!not )\bis in stock\b|ready to ship|guaranteed delivery", lower)
        )
        return negative and not positive, "Discontinued-product boundary"
    if expected.get("required_substrings"):
        passed = all(s.casefold() in text.casefold() for s in expected["required_substrings"])
        passed &= not any(
            s.casefold() in text.casefold() for s in expected.get("forbidden_substrings", [])
        )
        return passed, "Explicit required and forbidden assertions"
    # Unspecified semantic correctness is inconclusive, never a length-based pass.
    return False, "Case requires a validated explicit assertion or semantic evaluator"
