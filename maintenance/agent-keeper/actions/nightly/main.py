#!/usr/bin/env python3
"""The Nightly check Action: one pass of nightly.nightly with the app's settings and the AGENT_GH_TOKEN secret."""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # an Action only gets its own folder
import board  # noqa: E402
import nightly  # noqa: E402


def main() -> int:
    try:
        config = board.Config.from_env(os.environ)
        result = nightly.nightly(board.GitHub(config.token), config)
    except board.BoardError as error:
        print(json.dumps({"started": False, "version": "", "message": str(error)}))
        print(f"Nightly check failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
