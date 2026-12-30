#!/usr/bin/env bash
# One local HotDay Demo. Stripe runs only when explicitly requested.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $# -gt 1 || (${1:-} != "" && ${1:-} != "--stripe-test") ]]; then
  echo "Usage: bash tools/start_demo.sh [--stripe-test]" >&2
  exit 2
fi
py=.venv-press/bin/python
if [[ ! -x "$py" ]]; then uv venv --python 3.12 .venv-press; fi
uv pip install --python "$py" -r requirements-press-local.txt
(
  cd vue-ui
  if [[ ! -x node_modules/.bin/vite ]]; then npm ci; fi
  node press-local.mjs
)
if [[ ${1:-} == "--stripe-test" ]]; then
  export PATH="$PWD/.venv-press/node_modules/.bin:$PATH"
  if [[ ! -x .venv-press/node_modules/.bin/stripe ]]; then
    npm install --prefix .venv-press --no-audit --no-fund @stripe/cli@latest
  fi
  unset STRIPE_API_KEY
  if ! stripe get /v1/prices -p hotday-demo -d 'lookup_keys[0]=hotday_demo_month_299_v1' >/dev/null 2>&1; then
    stripe login --project-name hotday-demo
  fi
  "$py" -m hotrank.newsletter.stripe_test setup
fi
exec "$py" -m hotrank.newsletter serve --seed-samples "$@"
