#!/usr/bin/env bash
# Offline checks: evidence, generated pages, site and publication. No KiCad and no network.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 hardware/shared/panel/sync.py --check
for hook in hardware/*/test/offline.sh; do
  if [[ -f $hook ]]; then echo "== $hook"; bash "$hook"; fi
done
python3 hardware/shared/sim/run.py --check
node doc/viewer/build.mjs --self-test
python3 verification/bom_pages.py --check
python3 verification/bom_pages.py --self-test
pnpm circuit:doctor
pnpm circuit:check
node circuit/checks/central-parts.mjs
pnpm circuit:generate
pnpm check
pnpm build
pnpm check:site
python3 verification/publication.py
python3 verification/publication.py --self-test
pnpm exec cf deploy ./doc/dist --dry-run --no-provision
diff -qr doc/dist .cloudflare/output/v1/workers/default/assets
test -z "$(git status --porcelain -- circuit/generated doc/src/content/docs/components)" || { echo 'FAIL generated pages differ from the committed ones'; exit 1; }
echo 'PASS offline checks'
