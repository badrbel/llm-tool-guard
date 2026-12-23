"""Command-line interface for llm-tool-guard."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .extractor import extract_json_objects
from .policy import redact_secrets
from .validator import validate_tool_args


def _read_input(path: str | None) -> str:
    if path and path != "-":
        return Path(path).read_text(encoding="utf-8")
    return sys.stdin.read()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="llm-tool-guard",
        description="Extract, validate, and sanitize LLM/MCP tool-call JSON payloads.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_extract = sub.add_parser("extract", help="Extract balanced JSON payloads from LLM text.")
    p_extract.add_argument("input", nargs="?", default="-", help="Input file path or '-' for stdin.")
    p_extract.add_argument("--no-arrays", action="store_true", help="Only extract JSON objects.")

    p_val = sub.add_parser("validate", help="Validate JSON tool arguments against a JSON Schema.")
    p_val.add_argument("--schema", required=True, help="Path to JSON Schema file.")
    p_val.add_argument("input", nargs="?", default="-", help="Input JSON file or '-' for stdin.")
    p_val.add_argument("--coerce", action="store_true", help="Enable safe primitive coercion.")

    p_red = sub.add_parser("redact", help="Redact API keys, PATs, Bearer tokens, and JWTs.")
    p_red.add_argument("input", nargs="?", default="-", help="Input file path or '-' for stdin.")

    args = parser.parse_args(argv)

    if args.command == "extract":
        raw = _read_input(args.input)
        found = extract_json_objects(raw, allow_arrays=not args.no_arrays)
        print(json.dumps(found, ensure_ascii=False, indent=2))
        return 0 if found else 1

    if args.command == "validate":
        schema = json.loads(Path(args.schema).read_text(encoding="utf-8"))
        payload = json.loads(_read_input(args.input))
        result = validate_tool_args(payload, schema, coerce=args.coerce)
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return 0 if result.valid else 2

    if args.command == "redact":
        raw = _read_input(args.input)
        sys.stdout.write(redact_secrets(raw))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
