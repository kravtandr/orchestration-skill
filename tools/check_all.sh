#!/bin/sh
# Run the complete offline acceptance suite without rewriting generated data.
set -eu
cd "$(dirname "$0")/.."
python3 -B study/publish.py --check
python3 -B tools/sync_site.py --check
python3 -B -m unittest discover
node tools/test_site.cjs
git diff --check
