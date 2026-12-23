"""Unit tests for llm_tool_guard.cli."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from llm_tool_guard.cli import main


class TestCLI(unittest.TestCase):
    def test_extract_command_from_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "out.txt"
            fp.write_text('Model said: {"tool": "sum", "a": 2, "b": 3}', encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["extract", str(fp)])
            self.assertEqual(rc, 0)
            parsed = json.loads(buf.getvalue())
            self.assertEqual(parsed, [{"tool": "sum", "a": 2, "b": 3}])

    def test_validate_command_pass_and_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            schema_p = Path(tmp) / "schema.json"
            good_p = Path(tmp) / "good.json"
            bad_p = Path(tmp) / "bad.json"
            schema_p.write_text(
                json.dumps({"type": "object", "required": ["n"], "properties": {"n": {"type": "integer"}}}),
                encoding="utf-8",
            )
            good_p.write_text(json.dumps({"n": "7"}), encoding="utf-8")
            bad_p.write_text(json.dumps({"n": "oops"}), encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_ok = main(["validate", "--schema", str(schema_p), "--coerce", str(good_p)])
            self.assertEqual(rc_ok, 0)
            self.assertEqual(json.loads(buf.getvalue())["data"]["n"], 7)

            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc_bad = main(["validate", "--schema", str(schema_p), str(bad_p)])
            self.assertEqual(rc_bad, 2)
            self.assertFalse(json.loads(buf2.getvalue())["valid"])

    def test_redact_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_p = Path(tmp) / "agent.log"
            fake_tok = "ghp_" + "Z9y8X7w6V5" * 4
            log_p.write_text(f"token={fake_tok}\n", encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["redact", str(log_p)])
            self.assertEqual(rc, 0)
            self.assertEqual(buf.getvalue(), "token=[REDACTED]\n")


if __name__ == "__main__":
    unittest.main()
