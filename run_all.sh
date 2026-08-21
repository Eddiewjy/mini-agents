#!/usr/bin/env bash
# run_all.sh — smoke-test every mini project offline.
# Runs each project's demo / tests and fails fast on any nonzero exit.
# Used by CI and by contributors before opening a PR.
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

PASS=0
FAIL=0
FAILED_NAMES=()

# run <name> <working-dir> <command...>
run() {
  local name="$1"; shift
  local dir="$1"; shift
  echo ""
  echo "=================================================================="
  echo "▶  $name"
  echo "=================================================================="
  if ( cd "$dir" && "$@" ); then
    echo "✅ $name — OK"
    PASS=$((PASS + 1))
  else
    echo "❌ $name — FAILED (exit $?)"
    FAIL=$((FAIL + 1))
    FAILED_NAMES+=("$name")
  fi
}

run "mini-deerflow"   "projects/mini-deerflow"   python3 -m mini_deerflow.demo
run "mini-swarm"      "projects/mini-swarm"      python3 -m mini_swarm.demo
run "mini-hermes"     "projects/mini-hermes"     python3 -m minihermes.cli --demo --profile /tmp/mini-agents-hermes-ci
run "mini-memgpt"     "projects/mini-memgpt"     python3 -m mini_memgpt.demo
run "mini-mcp"        "projects/mini-mcp"        python3 -m mini_mcp.demo
run "mini-layered-cli" "projects/mini-layered-cli" npm test

echo ""
echo "=================================================================="
echo "Summary: $PASS passed, $FAIL failed"
echo "=================================================================="
if [ "$FAIL" -ne 0 ]; then
  printf 'Failed: %s\n' "${FAILED_NAMES[*]}"
  exit 1
fi
echo "All mini projects ran successfully. 🎉"
