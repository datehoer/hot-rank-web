#!/usr/bin/env bash
# Run after installing requirements-press-local.txt and the Vue and browser dependencies.
set -euo pipefail
cd "$(dirname "$0")/.."
export NODE_PATH="$PWD/.venv-press/node_modules"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$PWD/.venv-press/browsers}"
export PRESS_REQUIRE_LAYOUT=1
unset PRESS_CHROMIUM
py=.venv-press/bin
"$py/ruff" check hotrank/newsletter tests/newsletter
"$py/ruff" check --select E4,E7,E9,F hotrank/press/mail_preview.py
"$py/mypy" --ignore-missing-imports --check-untyped-defs --follow-imports=silent hotrank/newsletter
(
  cd vue-ui
  files=(src/preview/{HotDayReader,DisplaySettings,IssueCover,PressLibrary,ReaderBilling,ReaderDialog,ReaderDevices,ReaderOverview,ReaderRecovery,ReaderHeader,ReaderLogin,ReaderPreferences,ReaderSubscription,SubscriptionForm,SubscriptionPlans,TestCard,ToolSheet}.vue
         src/preview/{newsletter,readerMotion,checkout,readerAccount,readerLayout}.ts src/press-admin/*.{ts,vue})
  npm run type-check
  node_modules/.bin/eslint "${files[@]}"
  node_modules/.bin/oxlint -D correctness "${files[@]}" press-local.mjs preview.mjs
  node preview.mjs snapshot
  node press-local.mjs
)
vue-ui/node_modules/.bin/oxlint -D correctness tests/hotday_demo_press.cjs
node --test tests/test_press_mail_worker.mjs
# Keep the legacy app's module-level fixtures separate from the local app.
# All three suites own their own databases, sockets and browser contexts.
pids=()
for suite in subscriptions demo press; do
  case "$suite" in
    subscriptions) paths=(tests/newsletter --ignore=tests/newsletter/test_demo.py) ;;
    demo) paths=(tests/newsletter/test_demo.py) ;;
    press) paths=(tests/test_press*.py) ;;
  esac
  "$py/python" -m pytest -q --tb=short "${paths[@]}" &
  pids+=("$!")
done
status=0
for pid in "${pids[@]}"; do
  wait "$pid" || status=1
done
exit "$status"
