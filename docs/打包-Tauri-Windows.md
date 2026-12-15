# WAMX · Tauri 壳 Windows 打包（W0 → W2 预置，2026-12-11）

> 本文记录旧版流程。0.9.7 起请使用[双端构建、验收与发布](双端发布.md)。

> 基线：源码 **v4.78**（壳 W0 代码 + sidecar 模式）、tokens v9.1、DESIGN v4.77（本轮无 UI 改动）。
> 目标形态：**Tauri v2 原生窗口 + Python sidecar**，无浏览器、无控制台黑框；模型随包、数据在 app 外。
> 相关：交接 `docs/交接-新会话-2026-12-11-Tauri公测路线.md`；壳工程 `desktop/tauri/`；报告 `work/audit/v4.78-tauri-w0-report.md`。

> 2026-12-13：应用版本升到 **0.9.2**（强制更新 + Margin 激活码/试用期，见 `docs/热更新一期.md`、`docs/授权-Margin-接入.md`）；Windows 构建机新手指引 = `docs/Windows-构建机-上手指南.md`（check-env.ps1 + build.ps1 三步走）。
>
> 2026-12-14（0.9.5 追加）：**启动失败自助排查**——错误页带「现象 + 指引 + sidecar 日志尾部」，按钮（重启应用/打开日志文件夹/换端口重试/关闭应用），并落 `logs/error-report.json`；
> sidecar 启动失败时不再干等 30 秒；壳日志全量落 `logs/desktop-shell.log`（Windows GUI 无控制台）；Windows 默认 Selector 事件循环（`WAMX_LOOP=proactor` 可回退）。
> 排查手册见 **`docs/排障-启动失败与日志.md`**。

## 1. 目标产物与目录布局

```
WAMX_0.1.0_x64-setup.exe（NSIS，安装到 %LOCALAPPDATA%\Programs\WAMX）
└─ <安装目录>/
   ├─ WAMX.exe                 # Tauri 壳（Rust）
   ├─ server/                  # PyInstaller onedir sidecar（wamx-server.exe + _internal/）
   ├─ web/                     # 前端（index.html + static/）
   ├─ tools/                   # Windows 静态 ffmpeg/ffprobe（含 libass）+ fonts
   ├─ models/whisper-medium/   # ASR 模型（int8，随包）
   ├─ library/                 # 用户数据（首次启动创建，不随包）
   ├─ output/                  # 成片目录（首次启动创建）
   └─ logs/                    # 运行日志
```

- **数据在 app 外**：更新只替换 `WAMX.exe` + `server/` + `web/`，模型/工具/库不动。
- sidecar 由壳以子进程启动，环境变量 `WAMX_SIDECAR=1`（只跑 HTTP 服务，不开浏览器/内置窗口）。
- 数据根由壳显式传 `QCMIX_PROJECT_ROOT=<安装目录>`（`utils.PROJECT_ROOT` 优先读取它），
  因为 sidecar 在 `server/` 子目录里，exe 同级不是数据根。

## 2. 前置（构建机）

| 依赖 | 要求 | 说明 |
|---|---|---|
| Windows | 10/11 x64 | 真机或 `windows-latest` CI |
| Python | 3.11 x64 | 构建 sidecar（PyInstaller） |
| Rust | **≥ 1.92**（rustup stable） | Tauri 2.13 的 MSRV；`rustup default stable` |
| VS Build Tools | C++ 工作负载 + Windows SDK | Tauri Windows 编译必需 |
| Node | 18+（可选） | 仅用于 `npx @tauri-apps/cli`；也可 `cargo install tauri-cli --version "^2.13"` |
| NSIS | 首次打包 Tauri CLI 自动下载 | 离线 CI 可预装 NSIS 3 并加 PATH |
| ffmpeg | `tools/ffmpeg/win-amd64/ffmpeg.exe` + `ffprobe.exe` | 静态构建、带 libass；可跑 `tools/fetch_ffmpeg_win.ps1` |
| 模型 | `models/whisper-medium`（约 1.4GB） | 随包；缺失时构建仍成功但字幕/ASR 不可用 |

> WebView2：Win11 自带；Win10 由安装器内置 bootstrapper（`embedBootstrapper`，约 +1.8MB，安装时需联网）；
> 完全离线场景改用 `offlineInstaller`（约 +127MB）或 `fixedRuntime`。

## 3. 构建步骤

在仓库根目录（PowerShell）：

```powershell
# 一键：sidecar → bundle 资源 → tauri build（NSIS）
powershell -ExecutionPolicy Bypass -File tools\build_windows_tauri.ps1

# 复用上次 sidecar，只重打壳
powershell -ExecutionPolicy Bypass -File tools\build_windows_tauri.ps1 -SkipPyInstaller
```

脚本内部等价于：

1. **sidecar**（PyInstaller onedir，无控制台）：
   ```powershell
   $env:WAMX_EXE_NAME="wamx-server"; $env:WAMX_CONSOLE="0"
   pyinstaller --noconfirm --clean WAMX.spec
   # 产物：dist\wamx-server\wamx-server.exe（+ _internal\）
   ```
2. **组装包资源**（`tauri.conf.json` 的 `bundle.resources` 映射的暂存目录）：
   `desktop/tauri/bundle/{server,web,tools,models}`；
3. **构建壳 + 安装器**：
   ```
   cd desktop\tauri
   npx --yes @tauri-apps/cli@2 build        # 或：tauri build
   ```
   产物：`desktop/tauri/src-tauri/target/release/bundle/nsis/WAMX_0.1.0_x64-setup.exe`。

当前 Windows 自动构建使用 [windows-build.yml](../.github/workflows/windows-build.yml)。

## 4. 首次启动验收清单（W0/W2）

1. 安装：SmartScreen「未知发布者」提示（**未做代码签名，已知取舍**）→ 仍要装；安装目录在用户可写路径；
2. 首次启动：`server\wamx-server.exe` 起来（任务管理器可见，**无黑框**）；`/api/health` 200；
3. 窗口：1366×800、最小 1024×700、标题 WAMX、图标正确；页面加载后**没有浏览器地址栏**；
4. 数据：`library\`、`output\`、`logs\` 自动创建；旧库（若有）迁移 + 自动备份；
5. 退出：关窗后任务管理器无 `wamx-server.exe`、无 `ffmpeg.exe` 残留；端口 8765 释放；
6. 二次启动：不出现第二份 sidecar，已有窗口前置；
7. 断网：主流程可用（不联网）；WebView2 bootstrapper 首次安装除外；
8. 卸载：NSIS 卸载清理程序目录；用户数据目录（library/output）按需保留（W2 决定是否询问）。

## 5. 原生透明窗口 / 玻璃（v4.79 · 真机重点）

- 壳建窗口时 `transparent(true)`，随后按平台逐级施加系统材质（v4.83 起 **Acrylic 优先**）：**`apply_acrylic`（模糊窗后桌面，才是「毛玻璃」）
  → `apply_mica`（近不透明淡色面，兜底）→ 兜底 `apply_blur`**；全部不可用（老系统 / 系统设置里关掉「透明效果」/ 注册表
  `EnableTransparency=0`）时自动降级为**内置品牌浅底**（页面 `data-glass="brand"`），不会出现「透明但没磨砂」。
- 页面契约：壳导航到 `http://127.0.0.1:<port>/?shell=tauri&glass=native|brand`，页面在样式表之前落 `data-shell`/`data-glass`；
  `native` = 根透明 + 柔化层 `.glass-wash`（v4.83：浅 22% / 深 30%，压住壁纸杂色），`brand` = 页面根铺品牌浅底。
- 排障开关：`WAMX_GLASS=brand` 强制降级（不发材质）、`WAMX_GLASS=native` 强制尝试（失败仍自动降级）。
- 壳日志：`logs/desktop-shell.log`（壳自身日志，窗口模式看不到控制台）；冒烟状态 `logs/shell-smoke.json`
  （`glass` / `material` / `url` / `page_loaded`，给 `verify_desktop_shell.py` 断言）。
- **真机验收清单（v4.79 新增）**：
  1. Win11：窗口内留缝 / 内容纸后面应看到**磨砂的桌面壁纸**（Mica），拖动窗口时壁纸变化；任务管理器进程正常；
  2. Win10：同样应透出磨砂壁纸（Acrylic）；**重点测拖动 / 缩放窗口与滚动是否卡顿**（Acrylic 已知性能风险），
     卡顿可接受则保留，否则在设置「减少透明」下用实底，或后续只在 Win11 开原生材质；
  3. 系统「设置 → 个性化 → 颜色 → 透明效果」关掉后重启应用：应降级为品牌浅底（`logs/desktop-shell.log` 里
     `material=（无，走内置品牌浅底）`），界面不崩、不黑屏；
  4. 浅色 / 深色主题 × 四页：纸面文字可读、抽屉 / 弹窗仍不透明、无白底闪一下；
  5. 亮色壁纸（浅色图片）与花哨壁纸各试一次：文字可读；不可读时切「减少透明」。

## 6. 无边框圆角窗口（v4.80 · 真机重点）

- 壳建窗口时 `decorations(false)` + `shadow(false)`，窗口按留缝加大（1390×838，最小 1048×738）；页面 `?frame=frameless` 下把
  窗口画成「透明留缝 + 圆角 30 卡片 + CSS 投影」，顶部 26px 是拖拽条 + 自绘窗口按钮。
- 远程页面（`http://127.0.0.1`）通过 `withGlobalTauri` + `capabilities/default.json` 的 `remote.urls` 只放开窗口控制最小集：
  `minimize / toggle-maximize / is-maximized / close / start-dragging / set-title / internal-toggle-maximize`。
- 窗口形态（v4.82）：满窗卡片——窗口尺寸 = 内容 1366×800（最小 1024×700），无留缝；`#app` 铺满 + 保留 30 圆角 + 描边（四角透桌面）；卡片内 32px 标题带（拖拽 + WAMX + 窗口按钮，Mac 红黄绿左上 / Windows 玻璃三枚右上）。真机需复测：拖动 / 按钮 / 最大化 / Aero Snap / 缩放边 / 高 DPI。
- 构建 kit（v0.9.2 强制更新 + Margin 授权）：`dist-kit/WAMX-tauri-windows-kit-2026-12-13-v0.9.2.zip`；构建机解压覆盖到纯英文目录（**不要删 `.wamx-cache`**），先跑 `check-env.ps1` 再跑 `build.ps1`。旧 kit 不含 v0.9.1 改动。
- 材质明暗（v4.81 / v4.83 扩展）：Mica 与 **Acrylic** 都跟**应用主题**（页面经 IPC `set_material_theme` 同步），不跟系统；系统深浅只决定应用默认主题。
- 材质对比开关（v4.81，v4.83 默认改 Acrylic）：`set WAMX_MATERIAL=acrylic`（**v4.83 默认**，模糊窗后桌面，观感最「透」；Win10 可能卡）/ `=mica`（近不透明淡色面）/ `=acrylic`（模糊窗后内容，观感更「透」，Win10 可能卡）/ `=blur`（最轻）。
  **注意**：Mica 是近不透明的淡色面（浅色主题≈浅灰），看不到桌面；要真「透」用 Acrylic。切主题时只有 mica 会被重设明暗。
- 排障：`WAMX_FRAMELESS=0` 退回系统标题栏（拖动/按钮异常时先这样确认是否 frameless 引起）；壳日志 `logs/desktop-shell.log` 会写
  `窗口形态 frameless（…）` 或 `系统标题栏`；冒烟状态 `logs/shell-smoke.json` 有 `frame` 字段。
- **真机验收清单（v4.80 新增，Windows 必测）**：
  1. 双击启动：窗口是**圆角悬浮卡片**、四角与边缘透出桌面；无系统标题栏、无直角外框；
  2. **拖动**：按住顶部 26px 条能拖窗口；**双击顶部条**能最大化/还原；
  3. **三枚按钮**：右上方（—/□/✕）最小化 / 最大化 / 关闭都生效，关闭后 sidecar 无残留；最大化后图标变「还原」；
  4. **缩放边**：窗口四边/四角能拖拽改大小（frameless 下由 tao 的 hit-test 实现）；最小 1048×738 生效；
  5. **Aero Snap**：拖到屏幕边缘/顶边，吸附与最大化行为正常（不平移错位、不盖住任务栏）；
  6. **高 DPI**：125%/150% 缩放下留缝与圆角比例正常、按钮可点；
  7. **减少透明**：设置打开后窗口变实底贴满（无留缝圆角）；系统「减少透明」同效；
  8. **Mica/Acrylic 与最大化**：最大化后背景是否仍透（当前最大化会切实底按钮带，属预期）。

## 7. 已知事项 / 后续（W1+）

- **进程树兜底**：当前壳用 `taskkill /T /F`（Windows）/ 进程组 SIGTERM→SIGKILL（macOS）结束 sidecar；
  W1 计划换 `tauri-plugin-shell` 的 `set_process_group(true)`（Windows Job Object 语义更稳），
  并处理「出片中强退」时 ffmpeg 子进程的回收。
- **日志桥接（0.9.5 完成）**：壳日志（含 sidecar 启动/退出码/健康检查过程）→ `logs/desktop-shell.log`；
  sidecar stdout/stderr → `logs/desktop-sidecar.log`（含实际事件循环）；后端日志 → `logs/wamx-*.log`；
  错误页诊断 → `logs/error-report.json`。错误页有「打开日志文件夹」按钮。
- **异常恢复（0.9.5 完成）**：sidecar 异常退出 → 错误页（带日志尾部/指引）+「重启应用」；
  启动期 sidecar 退出会立刻给结论（端口被占 exit=2 不再等 30 秒）。细节见 `docs/排障-启动失败与日志.md`。
- **安装器/更新**：W3 接对象存储 manifest + minisign 校验（不签名仍必须校验更新包）。
- **代码签名**：暂不做（接受 SmartScreen 警告）；公测后评估 OV/EV。
- **macOS**：本壳在 macOS 上可用 `cargo run` 跑通（W0 验证）；**v4.79 已实现 macOS Vibrancy 透明窗口**，
  但正式 Mac 客户端当前仍走 pywebview（见 `docs/打包-macOS-测试版.md`）；是否迁 Tauri 待产品拍板。
