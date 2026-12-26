#!/bin/bash
# WAMX · macOS Tauri 客户端构建
#
# 产物：
#   dist-mac/WAMX.app                   原生 Tauri 壳 + Python sidecar（arm64，ad-hoc 签名）
#   dist-mac/WAMX-<版本>-arm64.dmg      Mac 安装包（拖入「应用程序」）
#
# 数据根：~/Library/Application Support/WAMX（资源在 .app/Contents/Resources，只读）
#
# 用法：
#   bash tools/build_mac_tauri.sh                 # 完整构建（含 whisper-medium 模型、含 dmg）
#   bash tools/build_mac_tauri.sh --no-model      # 快速验证（不含模型，体积小很多）
#   bash tools/build_mac_tauri.sh --no-dmg        # 不生成 dmg
#   bash tools/build_mac_tauri.sh --skip-sidecar  # 复用已有 dist/wamx-server（省 PyInstaller 时间）
#
# 前置：.venv 里有 PyInstaller；tools/ffmpeg/darwin-arm64-bundle 已生成（含 ffmpeg/ffprobe/lib）；
#       work/.toolchain（cargo）已就绪。
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

WITH_MODEL=1
WITH_DMG=1
SKIP_SIDECAR=0
for arg in "$@"; do
  case "$arg" in
    --no-model) WITH_MODEL=0 ;;
    --no-dmg) WITH_DMG=0 ;;
    --skip-sidecar) SKIP_SIDECAR=1 ;;
    *) echo "未知参数：$arg"; exit 2 ;;
  esac
done

PY="${WAMX_PY:-$ROOT/.venv/bin/python}"
# 每次构建独立留档，避免多个工作树互相覆盖日志。
LOG_DIR="${WAMX_MAC_LOG_DIR:-$(mktemp -d "${TMPDIR:-/tmp}/wamx-mac-build.XXXXXXXX")}"
mkdir -p "$LOG_DIR"
echo "本次构建日志 $LOG_DIR"
BUNDLE="$ROOT/tools/ffmpeg/darwin-arm64-bundle"
APP="$ROOT/dist-mac-build/WAMX.app"
R="$APP/Contents/Resources"
VERSION="$("$PY" -c "import sys;sys.path.insert(0,'backend');from qcmix.version import __version__;print(__version__)")"

echo "== WAMX macOS Tauri 构建（版本 ${VERSION}，模型：$([ "$WITH_MODEL" = 1 ] && echo 随包 || echo 不含)）=="

# ── [1/6] 前置检查 ─────────────────────────────────────────────────────────
if [ ! -x "$PY" ]; then echo "缺少 .venv/bin/python"; exit 1; fi
if ! "$PY" -c "import PyInstaller" 2>/dev/null; then
  echo "缺少 PyInstaller。请先运行：$PY -m pip install pyinstaller"; exit 1
fi
if [ ! -x "$BUNDLE/bin/ffmpeg" ] || [ ! -x "$BUNDLE/bin/ffprobe" ]; then
  echo "缺少 ffmpeg bundle：$BUNDLE/bin/{ffmpeg,ffprobe}"
  echo "（先跑一次旧脚本 bash tools/build_mac_client.sh，或手工生成 self-contained bundle）"
  exit 1
fi
export RUSTUP_HOME="$ROOT/work/.toolchain/rustup"
export CARGO_HOME="$ROOT/work/.toolchain/cargo"
export PATH="$CARGO_HOME/bin:$PATH"
if ! command -v cargo >/dev/null 2>&1; then echo "缺少 cargo（work/.toolchain）"; exit 1; fi
echo "OK：Python / PyInstaller / ffmpeg bundle / cargo 就绪"

# ── [1.5/6] 构建溯源（A6b）：一次生成 BUILD-INFO，随 .app / dmg 一起进包 ──────
# 落盘两处（运行时 build_info() 按优先级查找）：
#   1. work/.cache/build-info/ —— WAMX.spec 在 PyInstaller 阶段打进 server/_internal/；
#   2. dist/wamx-server/       —— sidecar 可执行文件旁（随 .app/Contents/Resources/server 进包）。
# 同一提交重打两次：build_commit/build_id 一致（build_time 允许不同）；可手工设置
# WAMX_BUILD_COMMIT/WAMX_BUILD_TIME 覆盖（离线构建/补打场景）。
BUILD_INFO_DIR="$ROOT/work/.cache/build-info"
mkdir -p "$BUILD_INFO_DIR"
export WAMX_BUILD_PLATFORM="${WAMX_BUILD_PLATFORM:-macos-arm64}"
if [ "$WITH_MODEL" = 1 ] && [ -d "$ROOT/models/whisper-medium" ]; then
  export WAMX_BUILD_MODEL="${WAMX_BUILD_MODEL:-whisper-medium}"
elif [ "$WITH_MODEL" = 1 ]; then
  echo "缺少 whisper-medium，请先准备模型或显式使用 --no-model"
  exit 1
else
  export WAMX_BUILD_MODEL="${WAMX_BUILD_MODEL:-none}"
fi
export WAMX_BUILD_TIME="${WAMX_BUILD_TIME:-$(date -u +%Y-%m-%dT%H:%M:%SZ)}"
export WAMX_BUILD_FFMPEG="${WAMX_BUILD_FFMPEG:-$("$BUNDLE/bin/ffmpeg" -version 2>/dev/null | head -1 || true)}"
PYTHONPATH="$ROOT/backend" "$PY" -m qcmix.build_info --write "$BUILD_INFO_DIR" >/dev/null \
  || { echo "BUILD-INFO 生成失败（包内将无法溯源，拒绝继续）"; exit 1; }
BUILD_ID="$("$PY" - "$BUILD_INFO_DIR/BUILD-INFO.json" <<'EOF'
import json, sys
print(json.load(open(sys.argv[1], encoding="utf-8"))["build_id"])
EOF
)"
echo "OK：BUILD-INFO ${BUILD_ID}（模型：$([ "$WITH_MODEL" = 1 ] && echo 随包 || echo 不含)）"

# ── [2/6] 打 sidecar（PyInstaller onedir，无控制台）────────────────────────
if [ "$SKIP_SIDECAR" = 1 ] && [ -x "$ROOT/dist/wamx-server/wamx-server" ]; then
  echo "== [2/6] 复用已有 sidecar：dist/wamx-server =="
else
  echo "== [2/6] 打 sidecar（PyInstaller onedir，约 1-2 分钟）=="
# PyInstaller 默认把缓存/config 写到 ~/Library/Application Support/pyinstaller；
# 沙箱/受限环境不可写，统一放到 /tmp（可用 PYINSTALLER_CONFIG_DIR 覆盖）。
export PYINSTALLER_CONFIG_DIR="${PYINSTALLER_CONFIG_DIR:-/tmp/pyi-config}"
mkdir -p "$PYINSTALLER_CONFIG_DIR"
  rm -rf "$ROOT/dist/wamx-server"
  WAMX_EXE_NAME=wamx-server WAMX_CONSOLE=0 "$PY" -m PyInstaller --noconfirm --clean WAMX.spec >"$LOG_DIR/wamx-sidecar-build.log" 2>&1 \
    || { echo "sidecar 构建失败，见 $LOG_DIR/wamx-sidecar-build.log"; tail -30 "$LOG_DIR/wamx-sidecar-build.log"; exit 1; }
fi
SIDECAR="$ROOT/dist/wamx-server/wamx-server"
[ -x "$SIDECAR" ] || { echo "sidecar 产物不存在：$SIDECAR"; exit 1; }
# BUILD-INFO 同时放到 sidecar 可执行文件旁（运行时优先读这里；确保 .app 里有，进而进 dmg）
cp "$BUILD_INFO_DIR/BUILD-INFO.json" "$BUILD_INFO_DIR/BUILD-INFO.txt" "$ROOT/dist/wamx-server/"
echo "OK：sidecar $(du -h "$SIDECAR" | cut -f1)"

# ── [3/6] 编壳（release）──────────────────────────────────────────────────
echo "== [3/6] 编译 Tauri 壳（release）=="
mkdir -p "$ROOT/desktop/tauri/bundle/"{server,models,tools,web}
(cd "$ROOT/desktop/tauri/src-tauri" && cargo build --locked --release >"$LOG_DIR/wamx-shell-build.log" 2>&1) \
  || { echo "壳编译失败，见 $LOG_DIR/wamx-shell-build.log"; tail -30 "$LOG_DIR/wamx-shell-build.log"; exit 1; }
SHELL_BIN="$ROOT/desktop/tauri/src-tauri/target/release/wamx-shell"
[ -x "$SHELL_BIN" ] || { echo "壳产物不存在：$SHELL_BIN"; exit 1; }
echo "OK：壳 $(du -h "$SHELL_BIN" | cut -f1)"

# ── [4/6] 组装 .app ───────────────────────────────────────────────────────
echo "== [4/6] 组装 WAMX.app =="
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$R/server" "$R/tools/ffmpeg/darwin-arm64" "$R/tools/ffmpeg/lib" "$R/tools/fonts" "$R/models"

cp "$SHELL_BIN" "$APP/Contents/MacOS/WAMX"
chmod +x "$APP/Contents/MacOS/WAMX"

rsync -a "$ROOT/dist/wamx-server/." "$R/server/"
rsync -a "$ROOT/web" "$R/"
cp "$BUNDLE/bin/ffmpeg" "$BUNDLE/bin/ffprobe" "$R/tools/ffmpeg/darwin-arm64/"
cp -R "$BUNDLE/lib/." "$R/tools/ffmpeg/lib/"
cp "$ROOT/tools/fonts.conf" "$R/tools/fonts/fonts.conf"
cp "$ROOT/design/logo/wamx-appicon.icns" "$R/AppIcon.icns" 2>/dev/null || true
if [ "$WITH_MODEL" = 1 ] && [ -d "$ROOT/models/whisper-medium" ]; then
  rsync -a "$ROOT/models/whisper-medium" "$R/models/"
fi

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>WAMX</string>
  <key>CFBundleDisplayName</key><string>WAMX</string>
  <key>CFBundleIdentifier</key><string>com.wamx.local</string>
  <key>CFBundleExecutable</key><string>WAMX</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>${VERSION}</string>
  <key>CFBundleVersion</key><string>${VERSION}</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.video</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST

# ad-hoc 签名（不公证；外部测试者首次需右键「打开」）
codesign --force --deep --sign - "$APP" >"$LOG_DIR/wamx-codesign.log" 2>&1 \
  || { echo "ad-hoc 签名失败，见 $LOG_DIR/wamx-codesign.log"; tail -10 "$LOG_DIR/wamx-codesign.log"; exit 1; }
codesign --verify --deep --strict "$APP"
echo "OK：WAMX.app 组装完成（$(du -sh "$APP" | cut -f1)）"

# ── [5/6] 冒烟：壳 → sidecar → 页面 → 退出清理；验证数据根在用户目录 ──────
echo "== [5/6] 冒烟（壳 → sidecar → 页面 → 退出清理）=="
SMOKE_PORT="$("$PY" - <<'EOF'
import socket
s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()
EOF
)"
SMOKE_DATA="$(mktemp -d /tmp/wamx-mac-smoke.XXXXXX)"
# 用 WAMX_DATA_ROOT 指到临时目录：不污染真实 ~/Library/Application Support/WAMX
WAMX_UPDATE_DISABLE=1 WAMX_SKIP_SINGLE_INSTANCE=1 \
WAMX_SHELL_SMOKE=1 WAMX_PORT="$SMOKE_PORT" WAMX_DATA_ROOT="$SMOKE_DATA" \
  "$APP/Contents/MacOS/WAMX" >"$LOG_DIR/wamx-mac-smoke.log" 2>&1 &
SMOKE_PID=$!
SMOKE_EXITED=0
for _ in $(seq 1 240); do
  if ! kill -0 "$SMOKE_PID" 2>/dev/null; then SMOKE_EXITED=1; break; fi
  sleep 0.5
done
if [ "$SMOKE_EXITED" != 1 ]; then kill -9 "$SMOKE_PID" 2>/dev/null || true; echo "冒烟超时（120s）"; exit 1; fi
set +e
wait "$SMOKE_PID"; SMOKE_CODE=$?
set -e
[ "$SMOKE_CODE" = 0 ] || { echo "冒烟失败：退出码 $SMOKE_CODE"; tail -30 "$LOG_DIR/wamx-mac-smoke.log"; exit 1; }
sleep 1
if lsof -ti:"$SMOKE_PORT" >/dev/null 2>&1; then echo "冒烟失败：端口 $SMOKE_PORT 未释放（sidecar 未清理）"; exit 1; fi
[ -f "$SMOKE_DATA/logs/shell-smoke.json" ] || { echo "冒烟失败：未生成 shell-smoke.json"; exit 1; }
"$PY" - "$SMOKE_DATA/logs/shell-smoke.json" <<'EOF'
import json, sys
d = json.load(open(sys.argv[1]))
assert d.get("page_loaded") is True, d
assert "shell=tauri" in (d.get("url") or ""), d
print("  冒烟状态：", {k: d.get(k) for k in ("glass", "material", "frame", "page_loaded")})
EOF
[ -d "$SMOKE_DATA/logs" ] || { echo "冒烟失败：数据根 logs 未生成"; exit 1; }
rm -rf "$SMOKE_DATA"
echo "OK：冒烟通过（页面加载成功、退出码 0、sidecar 清理、数据根可写）"

# ── [6/6] 输出到 dist-mac（备份旧 pywebview 包）+ 可选 dmg ────────────────
echo "== [6/6] 输出 dist-mac =="
mkdir -p "$ROOT/dist-mac"
if [ -d "$ROOT/dist-mac/WAMX.app" ] && [ ! -d "$ROOT/dist-mac/legacy-pywebview" ]; then
  echo "  备份旧 pywebview 包 → dist-mac/legacy-pywebview/"
  mkdir -p "$ROOT/dist-mac/legacy-pywebview"
  mv "$ROOT/dist-mac/WAMX.app" "$ROOT/dist-mac/legacy-pywebview/"
fi
rm -rf "$ROOT/dist-mac/WAMX.app"
cp -R "$APP" "$ROOT/dist-mac/WAMX.app"

cat > "$ROOT/dist-mac/使用说明.txt" <<'TXT'
WAMX · macOS 客户端（Apple Silicon / arm64，macOS 11+）

怎么用
  1. 双击 WAMX.app（或把 .dmg 里的 WAMX 拖进「应用程序」）。
  2. 首次打开如果提示「无法验证开发者」：右键 WAMX →「打开」（未做公证，属正常）。
  3. 数据保存在 ~/Library/Application Support/WAMX（素材库 / 成片 / 日志 / 模型缓存），
     应用内「打开文件夹」可直达；卸载重装数据不丢。

说明
  - 仅支持 Apple Silicon（M 系列）；Intel Mac 不能运行。
  - 界面与 Windows 版同一套；授权（激活码/试用）、更新检查都在客户端内。
  - 更新：有新版会提示；强制更新时需更新后才能继续使用（更新包是 .dmg，装完重开即生效）。
  - 本轮仅内部/信任环境测（未做 Developer ID 公证、仅 arm64）；对外分发前再评估公证。
TXT

if [ "$WITH_DMG" = 1 ]; then
  DMG="$ROOT/dist-mac/WAMX-${VERSION}-arm64.dmg"
  rm -f "$DMG"
  if hdiutil create -volname "WAMX" -srcfolder "$APP" -ov -format UDZO "$DMG" >"$LOG_DIR/wamx-dmg.log" 2>&1; then
    echo "OK：${DMG}（$(du -h "$DMG" | cut -f1)）"
  else
    # 沙箱/受限环境里 hdiutil 不能挂载临时卷 → 退化为 zip 分发包
    echo "WARN：dmg 生成失败（$(tail -1 "$LOG_DIR/wamx-dmg.log" 2>/dev/null)）→ 改用 zip"
    rm -f "$DMG"
    ZIP="$ROOT/dist-mac/WAMX-${VERSION}-arm64.zip"
    rm -f "$ZIP"
    (cd "$ROOT/dist-mac" && zip -qry "$(basename "$ZIP")" "WAMX.app")
    echo "OK：${ZIP}（$(du -h "$ZIP" | cut -f1)）"
    echo "   在普通终端里重跑 bash tools/build_mac_tauri.sh 可生成 .dmg（需要 hdiutil 挂载权限）"
  fi
fi

echo ""
echo "================ 构建完成 ================"
echo "WAMX.app：$ROOT/dist-mac/WAMX.app（$(du -sh "$ROOT/dist-mac/WAMX.app" | cut -f1)）"
[ "$WITH_DMG" = 1 ] && echo "dmg：$ROOT/dist-mac/WAMX-${VERSION}-arm64.dmg"
echo "版本：${VERSION}；数据根：~/Library/Application Support/WAMX；签名：ad-hoc（未公证）"
