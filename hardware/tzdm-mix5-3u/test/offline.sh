#!/usr/bin/env bash
# Checks of this board that need only the Python standard library.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 cad/width_study.py --check
python3 test/fit.py --mutate
