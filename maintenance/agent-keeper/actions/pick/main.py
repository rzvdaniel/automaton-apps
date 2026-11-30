#!/usr/bin/env python3
"""The Pick up Action: one pass of board.pick_up with the app's settings and the AGENT_GH_TOKEN secret."""

from __future__ import annotations

import json
import os
import sys

import board


def ignored_run(raw: str) -> str:
    """The run id Pick up leaves out of its busy check (agent-board.sh kick sends it as {"ignore_run": "<id>"} on stdin); digits only."""
    try:
        data = json.loads(raw or "{}")
        nested = data.get("input")
        value = (nested if isinstance(nested, dict) else data).get("ignore_run")
    except (ValueError, AttributeError):
        return ""
    value = str(value or "").strip()
    return value if value.isdigit() else ""


def main() -> int:
    try:
        config = board.Config.from_env(os.environ)
        result = board.pick_up(board.GitHub(config.token), config, ignore_run=ignored_run("" if sys.stdin.isatty() else sys.stdin.read()))
    except board.BoardError as error:
        print(json.dumps({"picked": "", "message": str(error), "moved": []}))
        print(f"Pick up failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
