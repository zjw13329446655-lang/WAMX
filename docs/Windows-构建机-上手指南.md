# WAMX · Windows 构建机上手指南（2026-12-14 · kit v0.9.5）

> **一句话**：这台 Windows 机本轮只出一件事——用 **kit v0.9.5** 重打 **0.9.5 公测首版安装包**（含 W1 五项 + Windows Job Object + Mac 平台更新适配的源码）。
> **注意**：W1 的 Windows Job Object 代码从未在 Windows 上编译过，这是本轮构建最可能踩的坑（见 §4）。
> 不需要装 Git、不需要改代码、不需要提前装 VS/Rust/Python/Node/NSIS：**kit 里的 `build.ps1` 会自动安装**。

## 0. 准备清单

| 项 | 要求 |
|---|---|
| 系统 | Windows 10/11 x64 |
| 硬件 | 建议 4 核 8GB+；C 盘剩余 **≥6GB**（VS + Windows SDK 必须放 C 盘）；kit 所在盘剩余 **≥15GB** |
| 权限 | **管理员** PowerShell（开始菜单右键 →「终端(管理员)」） |
| 路径 | 解压到**纯英文路径**（如 `D:\WAMX-tauri-windows-kit`），不要放桌面/中文/OneDrive 同步目录 |
| 网络 | 首次构建需要访问：`rsproxy.cn`、`pypi.tuna.tsinghua.edu.cn`、`gyan.dev`、`python.org`、`aka.ms`；公司网/代理需放行 |
| 不需要 | Git、VS、Rust、Python、Node、NSIS、WebView2（kit 自带离线包，build.ps1 自动处理） |

## 1. 三步走

### 第 1 步：解压 kit

把 `WAMX-tauri-windows-kit-2026-12-14-v0.9.5.zip` 解压到上面的纯英文路径（建议覆盖上次的 `H:\WAMX-tauri-windows-kit`，保留 `.wamx-cache`）。

- zip **根目录就是 `WAMX-tauri-windows-kit`**，解压后目录结构直接是 `D:\WAMX-tauri-windows-kit\build.ps1`。
- 如果机器上**已有旧 kit 目录**：解压时选「替换/覆盖」到**同一个目录**，**不要删整个目录**——`.wamx-cache\`（Rust/VS 缓存）不在 zip 里，覆盖会保留，之后重打只要 3–6 分钟。
- 若是**新机器**：没有旧目录，直接解压即可。
- 解压后建议先在 Defender 里把 kit 目录加排除（`Add-MpPreference -ExclusionPath <kit目录>`，build.ps1 也会尝试）。

### 第 2 步：环境自检（只读，1–2 分钟，推荐先做）

```powershell
cd D:\WAMX-tauri-windows-kit
powershell -ExecutionPolicy Bypass -File .\check-env.ps1
```

- 脚本**只检查、不安装**：打印 `PASS / FAIL / WARN / INFO`，并写 `env-report.txt`。
- **把 `env-report.txt`（连同屏幕输出）发回**——我先判断这台机器缺什么、要不要先处理。
- `FAIL` 项：不是管理员 / C 盘空间不足 / kit 解压不完整 → 先处理再构建。
- `WARN` 项（多为网络慢/未装某工具）：可以继续跑 build.ps1（脚本会自动装/重试）。

### 第 3 步：首次完整构建（约 40–70 分钟，主要花在 VS Build Tools）

```powershell
cd D:\WAMX-tauri-windows-kit
powershell -ExecutionPolicy Bypass -File build.ps1
```

⚠️ 新机**不要带 `-SkipPrereq`**（它只是跳过安装、不兜底，无缓存时会直接在 `[2/9]` 报 Rust 安装失败）。
构建期间不要关窗口、不要让机器睡眠。

**成功口径**：

- 产物：`out\WAMX_0.9.5_x64-setup.exe`（安装器）+ `out\wamx-program-0.9.5.zip`（**应用内自更新包**，约 30–40MB）+ `out\portable\WAMX.exe` + `out\BUILD-INFO.txt`
- `build-log.txt` 末尾出现类似：`冒烟通过：页面加载成功、退出码 0、sidecar 已清理`
- 失败也没关系：**把 `build-log.txt` 发回**，里面每一步都有明确原因。

## 2. 0.9.5 真机验收清单（出包后）

便携版（`out\portable\WAMX.exe`）与安装版各跑一次：

- [ ] 窗口：原生窗口、1366×800 圆角卡片、**无外圈底**、32px 标题带（WAMX 小字 + 三枚按钮）
- [ ] 交互：拖动标题带、双击最大化/还原、三枚按钮、四边四角缩放、Aero Snap、高 DPI 125%/150%
- [ ] 材质：设置里「减少透明」**关**、系统「透明效果」**开**；默认 `material=acrylic`（看 `out\portable\logs\desktop-shell.log`）；用 `WAMX_MATERIAL=mica` 再起一次对比
- [ ] 更新三态（本地文件模拟，**不需要 COS 密钥**；物料在 kit 的 `dist-release\test-manifests\`）：
  ```powershell
  # 把 01-update-mandatory\manifest.json + .minisig 拷到 D:\wamx-update\
  $env:WAMX_UPDATE_URL="file:///D:/wamx-update/manifest.json"
  $env:WAMX_UPDATE_SIG_URL="file:///D:/wamx-update/manifest.json.minisig"
  .\out\portable\WAMX.exe
  ```
  - **01-update-mandatory**（0.9.6，强制）：弹原生窗 + **全屏阻塞层**（主界面不可操作、无关闭、无「稍后」，只有「去下载」）；
  - **02-uptodate**（= 0.9.5）：不弹、不阻塞；
  - **03-update-optional**（0.9.6，可选）：弹窗带「稍后」，无阻塞层；
  - 删掉文件/断网：不弹也不阻塞。
  - 切换测试状态：删 `out\portable\library\.update-check.json`（6h 缓存）或启动加 `?update=1`。
  - 排障：设 `$env:WAMX_UPDATE_PROBE="1"` 只写日志不弹窗。
- [ ] W1 五项（本轮新增）：
  - 首启引导：首次启动出现「欢迎使用 WAMX」浮层，点「开始使用」关闭，再次启动不再出现；
  - 窗口记忆：拖动窗口到别处 → 关窗 → 重开，位置/尺寸保持（最大化状态也保持）；
  - 异常退出：任务管理器强杀 `wamx-server.exe` → 界面出现错误页 +「重启」按钮，点击可恢复；
  - Job Object：关窗后任务管理器无 `WAMX.exe` / `wamx-server.exe` 残留（这轮重点）。
- [ ] 安装器：双击 `out\WAMX_0.9.5_x64-setup.exe` 安装 → 启动 → 关窗后任务管理器无 `WAMX.exe` / `wamx-server.exe` → 卸载（程序目录清空、`library\output` 保留）
- [ ] 回传：截图（浅/深窗口、更新弹窗）+ `out\portable\logs\wamx-*.log` + `logs\desktop-shell.log`

## 3. 之后重打 0.9.6 更新包（约 3–6 分钟）

```powershell
# 把新的 kit v0.9.6 解压覆盖同一目录（保留 .wamx-cache），然后：
cd D:\WAMX-tauri-windows-kit
powershell -ExecutionPolicy Bypass -File build.ps1 -SkipPrereq
```

- 公测包默认**不带模型**（约 200MB）；要带模型用 `-WithModel`（需要 `models\whisper-medium`，整包约 1.2–1.5GB，首次启动更慢）。
- 产物同样回传：`out\WAMX_0.9.6_x64-setup.exe` + `build-log.txt`。

## 4. 常见失败与处理

| 现象 | 处理 |
|---|---|
| `check-env.ps1` 报「意外的标记」/中文乱码 | 旧包的 `check-env.ps1` 没有 UTF-8 BOM，Windows PowerShell 5.1 会把中文按 ANSI 解析而报错。用最新 kit（已修）或**直接跳过自检跑 `build.ps1`**（build.ps1 本身带 BOM，`[0/9]` 前置检查覆盖管理员/磁盘/网络/离线依赖） |
| `[0/9]` 提示请用管理员 PowerShell | 开始菜单右键 →「终端(管理员)」重开 |
| `[1/9]` Python 安装失败 | 手动装 [Python 3.11 x64](https://www.python.org/downloads/)（勾 Add python.exe to PATH）后重跑 |
| `[2/9]` Rust 安装失败 | 多为网络；换网络/热点后重跑（不带 `-SkipPrereq`，会重试镜像与官网） |
| `[3/9]` VS Build Tools 失败 | 手动装 [Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/) 勾「使用 C++ 的桌面开发」；或看 `%TEMP%\dd_bootstrapper_*.log` 后发回 |
| `[8/9]` Tauri 编译报错 | **W1 的 Windows Job Object 代码是本轮首次进包**，若 Rust 编译报错把 `build-log.txt` 发回（带报错行号），立刻修 |
| `[9/9]` 文件被占用 | 先手动退出旧 `WAMX.exe`/便携版（脚本也会尝试自动结束） |
| 杀软隔离 NSIS/PyInstaller 文件 | Defender 排除 kit 目录 → 重新解压 → 重跑 |
| ffmpeg 下载失败 | 手动下载静态版（含 libass），放 `tools\ffmpeg\win-amd64\ffmpeg.exe` + `ffprobe.exe` 后重跑 |

## 5. 回传清单（一份不落最好）

1. `build-log.txt`（**最重要**，成功/失败都发）
2. `env-report.txt`（跑了自检就发）
3. `out\WAMX_0.9.5_x64-setup.exe` + **`out\wamx-program-0.9.5.zip`**（应用内自更新用；没有它客户端只能打开下载页）
4. `out\BUILD-INFO.txt`
4. `out\portable\logs\wamx-*.log`、`out\portable\logs\desktop-shell.log`
5. 窗口截图（浅/深）+ 更新弹窗截图

## 6. 这台机器的定位（产品 2026-12-13 拍板）

- 这台 Windows 机**临时用于本轮出包**（0.9.5 公测首版），**不作为长期构建机**；CI 后续再说（仓库已初始化 git，但无远程）。
- 本轮出完包后环境可以不保留；若之后还要打补丁包，按 §1 重新解压 kit 跑一次完整构建（40–70 分钟）即可。
