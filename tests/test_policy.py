"""Unit tests for llm_tool_guard.policy."""

import tempfile
import unittest
from pathlib import Path

from llm_tool_guard import ToolPolicy, redact_secrets


class TestPolicy(unittest.TestCase):
    def test_allowlist_and_denylist(self) -> None:
        policy = ToolPolicy(allowlist=["read_file", "search"], denylist=["delete_file"])
        self.assertTrue(policy.evaluate("read_file", {"path": "a.txt"}).allowed)
        self.assertFalse(policy.evaluate("delete_file", {}).allowed)
        self.assertFalse(policy.evaluate("shell_exec", {}).allowed)

    def test_call_budget_enforcement_and_reset(self) -> None:
        policy = ToolPolicy(max_calls=2)
        self.assertTrue(policy.evaluate("ping", {}).allowed)
        self.assertTrue(policy.evaluate("ping", {}).allowed)
        denied = policy.evaluate("ping", {})
        self.assertFalse(denied.allowed)
        self.assertIn("budget exhausted", denied.reason)
        policy.reset_budget()
        self.assertEqual(policy.call_count, 0)
        self.assertTrue(policy.evaluate("ping", {}).allowed)

    def test_payload_size_limit(self) -> None:
        policy = ToolPolicy(max_payload_bytes=32)
        self.assertTrue(policy.evaluate("log", {"msg": "ok"}).allowed)
        denied = policy.evaluate("log", {"msg": "x" * 100})
        self.assertFalse(denied.allowed)
        self.assertIn("exceeds limit", denied.reason)

    def test_workspace_path_containment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "workspace"
            root.mkdir()
            policy = ToolPolicy(allowed_roots=[root])

            ok = policy.evaluate("read_file", {"path": "docs/readme.md"})
            self.assertTrue(ok.allowed)

            nested_ok = policy.evaluate("batch", {"files": [{"file_path": str(root / "a.py")}]})
            self.assertTrue(nested_ok.allowed)

            traversal = policy.evaluate("read_file", {"path": "../../etc/passwd"})
            self.assertFalse(traversal.allowed)
            self.assertIn("escapes allowed roots", traversal.reason)

            null_byte = policy.evaluate("read_file", {"path": "ok.txt\x00.png"})
            self.assertFalse(null_byte.allowed)

    def test_secret_redaction_patterns(self) -> None:
        fake_gh = "ghp_" + "A1b2C3d4E5" * 4
        fake_oai = "sk-" + "z9Y8x7W6" * 4
        fake_aws = "AKIA" + "1234567890ABCDEF"
        fake_jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTYifQ.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"

        sample = f"gh={fake_gh} oai={fake_oai} aws={fake_aws} auth=Bearer SuperSecretBearerToken12345 jwt={fake_jwt}"
        redacted = redact_secrets(sample)

        self.assertNotIn(fake_gh, redacted)
        self.assertNotIn(fake_oai, redacted)
        self.assertNotIn(fake_aws, redacted)
        self.assertNotIn(fake_jwt, redacted)
        self.assertNotIn("SuperSecretBearerToken12345", redacted)
        self.assertIn("Bearer [REDACTED]", redacted)
        self.assertGreaterEqual(redacted.count("[REDACTED]"), 5)

    def test_non_serializable_args_denied(self) -> None:
        policy = ToolPolicy()
        denied = policy.evaluate("bad", {"x": object()})
        self.assertFalse(denied.allowed)
        self.assertIn("JSON-serializable", denied.reason)


if __name__ == "__main__":
    unittest.main()
