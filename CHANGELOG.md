# Changelog

All notable changes to `llm-tool-guard` are documented in this file.

## [0.4.0] - 2027-01-01

### Added
- **JSON Schema Combinators & Draft 2020-12 Constraints (`src/llm_tool_guard/validator.py`):** Added `anyOf` and `oneOf` (with exact-match preference before optional safe coercion — ideal for Pydantic v2 / MCP nullable schemas), strict `const`, `exclusiveMinimum`, `exclusiveMaximum`, and `uniqueItems` with JSON type-aware equality (`True != 1`).
- **Batch Parallel Tool-Call Guard (`guard_tool_calls`):** Guards sequences of mixed OpenAI Chat, OpenAI Responses, Anthropic `tool_use`, and MCP JSON-RPC `tools/call` payloads in order while sharing a single `ToolPolicy` budget, with optional `stop_on_error=True`.
- **MCP Error Formatter (`to_mcp_error_result`):** Converts any failed `GuardResult` directly into a spec-compliant MCP `tools/call` error reply (`{"isError": True, "content": [{"type": "text", "text": ...}]}`).
- **PyPI Trusted Publishing Workflow (`.github/workflows/publish.yml`):** Automated `sdist` + `wheel` build and OIDC PyPI publishing on GitHub Releases.
- **Expanded Test Suite:** Added 9 new unit tests in `tests/test_validator.py` and `tests/test_mcp.py` (55 total tests).

## [0.3.0] - 2026-12-26

### Added
- **Sync & Async `@guarded_tool` Decorator (`src/llm_tool_guard/mcp.py`):** Wraps synchronous and `async def` Python/FastMCP tool handlers with automatic schema validation, safe coercion, default injection, and `ToolPolicy` enforcement (`on_error="raise"` or `"return_dict"`).
- **MCP JSON-RPC Adapter (`guard_mcp_call`):** Directly guards standard MCP `tools/call` payloads (`params.name` + `params.arguments`) against declared tool schemas and runtime policy.
- **OpenAI / Anthropic Tool-Call Adapter (`guard_openai_tool_call`):** Directly guards `{"function": {"name", "arguments"}}` and `{"name", "input"}` tool calls, including prose-wrapped or stringified JSON arguments.
- **`ToolGuardError` Exception:** Carries the full `GuardResult` for clean programmatic handling.
- **Expanded Test Suite:** Added `tests/test_mcp.py` (12 unit tests covering sync/async decorators, MCP JSON-RPC, and OpenAI/Anthropic adapters).

## [0.2.0] - 2026-12-25

### Added
- **Unified Pipeline API (`guard_tool_call`, `GuardResult`):** Single-call `extract -> validate -> policy` guardrail flow returning structured stage outcomes and ready-to-send LLM retry prompts without burning tool call budget on invalid payloads.
- **JSON Schema `pattern` validation:** Regex validation for string tool arguments with structured `ValidationIssue` reporting.
- **JSON Schema `default` value injection (`apply_defaults`):** Deep-copied default population for missing optional object properties prior to constraint checks.
- **Runnable Agent Loop Example:** Added `examples/mcp_agent_loop.py` demonstrating end-to-end extraction, schema validation, path-traversal blocking, and secret redaction.
- **Expanded Test Suite:** Added `tests/test_pipeline.py` and additional schema tests in `tests/test_validator.py`.

## [0.1.0] - 2026-12-23

### Added
- Initial zero-dependency Python 3.10+ release with `extractor`, `validator`, `policy`, `cli`, 27 unit tests, and GitHub Actions CI across Python 3.10–3.12.
