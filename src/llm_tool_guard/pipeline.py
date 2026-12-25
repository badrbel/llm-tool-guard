"""Unified extract -> validate -> policy pipeline for LLM and MCP tool calls."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .extractor import extract_first_json
from .policy import PolicyDecision, ToolPolicy
from .validator import ValidationResult, format_repair_prompt, validate_tool_args


@dataclass
class GuardResult:
    """End-to-end result of guarding an LLM or MCP tool call."""

    ok: bool
    tool_name: str
    data: Any
    stage: str
    validation: ValidationResult | None = None
    decision: PolicyDecision | None = None
    repair_prompt: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "tool_name": self.tool_name,
            "data": self.data,
            "stage": self.stage,
            "validation": self.validation.to_dict() if self.validation else None,
            "decision": (
                {
                    "allowed": self.decision.allowed,
                    "reason": self.decision.reason,
                    "tool_name": self.decision.tool_name,
                    "violations": list(self.decision.violations),
                }
                if self.decision
                else None
            ),
            "repair_prompt": self.repair_prompt,
        }


def guard_tool_call(
    tool_name: str,
    raw_or_args: Any,
    schema: dict[str, Any],
    *,
    policy: ToolPolicy | None = None,
    coerce: bool = True,
    apply_defaults: bool = True,
    allow_arrays: bool = False,
    consume_budget: bool = True,
) -> GuardResult:
    """Run extraction, schema validation/coercion, and policy enforcement in one step.

    When `raw_or_args` is a string (e.g. raw LLM text containing prose or Markdown
    code fences), the first valid JSON payload is extracted before schema validation.
    Policy budget is only consumed if extraction and schema validation succeed.
    """
    payload = raw_or_args
    if isinstance(raw_or_args, str):
        extracted = extract_first_json(raw_or_args, allow_arrays=allow_arrays)
        if extracted is None:
            prompt = (
                f"No valid JSON payload was found for tool '{tool_name}'.\n"
                "Required JSON Schema:\n"
                f"{json.dumps(schema, ensure_ascii=False, sort_keys=True)}\n"
                "Return ONLY a valid JSON object matching the schema above without extra commentary."
            )
            return GuardResult(
                ok=False,
                tool_name=tool_name,
                data=None,
                stage="extract",
                repair_prompt=prompt,
            )
        payload = extracted

    validation = validate_tool_args(
        payload,
        schema,
        coerce=coerce,
        apply_defaults=apply_defaults,
    )
    if not validation.valid:
        return GuardResult(
            ok=False,
            tool_name=tool_name,
            data=validation.data,
            stage="validate",
            validation=validation,
            repair_prompt=format_repair_prompt(tool_name, validation, schema),
        )

    decision: PolicyDecision | None = None
    if policy is not None:
        args_for_policy = validation.data if isinstance(validation.data, dict) else {"value": validation.data}
        decision = policy.evaluate(
            tool_name,
            args_for_policy,
            consume_budget=consume_budget,
        )
        if not decision.allowed:
            return GuardResult(
                ok=False,
                tool_name=tool_name,
                data=validation.data,
                stage="policy",
                validation=validation,
                decision=decision,
            )

    return GuardResult(
        ok=True,
        tool_name=tool_name,
        data=validation.data,
        stage="ok",
        validation=validation,
        decision=decision,
    )
