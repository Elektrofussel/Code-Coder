#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path


DEFAULT_CLAUDE_MM_BIN = "/usr/local/sbin/claude-minimax.sh"


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a one-shot MiniMax prompt via the host-level claude-mm wrapper.",
    )
    parser.add_argument("prompt", nargs="*", help="Prompt text. If omitted, stdin is used.")
    parser.add_argument("--cwd", default=".", help="Working directory for the MiniMax run.")
    parser.add_argument(
        "--bin",
        default=os.environ.get("CLAUDE_MM_BIN", DEFAULT_CLAUDE_MM_BIN),
        help="Path to the host MiniMax wrapper.",
    )
    return parser.parse_args(argv)


def _resolve_prompt(parts: list[str]) -> str:
    if parts:
        return " ".join(parts).strip()
    if not sys.stdin.isatty():
        return sys.stdin.read().strip()
    return ""


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    prompt = _resolve_prompt(args.prompt)
    if not prompt:
        print("No prompt provided.", file=sys.stderr)
        return 2

    command = [args.bin, "-p", prompt]
    result = subprocess.run(
        command,
        cwd=str(Path(args.cwd).expanduser().resolve()),
        text=True,
        capture_output=True,
    )
    if result.stdout:
        sys.stdout.write(result.stdout)
    if result.stderr:
        sys.stderr.write(result.stderr)
    return int(result.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
