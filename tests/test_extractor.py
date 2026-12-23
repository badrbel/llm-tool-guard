"""Unit tests for llm_tool_guard.extractor."""

import unittest

from llm_tool_guard import extract_first_json, extract_json_objects


class TestExtractor(unittest.TestCase):
    def test_direct_json_object(self) -> None:
        raw = '{"tool": "search", "limit": 5}'
        self.assertEqual(extract_first_json(raw), {"tool": "search", "limit": 5})

    def test_fenced_json_with_prose(self) -> None:
        raw = 'Here is the tool call:\n```json\n{"name": "read_file", "path": "README.md"}\n```\nDone.'
        self.assertEqual(
            extract_first_json(raw),
            {"name": "read_file", "path": "README.md"},
        )

    def test_prose_wrapped_nested_braces_in_strings(self) -> None:
        raw = 'Call: {"query": "use {braces} and \\"quotes\\" safely", "meta": {"depth": [1, 2]}} end.'
        parsed = extract_first_json(raw)
        self.assertEqual(
            parsed,
            {"query": 'use {braces} and "quotes" safely', "meta": {"depth": [1, 2]}},
        )

    def test_trailing_comma_repair(self) -> None:
        raw = '{"a": 1, "b": [10, 20,],}'
        self.assertEqual(extract_first_json(raw), {"a": 1, "b": [10, 20]})
        self.assertIsNone(extract_first_json(raw, repair_trailing_commas=False))

    def test_trailing_comma_inside_string_preserved(self) -> None:
        raw = '{"note": "keep ,] and ,} inside strings", "ok": true,}'
        self.assertEqual(
            extract_first_json(raw),
            {"note": "keep ,] and ,} inside strings", "ok": True},
        )

    def test_multiple_objects_extracted_in_order(self) -> None:
        raw = 'First {"step": 1} then {"step": 2} and duplicate {"step": 1}'
        self.assertEqual(extract_json_objects(raw), [{"step": 1}, {"step": 2}])

    def test_arrays_toggle(self) -> None:
        raw = 'Items: [1, 2, 3] and {"id": 9}'
        self.assertEqual(extract_first_json(raw, allow_arrays=True), [1, 2, 3])
        self.assertEqual(extract_first_json(raw, allow_arrays=False), {"id": 9})

    def test_malformed_opening_brace_followed_by_valid_json(self) -> None:
        raw = 'Note {broken here then valid {"ok": true}'
        self.assertEqual(extract_first_json(raw), {"ok": True})

    def test_empty_and_non_json_inputs(self) -> None:
        self.assertEqual(extract_json_objects(""), [])
        self.assertEqual(extract_json_objects("   "), [])
        self.assertIsNone(extract_first_json("plain text with no json"))


if __name__ == "__main__":
    unittest.main()
