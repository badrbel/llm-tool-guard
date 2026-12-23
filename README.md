# llm-tool-guard

[![CI](https://github.com/badrbel/llm-tool-guard/actions/workflows/ci.yml/badge.svg)](https://github.com/badrbel/llm-tool-guard/actions/workflows/ci.yml)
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

## Quickstart

```python
from llm_tool_guard import (
    ToolPolicy,
    extract_first_json,
    format_repair_prompt,
    redact_secrets,
    validate_tool_args,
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
        "city": {"type": "string", "minLength": 2},
        "days": {"type": "integer", "minimum": 1, "maximum": 7},
        "include_hourly": {"type": "boolean"},
    },
}

# 1. Extract balanced JSON (handles prose, markdown fences, and trailing commas)
args = extract_first_json(raw_llm_output)

# 2. Validate & optionally coerce stringified primitives ("3" -> 3, "true" -> True)
result = validate_tool_args(args, schema, coerce=True)
if not result.valid:
    retry_prompt = format_repair_prompt("get_weather", result, schema)
    print(retry_prompt)

# 3. Gate execution with a runtime ToolPolicy
policy = ToolPolicy(
    allowlist=["get_weather", "read_file"],
    allowed_roots=["/workspace/project"],
    max_calls=20,
)
decision = policy.evaluate("get_weather", result.data)
assert decision.allowed

# 4. Redact secrets before logging
safe_log = redact_secrets("Authorization: Bearer super_secret_token_value_123456")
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
├── validator.py   # JSON Schema subset validator, safe primitive coercer & repair prompt builder
├── policy.py      # Runtime ToolPolicy gate (allow/deny, path containment, budgets) & secret redactor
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
