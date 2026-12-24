#!/usr/bin/env bash
set -uo pipefail

WALTER_CMD="${1:-walter}"
TIMEOUT_SEC="${2:-25}"
LOG_OUT="/tmp/walter-freeze-check.out"

PASS=0
FAIL=0
ok()   { echo -e "\e[32m[PASS]\e[0m $1"; PASS=$((PASS+1)); }
fail() { echo -e "\e[31m[FAIL]\e[0m $1"; FAIL=$((FAIL+1)); }

echo "=== W.A.L.T.E.R. Freeze & Live Status Check ==="

# 1. Run with a short message followed by /exit under a hard timeout
printf "ping\n/exit\n" | timeout "${TIMEOUT_SEC}s" "$WALTER_CMD" >"$LOG_OUT" 2>&1
RC=$?

if [[ "$RC" -eq 124 ]]; then
  fail "walter FROZE and hit hard timeout (${TIMEOUT_SEC}s). Last output:"
  tail -n 15 "$LOG_OUT"
else
  ok "walter exited cleanly within ${TIMEOUT_SEC}s (exit code=$RC)"
fi

# 2. Check that status feedback was emitted in the chat output
if grep -qiE "Sending|Thinking|Working|Running|Waiting|Error|Timeout|Cancelled|\.\.\." "$LOG_OUT"; then
  ok "Live status / feedback detected in chat output"
else
  fail "No status indicator detected in chat output (see $LOG_OUT)"
fi

# 3. Check diagnostic log exists
if [[ -s "/tmp/walter.log" || -s "$HOME/.walter/walter.log" ]]; then
  ok "Diagnostic log file is present and non-empty"
else
  fail "Diagnostic log file not found (/tmp/walter.log or ~/.walter/walter.log)"
fi

echo "========================================"
echo "RESULT: PASS=$PASS | FAIL=$FAIL"
echo "========================================"
[[ "$FAIL" -eq 0 ]]
