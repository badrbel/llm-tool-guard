"""Balanced JSON extraction from prose-wrapped and fenced LLM outputs."""

from __future__ import annotations

import json
import re
from typing import Any

_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*\n(.*?)```", re.DOTALL)
_TRAILING_COMMA_RE = re.compile(r",(\s*[}\]])")


def _strip_trailing_commas(candidate: str) -> str:
    """Remove trailing commas before closing braces/brackets outside string literals."""
    out: list[str] = []
    in_string = False
    escaped = False
    i = 0
    n = len(candidate)

    while i < n:
        ch = candidate[i]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue

        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue

        if ch == ",":
            j = i + 1
            while j < n and candidate[j] in " \t\r\n":
                j += 1
            if j < n and candidate[j] in "}]":
                i += 1
                continue

        out.append(ch)
        i += 1

    return "".join(out)


def _try_parse(candidate: str, *, repair_trailing_commas: bool) -> tuple[bool, Any]:
    try:
        return True, json.loads(candidate)
    except json.JSONDecodeError:
        if not repair_trailing_commas:
            return False, None
        cleaned = _strip_trailing_commas(candidate)
        if cleaned == candidate:
            return False, None
        try:
            return True, json.loads(cleaned)
        except json.JSONDecodeError:
            return False, None


def _scan_balanced_segments(text: str) -> list[str]:
    """Scan text for top-level balanced {...} and [...] segments using a string-aware lexer."""
    segments: list[str] = []
    n = len(text)
    i = 0

    while i < n:
        ch = text[i]
        if ch not in "{[":
            i += 1
            continue

        stack = ["}" if ch == "{" else "]"]
        in_string = False
        escaped = False
        j = i + 1
        found_end: int | None = None

        while j < n:
            c = text[j]
            if in_string:
                if escaped:
                    escaped = False
                elif c == "\\":
                    escaped = True
                elif c == '"':
                    in_string = False
                j += 1
                continue

            if c == '"':
                in_string = True
            elif c == "{":
                stack.append("}")
            elif c == "[":
                stack.append("]")
            elif c in "}]":
                if not stack or c != stack[-1]:
                    break
                stack.pop()
                if not stack:
                    found_end = j + 1
                    break
            j += 1

        if found_end is not None:
            segments.append(text[i:found_end])
            i = found_end
        else:
            i += 1

    return segments


def extract_json_objects(
    text: str,
    *,
    allow_arrays: bool = True,
    repair_trailing_commas: bool = True,
) -> list[Any]:
    """Extract all valid JSON objects (and optionally arrays) from raw LLM output.

    Prioritizes markdown fenced blocks when present, falling back to balanced
    brace/bracket scanning across mixed prose and tool-call payloads.
    """
    if not isinstance(text, str) or not text.strip():
        return []

    results: list[Any] = []
    seen_spans: set[str] = set()

    def _collect(candidate: str) -> None:
        ok, parsed = _try_parse(candidate, repair_trailing_commas=repair_trailing_commas)
        if not ok:
            return
        if isinstance(parsed, dict) or (allow_arrays and isinstance(parsed, list)):
            canonical = json.dumps(parsed, sort_keys=True, ensure_ascii=False)
            if canonical not in seen_spans:
                seen_spans.add(canonical)
                results.append(parsed)

    # 1. Try direct parse of full string first (fast path)
    stripped = text.strip()
    if stripped.startswith(("{", "[")):
        ok, parsed = _try_parse(stripped, repair_trailing_commas=repair_trailing_commas)
        if ok and (isinstance(parsed, dict) or (allow_arrays and isinstance(parsed, list))):
            return [parsed]

    # 2. Check fenced code blocks first (common in LLM responses)
    for match in _FENCE_RE.finditer(text):
        block = match.group(1).strip()
        if not block:
            continue
        ok, _ = _try_parse(block, repair_trailing_commas=repair_trailing_commas)
        if ok:
            _collect(block)
        else:
            for seg in _scan_balanced_segments(block):
                _collect(seg)

    if results:
        return results

    # 3. General balanced scan across arbitrary prose
    for seg in _scan_balanced_segments(text):
        _collect(seg)

    return results


def extract_first_json(
    text: str,
    *,
    allow_arrays: bool = True,
    repair_trailing_commas: bool = True,
) -> Any | None:
    """Return the first valid JSON object/array found in `text`, or None."""
    items = extract_json_objects(
        text,
        allow_arrays=allow_arrays,
        repair_trailing_commas=repair_trailing_commas,
    )
    return items[0] if items else None
