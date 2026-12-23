#!/usr/bin/env bash
# KiCad 10.0.9 checks. PYTHON must import pcbnew, numpy and trimesh.
set -euo pipefail
cd "$(dirname "$0")/.."
py=${PYTHON:-/usr/bin/python3}
version=$(kicad-cli version)
[[ $version == 10.0.9* ]] || { echo "FAIL KiCad 10.0.9 required, found $version"; exit 1; }
logs=$(mktemp -d)
trap 'rm -r -- "$logs"' EXIT
declare -A jobs
start() { local name=$1; shift; "$@" > "$logs/$name" 2>&1 & jobs[$name]=$!; }
"$py" hardware/shared/gen/library.py --check
"$py" hardware/shared/gen/generate.py --check
"$py" hardware/shared/gen/model_geometry.py --receipt --check
start netlist "$py" hardware/shared/gen/verify.py --mutate
start board-tools "$py" hardware/shared/test/test_tools.py
for hook in hardware/*/test/check.sh; do
  if [[ -f $hook ]]; then start "$(basename "$(dirname "$(dirname "$hook")")")" env PYTHON="$py" bash "$hook"; fi
done
failed=0
for name in "${!jobs[@]}"; do
  if wait "${jobs[$name]}"; then echo "== $name"; else echo "== $name FAILED"; failed=1; fi
  cat "$logs/$name"
done
(( failed == 0 )) || exit 1
test -z "$(git status --porcelain -- hardware circuit/cad-receipts)" || { git status --short -- hardware circuit/cad-receipts; echo 'FAIL uncommitted or regenerated hardware files'; exit 1; }
echo 'PASS KiCad checks'
