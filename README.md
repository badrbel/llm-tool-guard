# llm-tool-guard

[![CI](https://github.com/badrbel/llm-tool-guard/actions/workflows/ci.yml/badge.svg)](https://github.com/badrbel/llm-tool-guard/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/llm-tool-guard?style=flat-square&color=026FC5)](https://pypi.org/project/llm-tool-guard/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-03589F?style=flat-square)](pyproject.toml)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-zero_(stdlib_only)-0F766E?style=flat-square)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-026FC5?style=flat-square)](LICENSE)

**Zero-dependency structured output extraction, JSON Schema validation/coercion, LLM retry-prompt generation, and runtime safety guardrails for LLM and MCP tool calls.**

Built with pure Python 3.10+ standard library modules so it drops cleanly into any agent framework (`crewAI`, `Pydantic AI`, `FastMCP`, `LangGraph`, custom MCP servers, or lightweight workers) without bloating dependencies.

---

## Why `llm-tool-guard`?

Production AI agents and Model Context Protocol (MCP) tool pipelines routinely hit four predictable failure modes:

1. **Prose-wrapped & malformed tool JSON:** Models wrap payloads in Markdown fences, surrounding commentary, escaped nested braces, or trailing commas.
2. **Schema drift & stringified primitives:** Models emit `"42"` instead of `42`, `"true"` instead of `true`, pass booleans where integers are required, or omit required keys.
3. **Unsafe tool execution at runtime:** Agents attempt path traversal (`../../etc/passwd`), exceed payload size limits, call unapproved tools, or loop past call budgets.
4. **Credential leakage in logs & telemetry:** API keys, GitHub PATs, Bearer headers, and JWTs leak into trace logs unless redacted systematically.

`llm-tool-guard` solves all four in a single, auditable, stdlib-only package.

---

## Installation

```bash
pip install llm-tool-guard
```

---

## Quickstart

```python
from llm_tool_guard import (
    ToolPolicy,
    guard_tool_call,
    redact_secrets,
)

raw_llm_output = '''
Sure, I will fetch the weather report:
```json
{
  "city": "Tlemcen",
  "days": "3",
  "include_hourly": "true",
}
```
'''

schema = {
    "type": "object",
    "required": ["city", "days"],
    "additionalProperties": False,
    "properties": {
        "city": {"type": "string", "minLength": 2, "pattern": r"^[A-Za-z\s-]+$"},
        "days": {"type": "integer", "minimum": 1, "maximum": 7},
        "include_hourly": {"type": "boolean"},
        "units": {"type": "string", "enum": ["metric", "imperial"], "default": "metric"},
    },
}

policy = ToolPolicy(
    allowlist=["get_weather", "read_file"],
    allowed_roots=["/workspace/project"],
    max_calls=20,
)

# Unified pipeline: extract -> apply defaults & coerce -> validate -> policy gate
result = guard_tool_call("get_weather", raw_llm_output, schema, policy=policy)
if not result.ok:
    print(f"Blocked at stage={result.stage}")
    if result.repair_prompt:
        print(result.repair_prompt)  # feed directly back into LLM retry loop
else:
    print("Safe tool args:", result.data)  # {'city': 'Tlemcen', 'days': 3, 'include_hourly': True, 'units': 'metric'}

# Redact secrets before logging
safe_log = redact_secrets("Authorization: Bearer super_secret_token_value_123456")
```

See [examples/mcp_agent_loop.py](examples/mcp_agent_loop.py) for a complete runnable retry loop.

---

## Decorator & MCP / OpenAI Adapters (`v0.3.0`)

Wrap any sync or `async def` tool handler (including FastMCP tools) with `@guarded_tool`, or validate raw MCP JSON-RPC `tools/call` and OpenAI/Anthropic tool-call objects directly:

```python
from llm_tool_guard import ToolPolicy, guard_mcp_call, guard_openai_tool_call, guarded_tool

READ_SCHEMA = {
    "type": "object",
    "required": ["path"],
    "additionalProperties": False,
    "properties": {
        "path": {"type": "string", "minLength": 1},
        "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
    },
}

policy = ToolPolicy(allowlist=["read_file"], allowed_roots=["/workspace/project"])

@guarded_tool(READ_SCHEMA, policy=policy, on_error="return_dict")
async def read_file(path: str, limit: int = 50) -> dict:
    return {"path": path, "limit": limit}

# Direct MCP JSON-RPC tools/call guarding
mcp_res = guard_mcp_call(
    {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "read_file", "arguments": {"path": "README.md", "limit": "20"}}},
    {"read_file": READ_SCHEMA},
    policy=policy,
)

# Direct OpenAI / Anthropic tool-call guarding
oai_res = guard_openai_tool_call(
    {"function": {"name": "read_file", "arguments": '{"path": "README.md"}'}},
    {"read_file": READ_SCHEMA},
    policy=policy,
)

# Parallel multi-tool batch guarding + MCP error response helper
from llm_tool_guard import guard_tool_calls, to_mcp_error_result

batch_results = guard_tool_calls(
    [
        {"function": {"name": "read_file", "arguments": '{"path": "README.md"}'}},
        {"name": "read_file", "input": {"path": "../etc/passwd"}},
    ],
    {"read_file": READ_SCHEMA},
    policy=policy,
)
if not batch_results[1].ok:
    mcp_error = to_mcp_error_result(batch_results[1])
```

---

## CLI Usage

```bash
# Extract JSON payloads from raw LLM output
echo 'Result: {"tool": "search", "limit": 5}' | llm-tool-guard extract

# Validate arguments against a JSON Schema file
llm-tool-guard validate --schema tool_schema.json payload.json --coerce

# Redact tokens and API keys from logs
cat agent.log | llm-tool-guard redact
```

---

## Architecture

```text
src/llm_tool_guard/
├── extractor.py   # String-aware lexer for balanced JSON extraction & trailing-comma repair
├── validator.py   # JSON Schema validator (types, bounds, pattern, defaults), coercer & repair prompt
├── policy.py      # Runtime ToolPolicy gate (allow/deny, path containment, budgets) & secret redactor
├── pipeline.py    # Unified guard_tool_call() entrypoint (extract -> validate -> policy)
├── mcp.py         # Sync/async @guarded_tool decorator + MCP JSON-RPC & OpenAI/Anthropic adapters
└── cli.py         # Zero-dependency argparse CLI (extract, validate, redact)
```

---

## Running Tests

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

---

## Author

Created and maintained by **Belaidouni Badr Islam** (**بلعيدوني بدر إسلام** — [`@badrbel`](https://github.com/badrbel)), Software Developer & AI Systems Engineer, Tlemcen, Algeria.

Released under the [MIT License](LICENSE).
