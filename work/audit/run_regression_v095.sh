#!/bin/bash
# =============================================================================
# WAMX 0.9.5 标准档全量回归 runner（默认 33 套，串行）
#
# 用法（详见 work/audit/README.md）：
#   bash work/audit/run_regression_v095.sh                        # 默认 33 套
#   WAMX_SUITES="verify_v467 verify_v468" bash ...               # 只跑指定的（逗号/空格分隔，可带 .py）
#   WAMX_SKIP_SUITES="verify_mac_tauri" bash ...                 # 从选择集中排除
#   WAMX_TAGS="backend" bash ...                                 # 按标签过滤：backend | ui | mac
#   WAMX_PY=/path/to/python bash ...                             # 指定解释器（默认 .venv/bin/python）
#   WAMX_REGRESSION_LOG=/path/regression.log bash ...            # 日志路径（默认 work/audit/logs/...）
#
# 约定：
#   - 失败非 0 退出：退出码 = 失败套件数（含「缺套件」）。缺文件不静默跳过，直接记为失败。
#   - 不 set -e：一套失败不影响后续 suite 继续跑，末尾统一汇总。
#   - 每套日志内写 `===== [i/N] suite =====` / `EXIT <code> <耗时>s`；日志头写日期、commit、
#     平台、Python、ffmpeg 版本。
#   - 壳测试与运行中的客户端共存：统一 export WAMX_SKIP_SINGLE_INSTANCE=1。
#   - 套件标签见 work/audit/README.md（backend=无 Playwright/无真壳，ui=Playwright，mac=需要 macOS+壳）。
# =============================================================================
set -u

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT" || exit 3

LOG="${WAMX_REGRESSION_LOG:-$ROOT/work/audit/logs/v0.9.5-final-regression.log}"
mkdir -p "$(dirname "$LOG")" || exit 3
: > "$LOG"

PY="${WAMX_PY:-$ROOT/.venv/bin/python}"

# 壳测试与运行中的 WAMX 客户端共存（v0.9.5 钩子）
export WAMX_SKIP_SINGLE_INSTANCE=1
export PYTHONUNBUFFERED=1

# ---------------------------------------------------------------------------
# 默认套件（33 套，顺序即执行顺序）
# ---------------------------------------------------------------------------
DEFAULT_SUITES="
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
  verify_build_info
  verify_p0_import
  verify_p0_task_status
  verify_p0_av
  verify_library_ui
  verify_production_ui
  verify_selection_plan
  verify_selection_ui
  verify_selection_render
"

# ---------------------------------------------------------------------------
# 套件标签（bash 3.2 没有关联数组，用 case 函数；新增套件时在此登记）
#   backend = 纯 Python/ffmpeg，无 Playwright、无真壳，可在 Windows/Linux CI 跑
#   ui      = Playwright（需要 chromium + 本机临时实例）
#   mac     = 需要 macOS / 已构建 Tauri 壳（Windows CI 应跳过）
# ---------------------------------------------------------------------------
tags_of() {
  case "$1" in
    verify_library_paths | verify_clips | verify_clip_render | verify_clip_seek | verify_clip_export | \
      verify_clip_journey | verify_clip_volume | verify_clip_recovery)
      echo "backend" ;;
    verify_clip_webkit)
      echo "mac" ;;
    verify_picker_clips_ui | verify_clips_ui | verify_clip_export_ui)
      echo "ui" ;;
    verify_update_core | verify_c1 | verify_c2 | verify_c3 | verify_b | verify_music | \
      verify_bgm | verify_asr | verify_sub | verify_ratio | verify_build_info | \
      verify_p0_import | verify_p0_av | verify_selection_plan | verify_selection_render)
      echo "backend" ;;
    verify_update_shell | verify_desktop_shell | verify_mac_tauri | verify_license_shell)
      echo "mac" ;;
    verify_update_gate | verify_onboarding | verify_shell_diagnostics | verify_license_ui | \
      verify_v463_s3_ui | verify_v463_s4s5_ui | verify_v463_s8_ui | \
      verify_v465 | verify_v466 | verify_v467 | verify_v468 | verify_v469 | verify_v470 | \
      verify_v472 | verify_v474 | verify_v475 | verify_v476 | verify_v477 | \
      verify_library_ui | verify_production_ui | verify_selection_ui | verify_p0_task_status | \
      verify_v479 | verify_v480 | verify_v482 | verify_v483 | \
      verify_b_ui | verify_c1_ui | verify_c2_ui | verify_c3_ui)
      echo "ui" ;;
    *)
      echo "" ;;
  esac
}

has_word() { # $1=词串 $2=词
  case " $1 " in
    *" $2 "*) return 0 ;;
  esac
  return 1
}

logline() { # 同时写日志与终端
  echo "$*" >> "$LOG"
  echo "$*"
}

# ---------------------------------------------------------------------------
# 解释器检查
# ---------------------------------------------------------------------------
if [ ! -x "$PY" ]; then
  logline "错误：解释器不可执行：$PY"
  logline "      新 clone 需要自建 .venv（见 work/audit/README.md「依赖与环境」）："
  logline "        python3 -m venv .venv && .venv/bin/pip install -e . && .venv/bin/pip install playwright"
  logline "        .venv/bin/python -m playwright install chromium"
  logline "      或用 WAMX_PY=/path/to/python 指定解释器。"
  exit 3
fi

# ---------------------------------------------------------------------------
# 选择集：WAMX_SUITES / WAMX_SKIP_SUITES / WAMX_TAGS
# ---------------------------------------------------------------------------
if [ -n "${WAMX_SUITES:-}" ]; then
  RAW="${WAMX_SUITES//,/ }"
  RAW="${RAW//|/ }"
else
  RAW="$DEFAULT_SUITES"
fi

SEL=""
for raw in $RAW; do
  s="${raw##*/}"   # 允许写 work/audit/verify_x.py
  s="${s%.py}"     # 允许带 .py
  [ -n "$s" ] || continue
  has_word "$SEL" "$s" || SEL="$SEL $s"
done
SEL="$(echo "$SEL" | sed 's/^ *//; s/ *$//')"

DROPPED_SKIP=""
if [ -n "${WAMX_SKIP_SUITES:-}" ]; then
  SKIP="$(echo "${WAMX_SKIP_SUITES//,/ }" | tr -s ' ')"
  KEPT=""
  for s in $SEL; do
    if has_word "$SKIP" "$s"; then
      DROPPED_SKIP="$DROPPED_SKIP $s"
    else
      KEPT="$KEPT $s"
    fi
  done
  SEL="$(echo "$KEPT" | sed 's/^ *//; s/ *$//')"
fi

TAG_FILTER="$(echo "${WAMX_TAGS:-}" | tr ',' ' ' | tr '|' ' ')"
TAG_FILTER="$(echo "$TAG_FILTER" | tr -s ' ' | sed 's/^ *//; s/ *$//')"
DROPPED_TAGS=""
if [ -n "$TAG_FILTER" ]; then
  for t in $TAG_FILTER; do
    has_word "backend ui mac" "$t" || logline "警告：未知标签 '$t'（可用：backend ui mac）"
  done
  KEPT=""
  for s in $SEL; do
    st="$(tags_of "$s")"
    keep=0
    for t in $TAG_FILTER; do
      if has_word "$st" "$t"; then keep=1; fi
    done
    if [ "$keep" = 1 ]; then
      KEPT="$KEPT $s"
    else
      DROPPED_TAGS="$DROPPED_TAGS $s"
    fi
  done
  SEL="$(echo "$KEPT" | sed 's/^ *//; s/ *$//')"
fi

N=0
for s in $SEL; do N=$((N + 1)); done
if [ "$N" -eq 0 ]; then
  logline "错误：选择集为空（WAMX_SUITES='${WAMX_SUITES:-}' WAMX_SKIP_SUITES='${WAMX_SKIP_SUITES:-}' WAMX_TAGS='${WAMX_TAGS:-}'）"
  logline "      可用标签：backend / ui / mac；默认套件清单见 work/audit/run_regression_v095.sh 顶部。"
  exit 2
fi

# ---------------------------------------------------------------------------
# 日志头：日期 / commit / 平台 / Python / ffmpeg
# ---------------------------------------------------------------------------
GIT_COMMIT="$(git rev-parse HEAD 2>/dev/null || true)"
[ -n "$GIT_COMMIT" ] || GIT_COMMIT="(无 git 仓库)"
GIT_DIRTY="clean"
if [ -n "$(git status --porcelain 2>/dev/null | head -1)" ]; then GIT_DIRTY="dirty（工作树有未提交改动）"; fi
PY_VER="$("$PY" -V 2>&1 | head -1)"

FFMPEG_BIN=""
ffmpeg_in_dir() { # $1=目录；兼容 Windows 的 ffmpeg.exe
  for cand in "$1/ffmpeg" "$1/ffmpeg.exe"; do
    if [ -x "$cand" ]; then echo "$cand"; return 0; fi
  done
  return 1
}
if [ -n "${QCMIX_FFMPEG_DIR:-}" ]; then
  FFMPEG_BIN="$(ffmpeg_in_dir "$QCMIX_FFMPEG_DIR" || true)"
fi
if [ -z "$FFMPEG_BIN" ]; then
  # 与 backend/qcmix/utils.platform_tag() 同口径：Windows → win-amd64，macOS → darwin-arm64
  PLATFORM_TAG="$("$PY" -c 'import platform,sys; print(("win-" if sys.platform.startswith("win") else sys.platform + "-") + platform.machine().lower())' 2>/dev/null || true)"
  if [ -n "$PLATFORM_TAG" ]; then
    FFMPEG_BIN="$(ffmpeg_in_dir "$ROOT/tools/ffmpeg/$PLATFORM_TAG" || true)"
  fi
fi
if [ -z "$FFMPEG_BIN" ]; then
  FFMPEG_BIN="$(command -v ffmpeg 2>/dev/null || true)"
fi
if [ -n "$FFMPEG_BIN" ]; then
  FFMPEG_VER="$("$FFMPEG_BIN" -version 2>&1 | head -1)"
else
  FFMPEG_VER="(未找到 ffmpeg：安装 FFmpeg 或设置 QCMIX_FFMPEG_DIR)"
fi

logline "=============================================================="
logline "WAMX 回归 · $(date '+%Y-%m-%d %H:%M:%S %z')"
logline "仓库根   : $ROOT"
logline "git HEAD : $GIT_COMMIT ($GIT_DIRTY)"
logline "平台     : $(uname -sm)"
logline "Python   : $PY_VER  [$PY]"
logline "ffmpeg   : $FFMPEG_VER"
logline "套件     : $N 套（WAMX_SUITES='${WAMX_SUITES:-}')"
[ -n "$DROPPED_SKIP" ] && logline "跳过     :$(echo "$DROPPED_SKIP" | sed 's/^/ /')  （WAMX_SKIP_SUITES）"
[ -n "$DROPPED_TAGS" ] && logline "标签过滤 :$(echo "$DROPPED_TAGS" | sed 's/^/ /')  ← 被 WAMX_TAGS='$TAG_FILTER' 排除"
logline "壳测试   : WAMX_SKIP_SINGLE_INSTANCE=1"
logline "日志     : $LOG"
logline "=============================================================="

# ---------------------------------------------------------------------------
# 执行（串行）
# ---------------------------------------------------------------------------
fail=0
missing=0
passed=0
i=0
total_start="$(date +%s)"
SUMMARY=""

for s in $SEL; do
  i=$((i + 1))
  f="$ROOT/work/audit/$s.py"
  logline "===== [$i/$N] $s ====="

  if [ ! -f "$f" ]; then
    missing=$((missing + 1))
    fail=$((fail + 1))
    logline "缺套件 ${s}（找不到 work/audit/$s.py）——记为失败，不静默跳过"
    SUMMARY="${SUMMARY}$(printf '%-26s %-8s %s' "$s" "MISSING" "缺套件")"$'\n'
    continue
  fi

  t0="$(date +%s)"
  "$PY" "$f" >> "$LOG" 2>&1
  code=$?
  t1="$(date +%s)"
  elapsed=$((t1 - t0))
  logline "EXIT $code  ${elapsed}s"

  if [ "$code" -ne 0 ]; then
    fail=$((fail + 1))
    SUMMARY="${SUMMARY}$(printf '%-26s %-8s %ss' "$s" "FAIL($code)" "$elapsed")"$'\n'
  else
    passed=$((passed + 1))
    SUMMARY="${SUMMARY}$(printf '%-26s %-8s %ss' "$s" "PASS" "$elapsed")"$'\n'
  fi
done

total_elapsed=$(( $(date +%s) - total_start ))

# ---------------------------------------------------------------------------
# 汇总 + 真实退出码
# ---------------------------------------------------------------------------
logline ""
logline "================ 汇总 ================"
printf '%s' "$SUMMARY" | while IFS= read -r line; do
  [ -n "$line" ] && logline "$line"
done
logline "--------------------------------------"
logline "套件 $N · PASS $passed · FAIL ${fail}（缺套件 ${missing}）· 总耗时 ${total_elapsed}s"
logline "日志：$LOG"
if [ "$fail" -ne 0 ]; then
  logline "结果：失败（退出码 ${fail}）"
else
  logline "结果：全部通过"
fi

exit "$fail"
