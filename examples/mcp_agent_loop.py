"""Runnable example: guarding an LLM/MCP tool-call retry loop with llm-tool-guard."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from llm_tool_guard import ToolPolicy, guard_tool_call, redact_secrets

READ_SCHEMA = {
    "type": "object",
    "required": ["path"],
    "additionalProperties": False,
    "properties": {
        "path": {"type": "string", "minLength": 1, "pattern": r"^[A-Za-z0-9_./-]+$"},
        "max_lines": {"type": "integer", "minimum": 1, "maximum": 500, "default": 50},
    },
}


def main() -> None:
    with tempfile.TemporaryDirectory() as workspace:
        root = Path(workspace)
        (root / "notes.md").write_text("# Demo\nSafe workspace file.\n", encoding="utf-8")

        policy = ToolPolicy(
            allowlist=["read_file"],
            allowed_roots=[root],
            max_calls=5,
        )

        # Simulated LLM outputs: 1) invalid schema, 2) path traversal, 3) valid fenced JSON
        attempts = [
            'Sure! ```json\n{"path": "notes.md", "max_lines": "999"}\n```',
            '```json\n{"path": "../../etc/passwd"}\n```',
            'Reading file:\n```json\n{"path": "notes.md",}\n```',
        ]

        for idx, raw in enumerate(attempts, start=1):
            res = guard_tool_call("read_file", raw, READ_SCHEMA, policy=policy)
            print(f"Attempt {idx} -> ok={res.ok} stage={res.stage} data={json.dumps(res.data)}")
            if not res.ok and res.repair_prompt:
                print("  Repair prompt ready for retry.")
            if not res.ok and res.decision and not res.decision.allowed:
                print(f"  Policy blocked: {res.decision.reason}")

        # Redact credentials before emitting trace logs
        sample_trace = "Authorization: Bearer example_secret_token_9876543210"
        print("Sanitized trace:", redact_secrets(sample_trace))


if __name__ == "__main__":
    main()
