#!/bin/bash
# WAMX · macOS 测试版构建（Apple Silicon / arm64）
# 用法：bash tools/build_mac_client.sh [--reset-library]
#   --reset-library  用当前仓库 library/ 覆盖 dist-mac/library（默认只在缺失时复制）
# 产物：dist-mac/
#   WAMX.app       客户端本体（PyInstaller onedir + BUNDLE，ad-hoc 签名）
#   web/ tools/ models/ library/ output/ logs/   数据目录（与 .app 同级，整个文件夹是一个整体）
# 说明：内测用，未做 Developer ID 签名/公证，不面向对外分发；只支持 arm64。
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"

RESET_LIB=0
[ "${1:-}" = "--reset-library" ] && RESET_LIB=1

APP="$ROOT/dist-mac-build/WAMX.app"
MACOS="$APP/Contents/MacOS"

echo "== [1/5] 检查环境 =="
if ! "$ROOT/.venv/bin/python" -c "import PyInstaller" 2>/dev/null; then
  echo "缺少 PyInstaller。请先运行："
  echo "  uv pip install --python .venv/bin/python pyinstaller"
  echo "（若 uv 缓存目录不可写，加 UV_CACHE_DIR=/tmp/uv-cache）"
  exit 1
fi
if ! "$ROOT/.venv/bin/python" -c "import webview" 2>/dev/null; then
  echo "缺少 pywebview（原生窗口）→ 安装：uv pip install --python .venv/bin/python pywebview"
  UV_CACHE_DIR="${UV_CACHE_DIR:-/tmp/uv-cache}" uv pip install --python "$ROOT/.venv/bin/python" pywebview \
    || { echo "pywebview 安装失败：可先手动执行上面的命令"; exit 1; }
fi
echo "python: $("$ROOT/.venv/bin/python" -V)"

echo "== [2/5] 准备 ffmpeg（自包含：二进制 + 依赖 dylib）=="
BUNDLE="$ROOT/tools/ffmpeg/darwin-arm64-bundle"
if [ ! -x "$BUNDLE/bin/ffmpeg" ] || [ ! -x "$BUNDLE/bin/ffprobe" ]; then
  echo "未发现 ${BUNDLE}，尝试从本机 ffmpeg 环境打包依赖（优先 conda 环境）……"
  "$ROOT/.venv/bin/python" - "$ROOT" <<'PY'
import os, shutil, subprocess, sys
from pathlib import Path
root = Path(sys.argv[1])
src = root / "tools/ffmpeg/darwin-arm64/ffmpeg"
# 本仓库 dev 环境的 ffmpeg 是 symlink（指向 conda env）；解引用后按 otool 收集依赖
real = Path(os.path.realpath(src))
if not real.is_file():
    raise SystemExit(f"找不到可用的 ffmpeg: {src}")
env_root = real.parent.parent
lib = env_root / "lib"
stage = root / "tools/ffmpeg/darwin-arm64-bundle"
if stage.exists():
    shutil.rmtree(stage)
(stage / "bin").mkdir(parents=True)
(stage / "lib").mkdir()
bins = {"ffmpeg": real, "ffprobe": env_root / "bin/ffprobe"}
seen, order = set(), []
def deps(p):
    out = subprocess.run(["otool", "-L", str(p)], capture_output=True, text=True).stdout
    for line in out.splitlines()[1:]:
        line = line.strip()
        if line:
            yield line.split(" (")[0].strip()
def visit(p):
    if p.name in seen:
        return
    seen.add(p.name); order.append(p)
    for d in deps(p):
        if d.startswith(("/usr/lib/", "/System/")):
            continue
        q = lib / os.path.basename(d)
        if q.exists():
            visit(q)
for b in bins.values():
    visit(b)
for name, p in bins.items():
    dst = stage / "bin" / name
    shutil.copy2(p, dst); dst.chmod(0o755)
for p in order:
    if p.parent == lib:
        shutil.copy2(p, stage / "lib" / p.name)
print(f"ffmpeg bundle: {len(order)} 个文件, {sum(p.stat().st_size for p in order)/1024/1024:.0f} MB")
PY
fi
# 注意：set -o pipefail 下 ffmpeg | grep -q 会因 SIGPIPE 误判失败，先抓输出再判断
FF_FILTERS="$("$BUNDLE/bin/ffmpeg" -hide_banner -filters 2>/dev/null || true)"
grep -qE "subtitles" <<<"$FF_FILTERS" \
  || { echo "错误：ffmpeg 缺少 subtitles/libass，字幕功能不可用"; exit 1; }

echo "== [3/5] PyInstaller 构建 .app =="
export PYINSTALLER_CONFIG_DIR="${PYINSTALLER_CONFIG_DIR:-/tmp/pyi-config}"
OUT="$ROOT/dist-mac-build"
rm -rf "$OUT" "$ROOT/work/.cache/pyinstaller-mac"
"$ROOT/.venv/bin/python" -m PyInstaller --noconfirm --clean \
  --distpath "$OUT" --workpath "$ROOT/work/.cache/pyinstaller-mac" \
  "$ROOT/WAMX-mac.spec" > /tmp/wamx-mac-build.log 2>&1 || { tail -20 /tmp/wamx-mac-build.log; exit 1; }
echo "构建日志：/tmp/wamx-mac-build.log"
rm -rf "$OUT/WAMX"   # BUNDLE 已包含同一份运行库，删掉 onedir 副本省 264MB

echo "== [4/5] 组装数据目录（.app 同级）=="
mkdir -p "$ROOT/dist-mac-build/tools/ffmpeg/darwin-arm64" "$ROOT/dist-mac-build/tools/ffmpeg/lib" \
         "$ROOT/dist-mac-build/models" "$ROOT/dist-mac-build/output" "$ROOT/dist-mac-build/logs"
rsync -a --delete "$ROOT/web" "$ROOT/dist-mac-build/"
cp "$BUNDLE/bin/ffmpeg" "$ROOT/dist-mac-build/tools/ffmpeg/darwin-arm64/ffmpeg"
cp "$BUNDLE/bin/ffprobe" "$ROOT/dist-mac-build/tools/ffmpeg/darwin-arm64/ffprobe"
cp -R "$BUNDLE/lib/." "$ROOT/dist-mac-build/tools/ffmpeg/lib/"
chmod +x "$ROOT/dist-mac-build/tools/ffmpeg/darwin-arm64/ffmpeg" "$ROOT/dist-mac-build/tools/ffmpeg/darwin-arm64/ffprobe"
rsync -a --delete "$ROOT/tools/fonts" "$ROOT/dist-mac-build/tools/"
rsync -a "$ROOT/models/whisper-medium" "$ROOT/dist-mac-build/models/"

if [ "$RESET_LIB" = "1" ] || [ ! -f "$ROOT/dist-mac-build/library/library.db" ]; then
  rm -rf "$ROOT/dist-mac-build/library"
  mkdir -p "$ROOT/dist-mac-build/library"
  rsync -a "$ROOT/library/" "$ROOT/dist-mac-build/library/"
  echo "library 已复制（当前库拷贝；改动不影响原库）"
else
  echo "保留现有 dist-mac/library（加 --reset-library 可重置）"
fi
cat > "$ROOT/dist-mac-build/使用说明.txt" <<'TXT'
WAMX Mac 测试版（v4.68，Apple Silicon / arm64）
================================================

【怎么启动】
1. 先退出正在运行的开发版/其他 WAMX 实例（8765 被占用时会提示「WAMX 已在运行」）。
2. 双击 WAMX.app（第一次若提示无法验证开发者：右键 → 打开）。
3. 会自动打开浏览器 http://127.0.0.1:8765 ；同时弹出一个终端窗口（运行日志），
   直接弹出 WAMX 原生窗口（WKWebView，不跳浏览器）；关窗口或 Cmd+Q 退出。
  再次双击已运行的 app = 提示已在运行（请在 Dock 切换窗口）。

【目录说明】（整个文件夹是一个整体，不要只拷 WAMX.app）
  WAMX.app        客户端本体
  web/            前端页面
  tools/ffmpeg/   自带 ffmpeg 9.1（含 libass 字幕烧录）
  models/         whisper-medium 模型（约 1.4GB，生成字幕用）
  library/        测试库（当前是仓库库的拷贝，改动不影响原库）
  output/         出片目录
  logs/           运行日志（wamx-YYYYMMDD.log）

【怎么退出】
  关闭窗口 / Cmd+Q；万一异常关不掉，双击「退出 WAMX.command」强制结束。
  浏览器调试：手动打开 http://127.0.0.1:8765；WAMX_BROWSER=1 可强制浏览器模式。

【已知限制】
- 仅本机内测：未做 Developer ID 签名/公证，发给别人可能被 Gatekeeper 拦截。
- 只支持 Apple Silicon（arm64）Mac。
- 自带模型，文件夹约 1.9GB。
- 端口被占用时：QCMIX_PORT=8766 ./WAMX.app/Contents/MacOS/WAMX
- 重置库：删除 library/ 后重启（自建空库），或 --reset-library 重新构建。
TXT
cat > "$ROOT/dist-mac-build/退出 WAMX.command" <<'CMD'
#!/bin/bash
if pgrep -f "WAMX.app/Contents/MacOS/WAMX" >/dev/null 2>&1; then
  pkill -TERM -f "WAMX.app/Contents/MacOS/WAMX" 2>/dev/null
  sleep 1
  echo "WAMX 已退出。"
else
  echo "WAMX 未在运行。"
fi
CMD
chmod +x "$ROOT/dist-mac-build/退出 WAMX.command"

echo "== [4.5/5] 替换发布目录 =="
# Finder 打开着 dist-mac 时会不断重建 .DS_Store，导致 rm -rf 失败；重试几次
pkill -TERM -f "WAMX.app/Contents/MacOS/WAMX" 2>/dev/null || true
for i in 1 2 3 4 5; do
  rm -rf "$ROOT/dist-mac" 2>/dev/null && break
  sleep 0.5
done
rm -rf "$ROOT/dist-mac" 2>/dev/null || true
mv "$ROOT/dist-mac-build" "$ROOT/dist-mac"
APP="$ROOT/dist-mac/WAMX.app"
MACOS="$APP/Contents/MacOS"

echo "== [5/5] 签名（ad-hoc）=="
codesign --force --sign - "$APP" >/dev/null 2>&1 || true
codesign --verify --deep --strict "$APP" >/dev/null 2>&1 && echo "签名校验通过（ad-hoc）" || echo "签名校验未通过（本机可运行；对外分发需 Developer ID + 公证）"

echo
echo "完成：$APP"
echo "启动：open \"$APP\"   （默认 http://127.0.0.1:8765；端口被占用时设置 QCMIX_PORT）"
