#!/bin/bash
# WAMX 0.9.5 标准档全量回归（24 套，串行）
# 用法：bash work/audit/run_regression_v095.sh
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT" || exit 1
LOG="${WAMX_REGRESSION_LOG:-$ROOT/work/audit/logs/v0.9.5-final-regression.log}"
mkdir -p "$(dirname "$LOG")"
: > "$LOG"
SUITES=(
  verify_update_core
  verify_update_gate
  verify_onboarding
  verify_shell_diagnostics
  verify_update_shell
  verify_desktop_shell
  verify_mac_tauri
  verify_v483
  verify_v482
  verify_v479
  verify_v474
  verify_v472
  verify_v463_s3_ui
  verify_v463_s4s5_ui
  verify_v463_s8_ui
  verify_v465
  verify_v466
  verify_v467
  verify_v468
  verify_v469
  verify_v470
  verify_v475
  verify_v476
  verify_v477
)
fail=0
for s in "${SUITES[@]}"; do
  echo "===== $s =====" >> "$LOG"
  .venv/bin/python "work/audit/$s.py" >> "$LOG" 2>&1
  code=$?
  echo "EXIT $code" >> "$LOG"
  if [ "$code" -ne 0 ]; then fail=$((fail + 1)); fi
done
echo "REGRESSION DONE fail=$fail (suites=${#SUITES[@]})" >> "$LOG"
exit 0
