#!/usr/bin/env python3
"""Fail when a PR diff adds more than a few comment or docstring lines, unless the PR body has a `Comments: <why>` line.

Usage: new-comments.py <diff-file> [--body-file FILE] [--max N]   (PR body also read from $PR_BODY)
"""
import argparse
import os
import pathlib
import re
import sys

SLASH = (".cs", ".ts", ".tsx", ".js", ".jsx", ".vue", ".mjs", ".cjs")
HASH = (".py", ".sh", ".bash")
EXPLAINED = re.compile(r"^\s*Comments:\s*\S", re.M)


def added_comment_lines(diff: str) -> list:
    found, path, in_doc = [], "", False
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path, in_doc = line[4:].removeprefix("b/"), False
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        text = line[1:].strip()
        if path.endswith(HASH):
            if text.startswith("#") and not text.startswith("#!"):
                found.append((path, text))
            if path.endswith(".py"):
                quotes = text.count('"""') + text.count("'''")
                if in_doc or text.startswith(('"""', "'''")):
                    found.append((path, text))
                if quotes % 2:
                    in_doc = not in_doc
        elif path.endswith(SLASH):
            if text.startswith(("//", "/*", "*")) and text != "*":
                found.append((path, text))
    return found


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("diff")
    parser.add_argument("--body-file")
    parser.add_argument("--max", type=int, default=3)
    args = parser.parse_args(argv)
    body = pathlib.Path(args.body_file).read_text() if args.body_file else os.environ.get("PR_BODY", "")
    found = added_comment_lines(pathlib.Path(args.diff).read_text())
    if len(found) > args.max and not EXPLAINED.search(body):
        print(f"{len(found)} comment lines added (limit {args.max}); remove them or add a `Comments: <why>` line to the PR description:")
        for path, text in found:
            print(f"  {path}: {text[:80]}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
