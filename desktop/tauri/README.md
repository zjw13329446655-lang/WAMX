# WAMX Tauri v2 桌面壳（W0 Spike v4.78 → v4.79 原生透明窗口 → v4.80 无边框圆角窗口）

Windows 公测的原生窗口壳：**Rust/Tauri 负责窗口与生命周期，Python 后端以 sidecar 子进程方式运行**
（复用 `backend/qcmix`，不重写）。

```
WAMX.exe（本目录构建出的 Rust 壳）
  └─ spawn <应用根>/server/wamx-server(.exe)   ← PyInstaller onedir，设 WAMX_SIDECAR=1
        └─ uvicorn 127.0.0.1:8765（现有 FastAPI）
  └─ 轮询 /api/health → 原生窗口加载 http://127.0.0.1:8765（不开浏览器）
  └─ 退出：结束 sidecar（Unix 杀进程组 / Windows taskkill /T）
```

数据根 `<应用根>/`（`web/ tools/ models/ library/ output/ logs/`）在 app 外部，更新只替换壳 + server。

## 开发调试（macOS / Windows 都适用）

前置：Rust（rustup，Tauri 2.13 要求 **rustc ≥ 1.92**）+ Python 3.11 + 仓库 `.venv`（已在仓库根建好）。

> 本仓库的 W0 验证使用**工作区内工具链**（不装系统）：`work/.toolchain/`（Rust + cargo 镜像配置），命令：
>
> ```bash
> export RUSTUP_HOME="$PWD/work/.toolchain/rustup" CARGO_HOME="$PWD/work/.toolchain/cargo"
> export PATH="$CARGO_HOME/bin:$PATH"
> cd desktop/tauri/src-tauri && cargo build   # 依赖已缓存，增量 ~2s；target/ 约 2GB 可随时删
> ```
>
> 用系统 rustup 也可以（`rustup default stable` 后直接 cargo）；国内网络建议给 cargo 配 sparse 镜像
> （crates.io 稀疏索引单文件实测 15s+，本仓库用的是 `sparse+https://rsproxy.cn/index/`）。

```bash
cd desktop/tauri/src-tauri
cargo run            # 自动找 ../../../.venv/bin/python -m qcmix.serve（Windows 为 .venv\Scripts\python.exe）
```

自测（无 GUI 自动化）：`WAMX_SHELL_SMOKE=1 cargo run` → 页面就绪 1.5s 后自动正常退出，
配合 `work/audit/verify_desktop_shell.py` 验证「壳→sidecar→页面→关窗杀进程」。

- 可覆盖 sidecar 路径：`WAMX_SIDECAR_BIN=/path/to/wamx-server cargo run`
- 指定 Python：`WAMX_DEV_PYTHON=... cargo run`
- 指定端口：`WAMX_PORT=8799 cargo run`（默认 8765；同时传给 sidecar 的 `QCMIX_PORT`）
- 指定数据根：`WAMX_DATA_ROOT=/path cargo run`（默认：仓库根 / 安装目录 / macOS `.app` 同级）
- 壳日志：`logs/desktop-shell.log`（壳自身，v4.79 起）+ `logs/desktop-sidecar.log`（sidecar stdout/stderr）+ serve.py 自己的 `logs/wamx-*.log`
- 无边框圆角窗口（v4.80）：`decorations(false)` + `shadow(false)` + 窗口尺寸加留缝（1390×838）；页面按 `?frame=frameless`
  画圆角卡片/投影/拖拽条/窗口按钮；远程页面只放开窗口控制最小权限（`capabilities/default.json` 的 `remote.urls`）；
  `WAMX_FRAMELESS=0` 退回系统标题栏；`WAMX_SHELL_SMOKE=1` 时页面 `?probe=1` 用 setTitle 回报 IPC（日志 `IPC 探针窗口标题：…`）
- 更新提示（v0.9.0 热更新一期）：`show_update_dialog` app 命令（`tauri-plugin-dialog` 原生弹窗 + `tauri-plugin-opener` 打开下载页），
  页面 `web/static/update.js` 只在 `data-shell=tauri` 时启动静默检查；`WAMX_UPDATE_PROBE=1` 自测模式只写日志（供 `verify_update_shell.py` 三态验收）。
  方案与发版流程见 `docs/热更新一期.md`。
- 玻璃形态（v4.79，v4.83 起 Windows **Acrylic 优先**）：默认按平台施加系统材质（**Acrylic → Mica → Blur**；macOS Vibrancy），
  页面按 URL 上的 `?shell=tauri&glass=native|brand` 切「根透明 + 40% 柔化层」/「内置品牌浅底」；
  `WAMX_GLASS=brand` 强制降级、`WAMX_GLASS=native` 强制尝试（失败仍自动降级）；
  材质结果写 `logs/desktop-shell.log`，`WAMX_SHELL_SMOKE=1` 时另写 `logs/shell-smoke.json`

侧边验证（不需要 Rust）：`python work/audit/verify_desktop_shell.py`（sidecar 契约 + 若已构建壳的启停验证）。

## Windows 打包（W2）

见 `docs/打包-Tauri-Windows.md` 与 `tools/build_windows_tauri.ps1`。要点：

1. `WAMX_EXE_NAME=wamx-server WAMX_CONSOLE=0 pyinstaller WAMX.spec` 生成 `dist/wamx-server/`；
2. 组装 `desktop/tauri/bundle/{server,web,tools,models}`；
3. `tauri build`（NSIS 安装器，WebView2 bootstrapper 随包，模型随包，暂不代码签名）。

## 现状（W0）

- 已实现：单实例、窗口 1366×800 / 最小 1024×700、sidecar 启停 + 健康检查、占位加载页、
  错误页、退出清理、Windows 隐藏 sidecar 控制台（CREATE_NO_WINDOW）。
- **macOS 上 `cargo run` 已验证架构可行**（窗口 + sidecar 生命周期）。
- v4.79 已做：**原生透明窗口**（系统材质透桌面 + 品牌浅底降级）、壳日志桥接第一步（`desktop-shell.log`）、
  启动时 `show()/set_focus()` 保证前台、冒烟状态落盘（`shell-smoke.json`）。
- 未做（W1/W2）：日志目录入口、异常重启按钮、首次启动引导、Job Object（Windows 进程树兜底）、
  安装器/自动更新、托盘菜单、窗口位置记忆。
