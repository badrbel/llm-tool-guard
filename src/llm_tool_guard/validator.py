"""Lightweight JSON Schema validator, safe type coercer, and LLM repair-prompt builder."""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ValidationIssue:
    """A single schema violation at a JSONPath-like location."""

    path: str
    message: str
    expected: str | None = None
    received: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "message": self.message,
            "expected": self.expected,
            "received": self.received,
        }


@dataclass
class ValidationResult:
    """Structured outcome of validating (and optionally coercing) tool arguments."""

    valid: bool
    data: Any
    issues: list[ValidationIssue] = field(default_factory=list)
    coercions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "data": self.data,
            "issues": [issue.to_dict() for issue in self.issues],
            "coercions": list(self.coercions),
        }


def _json_type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "null":
        return value is None
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "string":
        return isinstance(value, str)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def _try_coerce(value: Any, expected_types: list[str]) -> tuple[bool, Any, str | None]:
    """Safely coerce common LLM stringified primitives (e.g. '42' -> 42, 'true' -> True)."""
    if not isinstance(value, str):
        return False, value, None

    raw = value.strip()
    if "boolean" in expected_types:
        lower = raw.lower()
        if lower == "true":
            return True, True, "string->boolean"
        if lower == "false":
            return True, False, "string->boolean"

    if "integer" in expected_types:
        if raw and (raw.isdigit() or (raw[0] in "+-" and raw[1:].isdigit())):
            return True, int(raw), "string->integer"

    if "number" in expected_types:
        try:
            num = float(raw)
            if num == num and num not in (float("inf"), float("-inf")):
                return True, num, "string->number"
        except ValueError:
            pass

    if "null" in expected_types and raw.lower() in ("null", "none"):
        return True, None, "string->null"

    return False, value, None


def _strict_json_equal(a: Any, b: Any) -> bool:
    """JSON-aware equality where bool != int (e.g. True != 1) and int == float."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(_strict_json_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_strict_json_equal(a[k], b[k]) for k in a)
    return a == b


def _validate_node(
    value: Any,
    schema: dict[str, Any],
    path: str,
    issues: list[ValidationIssue],
    coercions: list[str],
    *,
    coerce: bool,
    apply_defaults: bool = False,
) -> Any:
    if not isinstance(schema, dict):
        return value

    # Combinators: anyOf / oneOf (common in Pydantic v2 & MCP schemas for nullable/union types)
    any_of = schema.get("anyOf")
    if isinstance(any_of, list) and any_of:
        matched_val = None
        matched_coercions: list[str] = []
        found = False
        passes = (False, True) if coerce else (False,)
        for use_coerce in passes:
            for sub in any_of:
                sub_issues: list[ValidationIssue] = []
                sub_coercions: list[str] = []
                candidate = _validate_node(
                    copy.deepcopy(value),
                    sub,
                    path,
                    sub_issues,
                    sub_coercions,
                    coerce=use_coerce,
                    apply_defaults=apply_defaults,
                )
                if not sub_issues:
                    matched_val = candidate
                    matched_coercions = sub_coercions
                    found = True
                    break
            if found:
                break
        if found:
            value = matched_val
            coercions.extend(matched_coercions)
        else:
            issues.append(
                ValidationIssue(
                    path=path,
                    message="Value did not match any schema in anyOf",
                    expected="anyOf match",
                    received=_json_type_name(value),
                )
            )
            return value

    one_of = schema.get("oneOf")
    if isinstance(one_of, list) and one_of:
        matches: list[tuple[Any, list[str]]] = []
        passes = (False, True) if coerce else (False,)
        for use_coerce in passes:
            matches = []
            for sub in one_of:
                sub_issues = []
                sub_coercions = []
                candidate = _validate_node(
                    copy.deepcopy(value),
                    sub,
                    path,
                    sub_issues,
                    sub_coercions,
                    coerce=use_coerce,
                    apply_defaults=apply_defaults,
                )
                if not sub_issues:
                    matches.append((candidate, sub_coercions))
            if matches:
                break
        if len(matches) == 1:
            value, matched_coercions = matches[0]
            coercions.extend(matched_coercions)
        else:
            issues.append(
                ValidationIssue(
                    path=path,
                    message=f"Value matched {len(matches)} schemas in oneOf (expected exactly 1)",
                    expected="exactly 1 oneOf match",
                    received=str(len(matches)),
                )
            )
            return value

    # Type check (+ optional safe coercion)
    if "type" in schema:
        raw_type = schema["type"]
        expected_types = [raw_type] if isinstance(raw_type, str) else list(raw_type)
        if not any(_matches_type(value, t) for t in expected_types):
            coerced = False
            if coerce:
                ok, new_val, note = _try_coerce(value, expected_types)
                if ok:
                    value = new_val
                    coerced = True
                    coercions.append(f"{path}: {note}")
            if not coerced:
                issues.append(
                    ValidationIssue(
                        path=path,
                        message=f"Expected type {' | '.join(expected_types)}, got {_json_type_name(value)}",
                        expected=" | ".join(expected_types),
                        received=_json_type_name(value),
                    )
                )
                return value

    # Const check
    if "const" in schema:
        expected_const = schema["const"]
        if not _strict_json_equal(value, expected_const):
            issues.append(
                ValidationIssue(
                    path=path,
                    message=f"Value {value!r} does not equal required const {expected_const!r}",
                    expected=repr(expected_const),
                    received=repr(value),
                )
            )

    # Enum check
    if "enum" in schema:
        allowed = schema["enum"]
        matched = any(_strict_json_equal(value, opt) for opt in allowed)
        if not matched:
            issues.append(
                ValidationIssue(
                    path=path,
                    message=f"Value {value!r} is not in allowed enum {allowed!r}",
                    expected=repr(allowed),
                    received=repr(value),
                )
            )

    # String constraints
    if isinstance(value, str):
        min_len = schema.get("minLength")
        max_len = schema.get("maxLength")
        if isinstance(min_len, int) and len(value) < min_len:
            issues.append(
                ValidationIssue(
                    path=path,
                    message=f"String length {len(value)} is shorter than minLength {min_len}",
                    expected=f"len >= {min_len}",
                    received=str(len(value)),
                )
            )
        if isinstance(max_len, int) and len(value) > max_len:
            issues.append(
                ValidationIssue(
                    path=path,
                    message=f"String length {len(value)} exceeds maxLength {max_len}",
                    expected=f"len <= {max_len}",
                    received=str(len(value)),
                )
            )
        pattern = schema.get("pattern")
        if isinstance(pattern, str):
            try:
                if re.search(pattern, value) is None:
                    issues.append(
                        ValidationIssue(
                            path=path,
                            message=f"String {value!r} does not match pattern {pattern!r}",
                            expected=f"pattern {pattern!r}",
                            received=repr(value),
                        )
                    )
            except re.error as exc:
                issues.append(
                    ValidationIssue(
                        path=path,
                        message=f"Invalid schema regex pattern {pattern!r}: {exc}",
                        expected="valid regex",
                        received=repr(pattern),
                    )
                )

    # Numeric constraints
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        exc_min = schema.get("exclusiveMinimum")
        exc_max = schema.get("exclusiveMaximum")
        if isinstance(minimum, (int, float)) and not isinstance(minimum, bool) and value < minimum:
            issues.append(
                ValidationIssue(
                    path=path,
                    message=f"Value {value} is less than minimum {minimum}",
                    expected=f">= {minimum}",
                    received=str(value),
                )
            )
        if isinstance(maximum, (int, float)) and not isinstance(maximum, bool) and value > maximum:
            issues.append(
                ValidationIssue(
                    path=path,
                    message=f"Value {value} exceeds maximum {maximum}",
                    expected=f"<= {maximum}",
                    received=str(value),
                )
            )
        if isinstance(exc_min, (int, float)) and not isinstance(exc_min, bool) and value <= exc_min:
            issues.append(
                ValidationIssue(
                    path=path,
                    message=f"Value {value} must be strictly greater than exclusiveMinimum {exc_min}",
                    expected=f"> {exc_min}",
                    received=str(value),
                )
            )
        if isinstance(exc_max, (int, float)) and not isinstance(exc_max, bool) and value >= exc_max:
            issues.append(
                ValidationIssue(
                    path=path,
                    message=f"Value {value} must be strictly less than exclusiveMaximum {exc_max}",
                    expected=f"< {exc_max}",
                    received=str(value),
                )
            )

    # Object constraints
    if isinstance(value, dict):
        properties = schema.get("properties") or {}
        if apply_defaults:
            for prop_key, prop_schema in properties.items():
                if prop_key not in value and isinstance(prop_schema, dict) and "default" in prop_schema:
                    value[prop_key] = copy.deepcopy(prop_schema["default"])

        required = schema.get("required") or []
        for req_key in required:
            if req_key not in value:
                issues.append(
                    ValidationIssue(
                        path=f"{path}.{req_key}",
                        message=f"Missing required property '{req_key}'",
                        expected="present",
                        received="missing",
                    )
                )

        additional = schema.get("additionalProperties", True)

        for key in list(value.keys()):
            child_path = f"{path}.{key}"
            if key in properties:
                value[key] = _validate_node(
                    value[key],
                    properties[key],
                    child_path,
                    issues,
                    coercions,
                    coerce=coerce,
                    apply_defaults=apply_defaults,
                )
            elif additional is False:
                issues.append(
                    ValidationIssue(
                        path=child_path,
                        message=f"Unexpected property '{key}' is not allowed",
                        expected="declared property",
                        received=key,
                    )
                )
            elif isinstance(additional, dict):
                value[key] = _validate_node(
                    value[key],
                    additional,
                    child_path,
                    issues,
                    coercions,
                    coerce=coerce,
                    apply_defaults=apply_defaults,
                )

    # Array constraints
    if isinstance(value, list):
        min_items = schema.get("minItems")
        max_items = schema.get("maxItems")
        if isinstance(min_items, int) and len(value) < min_items:
            issues.append(
                ValidationIssue(
                    path=path,
                    message=f"Array length {len(value)} is less than minItems {min_items}",
                    expected=f"len >= {min_items}",
                    received=str(len(value)),
                )
            )
        if isinstance(max_items, int) and len(value) > max_items:
            issues.append(
                ValidationIssue(
                    path=path,
                    message=f"Array length {len(value)} exceeds maxItems {max_items}",
                    expected=f"len <= {max_items}",
                    received=str(len(value)),
                )
            )

        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(value):
                value[idx] = _validate_node(
                    item,
                    item_schema,
                    f"{path}[{idx}]",
                    issues,
                    coercions,
                    coerce=coerce,
                    apply_defaults=apply_defaults,
                )

        if schema.get("uniqueItems") is True:
            seen: list[Any] = []
            for idx, item in enumerate(value):
                if any(_strict_json_equal(item, prev) for prev in seen):
                    issues.append(
                        ValidationIssue(
                            path=f"{path}[{idx}]",
                            message=f"Duplicate array item {item!r} violates uniqueItems",
                            expected="unique items",
                            received=repr(item),
                        )
                    )
                else:
                    seen.append(item)

    return value


def validate_tool_args(
    args: Any,
    schema: dict[str, Any],
    *,
    coerce: bool = False,
    apply_defaults: bool = False,
) -> ValidationResult:
    """Validate LLM tool arguments against a JSON Schema subset without mutating input."""
    cloned = copy.deepcopy(args)
    issues: list[ValidationIssue] = []
    coercions: list[str] = []
    validated = _validate_node(
        cloned,
        schema,
        "$",
        issues,
        coercions,
        coerce=coerce,
        apply_defaults=apply_defaults,
    )
    return ValidationResult(
        valid=len(issues) == 0,
        data=validated,
        issues=issues,
        coercions=coercions,
    )


def format_repair_prompt(
    tool_name: str,
    result: ValidationResult,
    schema: dict[str, Any] | None = None,
) -> str:
    """Build a concise, deterministic retry instruction for an LLM when tool args fail validation."""
    if result.valid:
        return ""

    lines = [
        f"Your previous arguments for tool '{tool_name}' failed schema validation:",
    ]
    for issue in result.issues:
        lines.append(f"- {issue.path}: {issue.message}")

    if schema is not None:
        lines.append("Required JSON Schema:")
        lines.append(json.dumps(schema, ensure_ascii=False, sort_keys=True))

    lines.append(
        "Return ONLY a valid JSON object matching the schema above without extra commentary."
    )
    return "\n".join(lines)
