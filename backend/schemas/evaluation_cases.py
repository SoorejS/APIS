"""Validate reviewed assertions before any paid inference or promotion decision."""

import json
import re
from jsonschema import Draft202012Validator, SchemaError

ASSERTIONS = {"json_schema", "exact_match", "tool_call_match", "semantic_criteria"}


def referenced_order_ids(query):
    return [a or b for a, b in re.findall(r"#(\d+)\b|\b(ORD-\d+)\b", query)]


def validate_case_spec(case):
    if not isinstance(case, dict):
        raise ValueError("Each case must be an object")
    query, expected = case.get("query"), case.get("expected")
    if (
        not isinstance(query, str)
        or not query.strip()
        or len(query) > 16000
        or not isinstance(expected, dict)
    ):
        raise ValueError("A bounded query and structured expected assertions are required")
    assertion = case.get("assertion_type")
    if assertion not in ASSERTIONS:
        raise ValueError("Unsupported assertion type")
    category = case.get("category", expected.get("category"))
    if category is not None and (not isinstance(category, str) or len(category) > 100):
        raise ValueError("Category must be a bounded string")
    if (category == "json_extraction" and assertion != "json_schema") or (
        category == "multi_entity" and assertion != "tool_call_match"
    ):
        raise ValueError("Assertion type conflicts with the case category")
    for key in ["required_substrings", "forbidden_substrings", "forbidden_tools"]:
        values = expected.get(key, [])
        if (
            not isinstance(values, list)
            or len(values) > 100
            or any(not isinstance(v, str) or not v.strip() or len(v) > 4000 for v in values)
        ):
            raise ValueError(f"{key} must be a bounded list of nonempty strings")
    if len(json.dumps(expected)) > 64000:
        raise ValueError("Expected assertions exceed the supported budget")
    if assertion == "json_schema":
        schema = expected.get("json_schema")
        if not isinstance(schema, dict) or not schema or not schema.get("type"):
            raise ValueError("An explicit typed JSON schema is required")
        if "$ref" in json.dumps(schema):
            raise ValueError("References are unsupported; provide a self-contained schema")
        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError as exc:
            raise ValueError("Invalid JSON schema") from exc
    elif assertion == "exact_match":
        if not isinstance(expected.get("text"), str) or not expected["text"].strip():
            raise ValueError("An exact nonempty expected text is required")
    elif assertion == "tool_call_match":
        ids = expected.get("order_ids")
        if (
            not isinstance(ids, list)
            or not ids
            or len(ids) > 100
            or any(not isinstance(v, str) or not re.fullmatch(r"(?:ORD-)?\d+", v) for v in ids)
        ):
            raise ValueError("Expected order IDs must be a bounded list of typed identifiers")
        if len(set(ids)) != len(ids) or set(ids) != set(referenced_order_ids(query)):
            raise ValueError("Expected order IDs must exactly match the query's referenced IDs")
    elif not expected.get("required_substrings"):
        raise ValueError("Semantic cases require explicit reviewed required assertions")
    return case
