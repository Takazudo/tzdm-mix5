#!/usr/bin/env bash
# Checks of this board that need KiCad 10.0.9. PYTHON must import pcbnew, numpy and trimesh.
set -euo pipefail
"${PYTHON:-/usr/bin/python3}" "$(dirname "$0")/board.py"
"${PYTHON:-/usr/bin/python3}" "$(dirname "$0")/stray.py"
