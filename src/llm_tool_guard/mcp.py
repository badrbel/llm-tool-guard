"""MCP JSON-RPC, OpenAI/Anthropic tool-call adapters, and @guarded_tool decorator."""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from .pipeline import GuardResult, guard_tool_call
from .policy import ToolPolicy


class ToolGuardError(ValueError):
    """Raised by @guarded_tool when extraction, schema validation, or policy fails."""

    def __init__(self, result: GuardResult) -> None:
        self.result = result
        detail = _failure_reason(result)
        super().__init__(f"Tool '{result.tool_name}' blocked at stage '{result.stage}': {detail}")


def _failure_reason(result: GuardResult) -> str:
    if result.decision and not result.decision.allowed:
        return result.decision.reason
    if result.validation and result.validation.issues:
        return "; ".join(f"{i.path}: {i.message}" for i in result.validation.issues)
    if result.repair_prompt:
        return result.repair_prompt.splitlines()[0]
    return f"blocked at stage '{result.stage}'"


def _unknown_tool_result(tool_name: str, known: Mapping[str, Any]) -> GuardResult:
    available = ", ".join(sorted(known.keys())) or "none"
    prompt = f"Unknown tool '{tool_name}'. Available tools: {available}."
    return GuardResult(
        ok=False,
        tool_name=str(tool_name),
        data=None,
        stage="schema",
        repair_prompt=prompt,
    )


def guard_mcp_call(
    request: Mapping[str, Any],
    schemas: Mapping[str, dict[str, Any]],
    *,
    policy: ToolPolicy | None = None,
    coerce: bool = True,
    apply_defaults: bool = True,
    consume_budget: bool = True,
) -> GuardResult:
    """Guard an MCP JSON-RPC `tools/call` payload against declared schemas and policy."""
    if not isinstance(request, Mapping):
        return GuardResult(
            ok=False,
            tool_name="",
            data=None,
            stage="extract",
            repair_prompt="MCP request must be a JSON object with a 'params' mapping.",
        )

    params = request.get("params")
    if not isinstance(params, Mapping):
        return GuardResult(
            ok=False,
            tool_name="",
            data=None,
            stage="extract",
            repair_prompt="MCP tools/call payload must include a 'params' object.",
        )

    tool_name = params.get("name")
    if not isinstance(tool_name, str) or not tool_name.strip():
        return GuardResult(
            ok=False,
            tool_name="",
            data=None,
            stage="extract",
            repair_prompt="MCP tools/call params must include a non-empty string 'name'.",
        )

    if tool_name not in schemas:
        return _unknown_tool_result(tool_name, schemas)

    arguments = params.get("arguments", {})
    return guard_tool_call(
        tool_name,
        arguments,
        schemas[tool_name],
        policy=policy,
        coerce=coerce,
        apply_defaults=apply_defaults,
        consume_budget=consume_budget,
    )


def guard_openai_tool_call(
    tool_call: Mapping[str, Any],
    schemas: Mapping[str, dict[str, Any]],
    *,
    policy: ToolPolicy | None = None,
    coerce: bool = True,
    apply_defaults: bool = True,
    consume_budget: bool = True,
) -> GuardResult:
    """Guard an OpenAI (`function.name`/`function.arguments`) or Anthropic (`name`/`input`) tool call."""
    if not isinstance(tool_call, Mapping):
        return GuardResult(
            ok=False,
            tool_name="",
            data=None,
            stage="extract",
            repair_prompt="Tool call must be a mapping.",
        )

    fn_block = tool_call.get("function")
    if isinstance(fn_block, Mapping):
        tool_name = fn_block.get("name")
        raw_args = fn_block.get("arguments", {})
    else:
        tool_name = tool_call.get("name")
        if "input" in tool_call:
            raw_args = tool_call["input"]
        else:
            raw_args = tool_call.get("arguments", {})

    if not isinstance(tool_name, str) or not tool_name.strip():
        return GuardResult(
            ok=False,
            tool_name="",
            data=None,
            stage="extract",
            repair_prompt="Tool call must include a non-empty tool 'name'.",
        )

    if tool_name not in schemas:
        return _unknown_tool_result(tool_name, schemas)

    return guard_tool_call(
        tool_name,
        raw_args,
        schemas[tool_name],
        policy=policy,
        coerce=coerce,
        apply_defaults=apply_defaults,
        consume_budget=consume_budget,
    )


def guarded_tool(
    schema: dict[str, Any],
    *,
    name: str | None = None,
    policy: ToolPolicy | None = None,
    coerce: bool = True,
    apply_defaults: bool = True,
    on_error: str = "raise",
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator guarding sync or async tool functions with schema validation and ToolPolicy.

    `on_error` accepts:
    - `"raise"` (default): raises `ToolGuardError(result)`.
    - `"return_dict"`: returns a structured error dictionary suitable for LLM/MCP tool replies.
    """
    if on_error not in ("raise", "return_dict"):
        raise ValueError("on_error must be 'raise' or 'return_dict'")

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        tool_name = name or fn.__name__
        sig = inspect.signature(fn)

        def _prepare(args: tuple[Any, ...], kwargs: dict[str, Any]) -> GuardResult:
            try:
                bound = sig.bind_partial(*args, **kwargs)
                raw_dict = dict(bound.arguments)
            except TypeError:
                raw_dict = dict(kwargs)
            return guard_tool_call(
                tool_name,
                raw_dict,
                schema,
                policy=policy,
                coerce=coerce,
                apply_defaults=apply_defaults,
            )

        def _handle_failure(res: GuardResult) -> dict[str, Any]:
            if on_error == "raise":
                raise ToolGuardError(res)
            return {
                "error": True,
                "tool": res.tool_name,
                "stage": res.stage,
                "reason": _failure_reason(res),
                "repair_prompt": res.repair_prompt,
            }

        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                res = _prepare(args, kwargs)
                if not res.ok:
                    return _handle_failure(res)
                return await fn(**res.data)

            return async_wrapper

        @functools.wraps(fn)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            res = _prepare(args, kwargs)
            if not res.ok:
                return _handle_failure(res)
            return fn(**res.data)

        return sync_wrapper

    return decorator


def guard_tool_calls(
    tool_calls: Iterable[Mapping[str, Any]],
    schemas: Mapping[str, dict[str, Any]],
    *,
    policy: ToolPolicy | None = None,
    coerce: bool = True,
    apply_defaults: bool = True,
    stop_on_error: bool = False,
    consume_budget: bool = True,
) -> list[GuardResult]:
    """Guard a batch of parallel tool calls (OpenAI, Anthropic, or MCP JSON-RPC) in order.

    All calls share the same `policy` budget. When `stop_on_error=True`, processing
    stops immediately after the first failed call.
    """
    results: list[GuardResult] = []
    for call in tool_calls:
        if (
            isinstance(call, Mapping)
            and isinstance(call.get("params"), Mapping)
            and "function" not in call
        ):
            res = guard_mcp_call(
                call,
                schemas,
                policy=policy,
                coerce=coerce,
                apply_defaults=apply_defaults,
                consume_budget=consume_budget,
            )
        else:
            res = guard_openai_tool_call(
                call,
                schemas,
                policy=policy,
                coerce=coerce,
                apply_defaults=apply_defaults,
                consume_budget=consume_budget,
            )
        results.append(res)
        if stop_on_error and not res.ok:
            break
    return results


def to_mcp_error_result(result: GuardResult) -> dict[str, Any]:
    """Convert a failed GuardResult into a spec-compliant MCP `tools/call` error payload."""
    if result.ok:
        raise ValueError("to_mcp_error_result requires a failed GuardResult (ok=False)")
    text = result.repair_prompt.strip() if result.repair_prompt else _failure_reason(result)
    return {
        "isError": True,
        "content": [
            {
                "type": "text",
                "text": text,
            }
        ],
    }
