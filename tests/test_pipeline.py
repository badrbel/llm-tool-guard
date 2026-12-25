"""Unit tests for the unified llm_tool_guard.pipeline module."""

import tempfile
import unittest
from pathlib import Path

from llm_tool_guard import ToolPolicy, guard_tool_call


class TestPipeline(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = {
            "type": "object",
            "required": ["path"],
            "additionalProperties": False,
            "properties": {
                "path": {"type": "string", "minLength": 1},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25},
            },
        }

    def test_end_to_end_extract_coerce_defaults_and_policy_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            policy = ToolPolicy(allowlist=["read_file"], allowed_roots=[root], max_calls=3)
            raw = 'Calling tool:\n```json\n{"path": "docs/guide.md", "limit": "40",}\n```'

            res = guard_tool_call("read_file", raw, self.schema, policy=policy)
            self.assertTrue(res.ok)
            self.assertEqual(res.stage, "ok")
            self.assertEqual(res.data, {"path": "docs/guide.md", "limit": 40})
            self.assertEqual(policy.call_count, 1)
            self.assertTrue(res.to_dict()["ok"])

    def test_applies_default_when_optional_field_omitted(self) -> None:
        res = guard_tool_call("read_file", '{"path": "a.txt"}', self.schema)
        self.assertTrue(res.ok)
        self.assertEqual(res.data["limit"], 25)

    def test_extract_stage_failure_returns_repair_prompt_without_consuming_budget(self) -> None:
        policy = ToolPolicy(allowlist=["read_file"], max_calls=1)
        res = guard_tool_call("read_file", "Sorry, I cannot produce JSON.", self.schema, policy=policy)
        self.assertFalse(res.ok)
        self.assertEqual(res.stage, "extract")
        self.assertIn("No valid JSON payload", res.repair_prompt)
        self.assertEqual(policy.call_count, 0)

    def test_validate_stage_failure_preserves_policy_budget(self) -> None:
        policy = ToolPolicy(allowlist=["read_file"], max_calls=1)
        res = guard_tool_call("read_file", '{"path": "a.txt", "limit": 999}', self.schema, policy=policy)
        self.assertFalse(res.ok)
        self.assertEqual(res.stage, "validate")
        self.assertIn("$.limit", res.repair_prompt)
        self.assertEqual(policy.call_count, 0)

    def test_policy_stage_blocks_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            policy = ToolPolicy(allowlist=["read_file"], allowed_roots=[tmp], max_calls=5)
            res = guard_tool_call("read_file", {"path": "../../etc/passwd"}, self.schema, policy=policy)
            self.assertFalse(res.ok)
            self.assertEqual(res.stage, "policy")
            self.assertIsNotNone(res.decision)
            self.assertFalse(res.decision.allowed)
            self.assertEqual(policy.call_count, 0)

    def test_dict_input_works_directly(self) -> None:
        res = guard_tool_call("read_file", {"path": "src/app.py", "limit": "10"}, self.schema)
        self.assertTrue(res.ok)
        self.assertEqual(res.data["limit"], 10)


if __name__ == "__main__":
    unittest.main()
