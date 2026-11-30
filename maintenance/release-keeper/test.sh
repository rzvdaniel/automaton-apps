#!/bin/sh
# How this app tests itself; .github/workflows/app-tests.yml runs it from the app folder (python 3.12).
set -eu
cd "$(dirname "$0")"
ROOT=$(cd ../.. && pwd)
PYTHON=$(command -v python3 || command -v python)
"$PYTHON" -m unittest discover -p 'test_*.py'
(cd "$ROOT" && "$PYTHON" tools/smoke_build.py maintenance/release-keeper)
