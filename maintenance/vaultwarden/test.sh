#!/bin/sh
set -eu
cd "$(dirname "$0")"
sh -n run.sh
python3 -m json.tool automaton.json > /dev/null
test -f icon.svg
test -f LICENSE.upstream.txt
