#!/usr/bin/env python3
"""The Verify Action: one pass of board.verify with the app's settings and the AGENT_GH_TOKEN secret."""

from __future__ import annotations

import json
import os
import sys

import board  # a copy of ../pick/board.py: every Action runs from its own folder (test_keeper checks they match)


def main() -> int:
    try:
        config = board.Config.from_env(os.environ)
        result = board.verify(board.GitHub(config.token), config)
    except board.BoardError as error:
        print(json.dumps({"started": False, "version": "", "message": str(error)}))
        print(f"Verify failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
