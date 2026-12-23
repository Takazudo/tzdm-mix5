#!/usr/bin/env bash
# Compare the public site with doc/dist, built from the same commit. SITE overrides the address, TRIES the retries.
set -euo pipefail
cd "$(dirname "$0")/.."
site=${SITE:-https://tzdm-mix5.zudolab.dev}
page=$(mktemp)
trap 'rm -f "$page"' EXIT
compare() {
  local route file code
  for route in / /docs/project/ /docs/project/how-to-use/ /docs/components/ /favicon.svg /viewer/boot.js /viewer/scene.js \
    /docs/project/tzdm-mix5-3u/ /docs/project/tzdm-mix5-3u/bom/ /viewer/tzdm-mix5-3u/ "${models[@]}"; do
    file=doc/dist$route
    if [[ -d $file ]]; then file+=index.html; fi
    curl -fsS --max-time 20 -o "$page" "$site$route" || { echo "no answer: $route"; return 1; }
    cmp -s "$page" "$file" || { echo "differs from the build: $route"; return 1; }
  done
  for route in /docs/claude/ /files/private /missing /viewer/tzdm-mix5-3u/stray.glb; do
    code=$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' "$site$route") || return 1
    [[ $code == 404 ]] || { echo "expected 404, got $code: $route"; return 1; }
  done
  [[ "$(curl -fsSL --max-time 20 -o /dev/null -w '%{url_effective}' "$site/docs/project")" == "$site/docs/project/" ]] ||
    { echo 'no slash redirect'; return 1; }
}
mapfile -t models < <(cd doc/dist && find viewer -name '*.glb' -printf '/%p\n' | sort)
((${#models[@]})) || { echo 'FAIL no 3D model in doc/dist'; exit 1; }
# The edge can serve the previous version for a short time after an upload.
for ((try = 1; try <= ${TRIES:-12}; try++)); do
  if compare; then echo "PASS $site matches the build"; exit 0; fi
  sleep "${WAIT:-10}"
done
echo "FAIL $site does not match the build. On the first deployment, attach the custom domain to the Worker, then run again."
exit 1
