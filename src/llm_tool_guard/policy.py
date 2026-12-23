"""Runtime safety policy guardrails and secret redaction for LLM & MCP tool execution."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("github_fine_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("openai_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{16,}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
)


def redact_secrets(text: str, *, replacement: str = "[REDACTED]") -> str:
    """Mask common API keys, PATs, Bearer tokens, and JWTs before logging or telemetry."""
    if not isinstance(text, str) or not text:
        return text
    masked = text
    for label, pattern in _SECRET_PATTERNS:
        if label == "bearer_token":
            masked = pattern.sub(f"Bearer {replacement}", masked)
        else:
            masked = pattern.sub(replacement, masked)
    return masked


@dataclass(frozen=True)
class PolicyDecision:
    """Result of evaluating a tool call against a ToolPolicy."""

    allowed: bool
    reason: str
    tool_name: str
    violations: list[str] = field(default_factory=list)


class ToolPolicy:
    """Declarative runtime policy gate for AI agent and MCP tool invocations."""

    def __init__(
        self,
        *,
        allowlist: Iterable[str] | None = None,
        denylist: Iterable[str] | None = None,
        max_payload_bytes: int = 65_536,
        max_calls: int | None = None,
        allowed_roots: Iterable[str | Path] | None = None,
        path_arg_names: Iterable[str] = ("path", "file_path", "filepath", "dir", "directory", "target"),
    ) -> None:
        self.allowlist = set(allowlist) if allowlist is not None else None
        self.denylist = set(denylist) if denylist is not None else set()
        self.max_payload_bytes = max_payload_bytes
        self.max_calls = max_calls
        self.allowed_roots = [Path(p).resolve() for p in (allowed_roots or ())]
        self.path_arg_names = {name.lower() for name in path_arg_names}
        self._call_count = 0

    @property
    def call_count(self) -> int:
        return self._call_count

    def reset_budget(self) -> None:
        self._call_count = 0

    def _is_within_allowed_roots(self, raw_path: str) -> bool:
        if not self.allowed_roots:
            return True
        if not raw_path or "\x00" in raw_path:
            return False

        # Reject explicit parent traversal when relative and escaping all roots
        candidate = Path(raw_path)
        for root in self.allowed_roots:
            resolved = (root / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
            try:
                resolved.relative_to(root)
                return True
            except ValueError:
                continue
        return False

    def _collect_path_violations(self, obj: Any, prefix: str = "$") -> list[str]:
        violations: list[str] = []
        if isinstance(obj, dict):
            for key, val in obj.items():
                child_path = f"{prefix}.{key}"
                if isinstance(val, str) and key.lower() in self.path_arg_names:
                    if not self._is_within_allowed_roots(val):
                        violations.append(
                            f"Path argument '{child_path}' ({val!r}) escapes allowed roots"
                        )
                elif isinstance(val, (dict, list)):
                    violations.extend(self._collect_path_violations(val, child_path))
        elif isinstance(obj, list):
            for idx, item in enumerate(obj):
                if isinstance(item, (dict, list)):
                    violations.extend(self._collect_path_violations(item, f"{prefix}[{idx}]"))
        return violations

    def evaluate(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        consume_budget: bool = True,
    ) -> PolicyDecision:
        """Evaluate whether a tool call is permitted under the active policy."""
        violations: list[str] = []
        args = arguments if arguments is not None else {}

        if not tool_name or not isinstance(tool_name, str):
            violations.append("Tool name must be a non-empty string")
        else:
            if tool_name in self.denylist:
                violations.append(f"Tool '{tool_name}' is explicitly denied by policy")
            if self.allowlist is not None and tool_name not in self.allowlist:
                violations.append(f"Tool '{tool_name}' is not in the policy allowlist")

        if self.max_calls is not None and self._call_count >= self.max_calls:
            violations.append(f"Tool call budget exhausted ({self._call_count}/{self.max_calls})")

        try:
            payload_bytes = len(json.dumps(args, ensure_ascii=False).encode("utf-8"))
        except (TypeError, ValueError) as exc:
            violations.append(f"Arguments are not JSON-serializable: {exc}")
            payload_bytes = 0

        if payload_bytes > self.max_payload_bytes:
            violations.append(
                f"Argument payload size {payload_bytes} bytes exceeds limit of {self.max_payload_bytes} bytes"
            )

        if self.allowed_roots:
            violations.extend(self._collect_path_violations(args))

        if violations:
            return PolicyDecision(
                allowed=False,
                reason="; ".join(violations),
                tool_name=str(tool_name),
                violations=violations,
            )

        if consume_budget:
            self._call_count += 1

        return PolicyDecision(
            allowed=True,
            reason="ok",
            tool_name=tool_name,
            violations=[],
        )
