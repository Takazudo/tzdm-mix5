#!/usr/bin/env bash
# Publish doc/dist to the static Worker. Runs in the production job after validate.sh; needs the Cloudflare secrets.
set -euo pipefail
cd "$(dirname "$0")/.."
worker=tzdm-mix5
fail() { echo "FAIL $1"; exit 1; }
[[ "${CLOUDFLARE_ACCOUNT_ID:-}" =~ ^[a-f0-9]{32}$ ]] || fail 'CLOUDFLARE_ACCOUNT_ID is missing or not an account ID'
[[ "${CLOUDFLARE_API_TOKEN:-}" == cfat_* ]] || fail 'CLOUDFLARE_API_TOKEN is missing or not an account token'
body=$(mktemp)
trap 'rm -f "$body"' EXIT
# Prints the HTTP status and leaves the response in $body. The token goes through stdin, not the command line.
get() {
  printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN" |
    curl -sS --max-time 20 --config - -o "$body" -w '%{http_code}' \
      "https://api.cloudflare.com/client/v4/accounts/$CLOUDFLARE_ACCOUNT_ID/$1"
}
status=$(get tokens/verify)
[[ $status == 200 ]] && jq -e '.success and .result.status == "active"' "$body" >/dev/null || fail "the token is not active (HTTP $status)"
status=$(get "workers/scripts/$worker/settings")
# 10007: the script does not exist. Only then may this be the first deployment.
if [[ $status == 404 ]] && jq -e 'any(.errors[]; .code == 10007)' "$body" >/dev/null; then
  echo "The Worker $worker does not exist yet; this deployment creates it"
elif [[ $status == 200 ]]; then
  jq -e '.success and (.result.bindings | type == "array" and length == 0)' "$body" >/dev/null || fail 'the Worker has bindings; expected a static site'
  status=$(get "workers/scripts/$worker/deployments")
  [[ $status == 200 ]] || fail "cannot read the deployments (HTTP $status)"
  jq -e '.success and (.result.deployments[0].versions | type == "array" and length == 1 and .[0].percentage == 100)' "$body" >/dev/null ||
    fail 'traffic is split between versions'
else
  fail "cannot read the Worker settings (HTTP $status)"
fi
[[ "$(gh api "repos/$GITHUB_REPOSITORY/commits/main" --jq .sha)" == "$GITHUB_SHA" ]] || fail 'main has moved on; its own run will publish'
pnpm exec cf deploy ./doc/dist --no-provision
