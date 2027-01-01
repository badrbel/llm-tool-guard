"""Unit tests for llm_tool_guard.mcp adapters and @guarded_tool decorator."""

import asyncio
import tempfile
import unittest

from llm_tool_guard import (
    ToolGuardError,
    ToolPolicy,
    guard_mcp_call,
    guard_openai_tool_call,
    guard_tool_calls,
    guarded_tool,
    to_mcp_error_result,
)


class TestMCPAndAdapters(unittest.TestCase):
    def setUp(self) -> None:
        self.read_schema = {
            "type": "object",
            "required": ["path"],
            "additionalProperties": False,
            "properties": {
                "path": {"type": "string", "minLength": 1},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
        }
        self.schemas = {"read_file": self.read_schema}

    def test_sync_guarded_tool_coerces_and_applies_defaults(self) -> None:
        @guarded_tool(self.read_schema)
        def read_file(path: str, limit: int = 20) -> dict:
            return {"path": path, "limit": limit}

        self.assertEqual(read_file(path="notes.md"), {"path": "notes.md", "limit": 20})
        self.assertEqual(read_file("notes.md", "45"), {"path": "notes.md", "limit": 45})

    def test_sync_guarded_tool_raises_tool_guard_error(self) -> None:
        @guarded_tool(self.read_schema)
        def read_file(path: str, limit: int = 20) -> dict:
            return {"path": path, "limit": limit}

        with self.assertRaises(ToolGuardError) as ctx:
            read_file(path="notes.md", limit=500)
        self.assertEqual(ctx.exception.result.stage, "validate")
        self.assertIn("$.limit", str(ctx.exception))

    def test_sync_guarded_tool_return_dict_mode(self) -> None:
        @guarded_tool(self.read_schema, on_error="return_dict")
        def read_file(path: str, limit: int = 20) -> dict:
            return {"path": path, "limit": limit}

        err = read_file(path="", limit=10)
        self.assertTrue(err["error"])
        self.assertEqual(err["stage"], "validate")
        self.assertIn("$.path", err["repair_prompt"])

    def test_async_guarded_tool_pass_and_policy_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            policy = ToolPolicy(allowlist=["read_file"], allowed_roots=[tmp], max_calls=3)

            @guarded_tool(self.read_schema, policy=policy, on_error="return_dict")
            async def read_file(path: str, limit: int = 20) -> dict:
                return {"path": path, "limit": limit}

            ok = asyncio.run(read_file(path="doc.txt", limit="15"))
            self.assertEqual(ok, {"path": "doc.txt", "limit": 15})
            self.assertEqual(policy.call_count, 1)

            blocked = asyncio.run(read_file(path="../../etc/passwd"))
            self.assertTrue(blocked["error"])
            self.assertEqual(blocked["stage"], "policy")
            self.assertIn("escapes allowed roots", blocked["reason"])
            self.assertEqual(policy.call_count, 1)

    def test_guarded_tool_invalid_on_error_rejected(self) -> None:
        with self.assertRaises(ValueError):
            guarded_tool(self.read_schema, on_error="ignore")

    def test_guard_mcp_call_valid_and_stringified_args(self) -> None:
        req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "read_file", "arguments": {"path": "a.py", "limit": "30"}},
        }
        res = guard_mcp_call(req, self.schemas)
        self.assertTrue(res.ok)
        self.assertEqual(res.data, {"path": "a.py", "limit": 30})

    def test_guard_mcp_call_unknown_tool_and_malformed_request(self) -> None:
        unknown = guard_mcp_call({"params": {"name": "drop_db", "arguments": {}}}, self.schemas)
        self.assertFalse(unknown.ok)
        self.assertEqual(unknown.stage, "schema")
        self.assertIn("Unknown tool", unknown.repair_prompt)

        bad = guard_mcp_call({"method": "tools/call"}, self.schemas)
        self.assertFalse(bad.ok)
        self.assertEqual(bad.stage, "extract")

    def test_guard_mcp_call_enforces_policy(self) -> None:
        policy = ToolPolicy(denylist=["read_file"])
        res = guard_mcp_call(
            {"params": {"name": "read_file", "arguments": {"path": "a.py"}}},
            self.schemas,
            policy=policy,
        )
        self.assertFalse(res.ok)
        self.assertEqual(res.stage, "policy")

    def test_guard_openai_tool_call_nested_fenced_arguments(self) -> None:
        call = {
            "id": "call_123",
            "type": "function",
            "function": {
                "name": "read_file",
                "arguments": '```json\n{"path": "README.md", "limit": "12",}\n```',
            },
        }
        res = guard_openai_tool_call(call, self.schemas)
        self.assertTrue(res.ok)
        self.assertEqual(res.data, {"path": "README.md", "limit": 12})

    def test_guard_openai_tool_call_anthropic_input_format(self) -> None:
        call = {"id": "toolu_1", "name": "read_file", "input": {"path": "main.py"}}
        res = guard_openai_tool_call(call, self.schemas)
        self.assertTrue(res.ok)
        self.assertEqual(res.data, {"path": "main.py", "limit": 20})

    def test_guard_openai_tool_call_unknown_and_missing_name(self) -> None:
        unk = guard_openai_tool_call({"function": {"name": "shell", "arguments": "{}"}}, self.schemas)
        self.assertFalse(unk.ok)
        self.assertEqual(unk.stage, "schema")

        missing = guard_openai_tool_call({"function": {"arguments": "{}"}}, self.schemas)
        self.assertFalse(missing.ok)
        self.assertEqual(missing.stage, "extract")

    def test_guard_tool_calls_mixed_batch_and_shared_budget(self) -> None:
        policy = ToolPolicy(max_calls=2)
        batch = [
            {"function": {"name": "read_file", "arguments": '{"path": "a.py", "limit": "5"}'}},
            {"id": "toolu_2", "name": "read_file", "input": {"path": "b.py"}},
            {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "read_file", "arguments": {"path": "c.py"}}},
        ]
        results = guard_tool_calls(batch, self.schemas, policy=policy)
        self.assertEqual(len(results), 3)
        self.assertTrue(results[0].ok)
        self.assertEqual(results[0].data, {"path": "a.py", "limit": 5})
        self.assertTrue(results[1].ok)
        self.assertEqual(results[1].data, {"path": "b.py", "limit": 20})
        # Third call exceeds shared per-tool budget of 2
        self.assertFalse(results[2].ok)
        self.assertEqual(results[2].stage, "policy")

    def test_guard_tool_calls_stop_on_error(self) -> None:
        batch = [
            {"function": {"name": "read_file", "arguments": '{"path": ""}'}},
            {"function": {"name": "read_file", "arguments": '{"path": "ok.py"}'}},
        ]
        results = guard_tool_calls(batch, self.schemas, stop_on_error=True)
        self.assertEqual(len(results), 1)
        self.assertFalse(results[0].ok)
        self.assertEqual(results[0].stage, "validate")

    def test_to_mcp_error_result_and_ok_rejected(self) -> None:
        bad = guard_mcp_call(
            {"params": {"name": "read_file", "arguments": {"path": ""}}},
            self.schemas,
        )
        payload = to_mcp_error_result(bad)
        self.assertTrue(payload["isError"])
        self.assertEqual(payload["content"][0]["type"], "text")
        self.assertIn("read_file", payload["content"][0]["text"])

        good = guard_mcp_call(
            {"params": {"name": "read_file", "arguments": {"path": "ok.py"}}},
            self.schemas,
        )
        with self.assertRaises(ValueError):
            to_mcp_error_result(good)


if __name__ == "__main__":
    unittest.main()
