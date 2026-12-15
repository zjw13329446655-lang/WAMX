# WAMX · macOS 客户端打包（Tauri，v0.9.5）

> 本文记录旧版流程。0.9.7 起请使用[双端构建、验收与发布](双端发布.md)。

> 产物：`dist-mac/WAMX.app` + `dist-mac/WAMX-<版本>-arm64.dmg`
> 平台：**仅 Apple Silicon（arm64）**，macOS 11+；**ad-hoc 签名、不公证**（内部/信任环境分发，外部测试者首次需右键「打开」）。
> 更新：走同一套热更新（单 manifest 多平台），Mac 客户端按平台挑 **dmg**；旧 manifest（无 platform）不会去打开 Windows `.exe`（2026-12-14，verify_update_shell 24/24）。
> 旧 pywebview 方案（`docs/打包-macOS-测试版.md`）已停用，仅作历史参考。

## 1. 结构（为什么数据不在 .app 里）

```
dist-mac/WAMX.app/
  Contents/
    Info.plist                  # CFBundleIdentifier=com.wamx.local、版本与 backend/qcmix/version.py 一致
    MacOS/WAMX                  # Tauri 壳（Rust）
    Resources/
      server/wamx-server        # Python sidecar（PyInstaller onedir）
      web/                      # 前端（只读）
      tools/ffmpeg/darwin-arm64 # 自带 ffmpeg/ffprobe + lib/ 依赖 dylib
      tools/fonts/              # libass 字体配置
      models/whisper-medium     # ASR 模型（构建默认随包；--no-model 可跳过）
      AppIcon.icns

~/Library/Application Support/WAMX/    # 数据根（可写、卸载重装不丢）
  library/    # 素材库数据库、缩略图、备份、ASR 缓存
  output/     # 成片
  logs/       # 运行日志（wamx-*.log、desktop-shell.log、desktop-sidecar.log）
```

- 壳启动时计算：**资源根** = `.app/Contents/Resources`，**数据根** = `~/Library/Application Support/WAMX`；
  传给 sidecar 的环境变量：`QCMIX_PROJECT_ROOT=<资源根>`、`QCMIX_DATA_ROOT=<数据根>`。
- 后端（`backend/qcmix/utils.py`）用 `DATA_ROOT` 区分可写数据（library/output/logs）与只读资源（web/tools/models）。
- 排障覆盖：`WAMX_DATA_ROOT`、`WAMX_RESOURCE_ROOT`（壳/后端都认）；壳日志会打印「数据根 …；资源根 …」。

## 2. 构建

```bash
bash tools/build_mac_tauri.sh                 # 完整（模型随包 + dmg）
bash tools/build_mac_tauri.sh --no-model      # 快速（不含模型，约 430MB）
bash tools/build_mac_tauri.sh --no-dmg        # 不生成 dmg
bash tools/build_mac_tauri.sh --skip-sidecar  # 复用 dist/wamx-server（改壳/前端时省时间）
```

脚本步骤：
1. 前置检查（`.venv` + PyInstaller、`tools/ffmpeg/darwin-arm64-bundle`、`work/.toolchain` cargo）；
2. PyInstaller 打 sidecar（`WAMX_EXE_NAME=wamx-server WAMX_CONSOLE=0`，缓存目录 `PYINSTALLER_CONFIG_DIR=/tmp/pyi-config`）；
3. `cargo build --release` 编壳；
4. 组装 `.app`（资源复制 + Info.plist）+ `codesign --force --deep --sign -`（ad-hoc）；
5. 冒烟：`WAMX_SHELL_SMOKE=1 WAMX_DATA_ROOT=<临时目录> WAMX_PORT=<空闲端口>` → 页面加载、退出码 0、sidecar 清理、数据根可写；
6. 输出 `dist-mac/WAMX.app`（旧包备份到 `dist-mac/legacy-pywebview/`）+ 可选 `.dmg`。

> 沙箱/受限环境注意：PyInstaller 默认写 `~/Library/Application Support/pyinstaller` 会被拒，脚本已设 `PYINSTALLER_CONFIG_DIR=/tmp/pyi-config`。
> `.sh` 里 `$VAR` 后不要紧跟中文/全角标点（会被 bash 当变量名的一部分，`set -u` 下报 unbound），统一写 `${VAR}`。

## 3. 验收

```bash
.venv/bin/python work/audit/verify_mac_tauri.py      # .app 结构/版本/资源/签名/冒烟/数据隔离（31/31）
.venv/bin/python work/audit/verify_desktop_shell.py  # 壳契约 42/42（含 W1：崩溃恢复/窗口记忆/菜单）
.venv/bin/python work/audit/verify_onboarding.py     # 首启引导 11/11
.venv/bin/python work/audit/verify_update_shell.py   # 更新三态 + 平台适配 24/24（Mac 挑 .dmg）
# 动了壳/后端 → 标准档全量回归（bash work/audit/run_regression_v095.sh）
```

真机人工确认（本机双击）：
1. 双击 `dist-mac/WAMX.app` → 原生窗口（满窗卡片、无系统标题栏、Mac 红黄绿、vibrancy 玻璃）；
2. 首次启动数据根生成 `~/Library/Application Support/WAMX/{library,output,logs}`；
3. 授权（试用/激活）、更新检查、四页/抽屉功能正常；
4. 关窗退出、Dock 图标、Cmd+Q。

## 4. 已知限制 / 风险

- **仅 arm64**：Intel Mac 不能运行；不做 universal。
- **不公证**：外部用户首次右键「打开」；企业环境可能被拦。本轮 Mac 仅内部/信任环境（产品 2026-12-14 拍板）。
- **dmg 在 AI 沙箱里生成不了**（hdiutil 需要挂载临时卷）：`bash tools/build_mac_tauri.sh` 在沙箱里会退化为 zip；
  在普通终端跑，或对 hdiutil 单独申请更高权限。当前已出的 `dist-mac/WAMX-0.9.5-arm64.dmg`（1.60GB，含模型）。
- **沙箱内无法写 `~/Library`**：本机开发沙箱里跑 `.app` 时数据根会被拒（壳日志 `Operation not permitted`），
  用 `WAMX_DATA_ROOT=/tmp/...` 验证；真实用户双击不受影响。
- macOS 窗口材质是 **vibrancy**（不是 Windows 的 Acrylic/Mica）；观感需单独确认。
- 更新弹窗在正式 `.app` 里可正常显示（裸二进制不行，属调试环境限制）；Mac 更新检查随 Tauri 覆盖（stable 通道）。
- 更新包**含模型**（1.6GB）：模型不随程序更新（更新只换 .app），首次安装包才带模型。
- sidecar 生命周期与 Windows 一致：关窗 exit(0) → 杀进程组；异常退出处理见 W1（异常重启/首启引导）。
