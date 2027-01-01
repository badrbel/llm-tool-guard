"""Unit tests for llm_tool_guard.validator."""

import unittest

from llm_tool_guard import format_repair_prompt, validate_tool_args


class TestValidator(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = {
            "type": "object",
            "required": ["city", "days"],
            "additionalProperties": False,
            "properties": {
                "city": {"type": "string", "minLength": 2, "maxLength": 30},
                "days": {"type": "integer", "minimum": 1, "maximum": 14},
                "units": {"type": "string", "enum": ["metric", "imperial"]},
                "include_hourly": {"type": "boolean"},
                "tags": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 3,
                    "items": {"type": "string", "minLength": 1},
                },
            },
        }

    def test_valid_payload_passes(self) -> None:
        args = {"city": "Tlemcen", "days": 3, "units": "metric", "include_hourly": True}
        res = validate_tool_args(args, self.schema)
        self.assertTrue(res.valid)
        self.assertEqual(res.issues, [])
        self.assertEqual(format_repair_prompt("weather", res), "")

    def test_bool_rejected_for_integer(self) -> None:
        res = validate_tool_args({"city": "Algiers", "days": True}, self.schema)
        self.assertFalse(res.valid)
        self.assertEqual(res.issues[0].path, "$.days")
        self.assertEqual(res.issues[0].received, "boolean")

    def test_bool_rejected_in_numeric_enum(self) -> None:
        enum_schema = {"type": "object", "properties": {"flag": {"enum": [0, 1]}}}
        res = validate_tool_args({"flag": True}, enum_schema)
        self.assertFalse(res.valid)

    def test_missing_required_and_unexpected_property(self) -> None:
        res = validate_tool_args({"city": "Oran", "extra": 123}, self.schema)
        self.assertFalse(res.valid)
        paths = {issue.path for issue in res.issues}
        self.assertIn("$.days", paths)
        self.assertIn("$.extra", paths)

    def test_safe_coercion_does_not_mutate_input(self) -> None:
        original = {"city": "Tlemcen", "days": "5", "include_hourly": "false"}
        res = validate_tool_args(original, self.schema, coerce=True)
        self.assertTrue(res.valid)
        self.assertEqual(res.data["days"], 5)
        self.assertIs(res.data["include_hourly"], False)
        self.assertEqual(original["days"], "5")
        self.assertEqual(len(res.coercions), 2)

    def test_numeric_and_string_bounds(self) -> None:
        res = validate_tool_args({"city": "A", "days": 99}, self.schema)
        self.assertFalse(res.valid)
        paths = [i.path for i in res.issues]
        self.assertIn("$.city", paths)
        self.assertIn("$.days", paths)

    def test_array_bounds_and_nested_item_validation(self) -> None:
        res = validate_tool_args(
            {"city": "Tlemcen", "days": 2, "tags": ["ok", ""]},
            self.schema,
        )
        self.assertFalse(res.valid)
        self.assertEqual(res.issues[0].path, "$.tags[1]")

    def test_number_coercion_rejects_nan_and_inf(self) -> None:
        num_schema = {"type": "object", "properties": {"score": {"type": "number"}}}
        self.assertFalse(validate_tool_args({"score": "NaN"}, num_schema, coerce=True).valid)
        self.assertFalse(validate_tool_args({"score": "inf"}, num_schema, coerce=True).valid)
        ok = validate_tool_args({"score": "3.14"}, num_schema, coerce=True)
        self.assertTrue(ok.valid)
        self.assertAlmostEqual(ok.data["score"], 3.14)

    def test_repair_prompt_lists_issues_and_schema(self) -> None:
        res = validate_tool_args({"city": "T"}, self.schema)
        prompt = format_repair_prompt("get_weather", res, self.schema)
        self.assertIn("get_weather", prompt)
        self.assertIn("$.days", prompt)
        self.assertIn("$.city", prompt)
        self.assertIn("Required JSON Schema:", prompt)

    def test_string_pattern_validation(self) -> None:
        pat_schema = {
            "type": "object",
            "required": ["date"],
            "properties": {"date": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}},
        }
        self.assertTrue(validate_tool_args({"date": "2026-12-25"}, pat_schema).valid)
        bad = validate_tool_args({"date": "25/12/2026"}, pat_schema)
        self.assertFalse(bad.valid)
        self.assertEqual(bad.issues[0].path, "$.date")
        self.assertIn("does not match pattern", bad.issues[0].message)

    def test_apply_defaults_deep_copies_mutable_defaults(self) -> None:
        def_schema = {
            "type": "object",
            "properties": {
                "units": {"type": "string", "default": "metric"},
                "tags": {"type": "array", "default": ["general"]},
            },
        }
        r1 = validate_tool_args({}, def_schema, apply_defaults=True)
        r2 = validate_tool_args({}, def_schema, apply_defaults=True)
        self.assertTrue(r1.valid)
        self.assertEqual(r1.data["units"], "metric")
        r1.data["tags"].append("mutated")
        self.assertEqual(r2.data["tags"], ["general"])

    def test_anyof_nullable_and_exact_match_preferred(self) -> None:
        schema = {
            "type": "object",
            "properties": {
                "cursor": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                "value": {"anyOf": [{"type": "integer"}, {"type": "string"}]},
            },
        }
        r_null = validate_tool_args({"cursor": None, "value": "42"}, schema, coerce=True)
        self.assertTrue(r_null.valid)
        self.assertIsNone(r_null.data["cursor"])
        # Exact string match must win over coercing "42" -> 42
        self.assertEqual(r_null.data["value"], "42")
        self.assertEqual(r_null.coercions, [])

        r_bad = validate_tool_args({"cursor": 123}, schema, coerce=False)
        self.assertFalse(r_bad.valid)
        self.assertIn("anyOf", r_bad.issues[0].message)

    def test_anyof_coercion_fallback(self) -> None:
        schema = {
            "type": "object",
            "properties": {
                "limit": {"anyOf": [{"type": "integer", "minimum": 1}, {"type": "null"}]},
            },
        }
        res = validate_tool_args({"limit": "15"}, schema, coerce=True)
        self.assertTrue(res.valid)
        self.assertEqual(res.data["limit"], 15)
        self.assertTrue(res.coercions)

    def test_oneof_single_zero_and_ambiguous_matches(self) -> None:
        schema = {
            "oneOf": [
                {"type": "integer", "minimum": 0, "maximum": 10},
                {"type": "integer", "minimum": 5, "maximum": 20},
            ]
        }
        ok = validate_tool_args(3, schema)
        self.assertTrue(ok.valid)

        ambiguous = validate_tool_args(7, schema)
        self.assertFalse(ambiguous.valid)
        self.assertIn("matched 2 schemas in oneOf", ambiguous.issues[0].message)

        none_match = validate_tool_args(99, schema)
        self.assertFalse(none_match.valid)
        self.assertIn("matched 0 schemas in oneOf", none_match.issues[0].message)

    def test_const_strict_bool_vs_int(self) -> None:
        schema = {"type": "object", "properties": {"version": {"const": 1}}}
        self.assertTrue(validate_tool_args({"version": 1}, schema).valid)
        self.assertFalse(validate_tool_args({"version": True}, schema).valid)
        self.assertFalse(validate_tool_args({"version": 2}, schema).valid)

    def test_exclusive_numeric_bounds(self) -> None:
        schema = {
            "type": "object",
            "properties": {
                "temp": {"type": "number", "exclusiveMinimum": 0, "exclusiveMaximum": 2},
            },
        }
        self.assertTrue(validate_tool_args({"temp": 0.5}, schema).valid)
        self.assertFalse(validate_tool_args({"temp": 0}, schema).valid)
        self.assertFalse(validate_tool_args({"temp": 2}, schema).valid)

    def test_unique_items_rejects_duplicates_and_distinguishes_bool_int(self) -> None:
        schema = {
            "type": "object",
            "properties": {
                "ids": {"type": "array", "uniqueItems": True},
            },
        }
        self.assertTrue(validate_tool_args({"ids": [1, True, "1"]}, schema).valid)
        dup = validate_tool_args({"ids": ["a", "b", "a"]}, schema)
        self.assertFalse(dup.valid)
        self.assertEqual(dup.issues[0].path, "$.ids[2]")
        self.assertIn("uniqueItems", dup.issues[0].message)


if __name__ == "__main__":
    unittest.main()
