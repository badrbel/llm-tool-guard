"""llm-tool-guard: Zero-dependency structured output extraction and runtime guardrails for LLM & MCP tool calls."""

from .extractor import extract_first_json, extract_json_objects
from .policy import PolicyDecision, ToolPolicy, redact_secrets
from .validator import (
    ValidationIssue,
    ValidationResult,
    format_repair_prompt,
    validate_tool_args,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "extract_json_objects",
    "extract_first_json",
    "validate_tool_args",
    "ValidationResult",
    "ValidationIssue",
    "format_repair_prompt",
    "ToolPolicy",
    "PolicyDecision",
    "redact_secrets",
]
