> ⚠️ **已停用（历史文档）**：macOS 客户端自 v0.9.5 起改用 Tauri 壳（见 `docs/打包-macOS-Tauri.md`），本文件的 pywebview 方案不再维护。
# macOS 测试版客户端构建（2026-12-10 · v4.68）

> 用途：**内部测试用** Mac 客户端（Apple Silicon / arm64），双击运行、浏览器交互，行为与 Windows 便携版一致。
> 不面向对外分发（未做 Developer ID 签名 + 公证）。产品正式平台仍是 Windows；Mac 为未来双端预留。

## 1. 产物

```
dist-mac/
  WAMX.app                 客户端本体（**原生窗口**：pywebview + WKWebView 承载同一套界面，ad-hoc 签名，~268MB）
  web/                     前端（可单独替换）
  tools/ffmpeg/            自带 ffmpeg 9.1（含 libass）+ 依赖 dylib（~152MB）
  tools/fonts/fonts.conf   字体配置（libass 找系统中文字体）
  models/whisper-medium/   ASR 模型（~1.4GB；缺失时「生成字幕」不可用）
  library/                 测试库（构建时复制仓库 library/，改动不影响原库）
  output/                  出片目录
  logs/                    运行日志 wamx-YYYYMMDD.log
  使用说明.txt
  退出 WAMX.command        双击退出（GUI 版无终端窗口）
```

- **整个文件夹是一个整体**：`.app` 与数据目录必须放在一起（数据根 = `.app` 同级目录）。
- 约 1.9GB（大头是模型）。不带模型约 0.5GB。
- 仅 arm64；macOS 11+。

## 2. 启动

```bash
open dist-mac/WAMX.app        # 或 Finder 双击
# 直接弹出 WAMX 原生应用窗口（WKWebView 加载 http://127.0.0.1:8765，不跳浏览器）
# Dock 出现 WAMX 图标；窗口可缩放（最小 1024×700）；关窗口 / Cmd+Q 退出。
# 再次双击已运行的 app = 提示已在运行（请在 Dock 切换窗口），不会报错。
# 强制浏览器模式：WAMX_BROWSER=1 ./WAMX.app/Contents/MacOS/WAMX
# 浏览器调试仍可手动打开 http://127.0.0.1:8765（同一个本地服务）
```

- 首次打开若提示「无法验证开发者」：右键 → 打开（本机构建无 quarantine，通常不会拦）。
- 端口被占用会友好提示并退出（不会误标任务中断）：
  ```bash
  QCMIX_PORT=8766 dist-mac/WAMX.app/Contents/MacOS/WAMX
  ```
- 与开发版互斥：双击前先关掉 `start.command` 起的开发实例；反之亦然。

## 3. 构建（可重复）

```bash
bash tools/build_mac_client.sh [--reset-library]
```

- 依赖：`.venv` 里已装 `pyinstaller`（`uv pip install --python .venv/bin/python pyinstaller`）；
- ffmpeg：首次会从本机 ffmpeg（conda symlink）解引用并**递归收集依赖 dylib**，打包成自包含 bundle（`tools/ffmpeg/darwin-arm64-bundle/`）；若以后换静态 ffmpeg，直接把二进制放进 `tools/ffmpeg/darwin-arm64/` 即可；
- 构建配置：`WAMX-mac.spec`（hiddenimports 含 faster-whisper / ctranslate2 / av / onnxruntime；excludes torch/transformers）；
- PyInstaller 缓存目录默认 `/tmp/pyi-config`（沙箱/权限受限环境用）；
- `--reset-library`：用当前仓库 `library/` 覆盖 `dist-mac/library/`（默认只在缺失时复制）。

## 4. 本次为打包改的运行时代码（已进仓库，Windows 也会受益）

1. `backend/qcmix/serve.py`：启动前先探测端口（在碰数据库之前）；**端口上是运行中的 WAMX 时直接打开浏览器并退出**（双击已运行 app 的正常行为），端口被其他程序占用时友好提示/弹窗退出；不再执行「未完成任务标记中断」——避免双开把正在运行实例的任务误标为已中断（Windows 双击同类问题）。
2. `backend/qcmix/utils.py`：macOS `.app` 下数据根指向 **`.app` 同级目录**（而不是 `Contents/MacOS`），`web/tools/models/library/output/logs` 不写进 app 包——保持 app 签名完整、模型/库可替换、便于二次打包。

> 注意：以上改动会进入下一个 Windows kit 的源码包；Windows 构建行为不变（frozen 时仍取 exe 同级）。

### 4.1 原生窗口（pywebview）

- 依赖：`pywebview>=6`（macOS 走 WKWebView + pyobjc；已打进 app，包体 +约 4MB）；
- 模式选择：打包后 macOS 默认窗口模式；开发时 `WAMX_WINDOW=1 python -m qcmix.serve` 预览；`WAMX_BROWSER=1` 回到浏览器；
- 关窗口即退出（`webview.start()` 返回后 `os._exit(0)`，后台 uvicorn 线程随之结束）；
- 渲染内核是 Safari/WebKit，和 Windows 的 Chromium/WebView2 可能有细微差异，测试时留意（布局/输入/视频预览）。

### 4.2 原生透明窗口 / 玻璃（v4.79）

- 窗口创建改为 `webview.create_window(..., transparent=True, vibrancy=True)`：Cocoa 侧 `setOpaque(False)` +
  WKWebView `drawsTransparentBackground`，并在 webview 下方插 `NSVisualEffectView`（blendingMode BehindWindow）
  模糊窗口背后的桌面；页面加载 `?shell=pywebview&glass=native`，根透明 + 40% 柔化层；
- 激活：开发预览不是 `.app`，启动后显式 `NSApplication.activateIgnoringOtherApps_(True)`，窗口首次出现即前台
  （否则在 Stage Manager 下会被缩成缩略图）；
- 排障：`WAMX_GLASS=brand ./WAMX.app/Contents/MacOS/WAMX` 强制内置品牌浅底（不透明窗口，观感同 v4.78 前）；
- ⚠️ **打包产物需要重打**才会带上 v4.79 的透明窗口（`bash tools/build_mac_client.sh`）。

## 5. 已做验证（打包后 app 内实测）

- UI：1366 浅/深 + 1024 冒烟，0 console error、无横向滚动；4 导航 / 任务两步 / C 抽屉 5 分区 / 音乐库页正常。
- 端到端出片（app 内 ffmpeg + 模型 + 库拷贝）：创建 1 槽框架 → 任务含 **BGM 混音 + 原片遮挡模糊 + whisper-medium 生成字幕** → 7.4s 成片产出成功，日志含「BGM：… · 字幕（1 句）」。
- 端口守卫：双开提示正常，第一个实例不受影响。
- 数据隔离：app 使用 `dist-mac/library` 拷贝，仓库原库未被写入。

## 6. 已知限制

- **无 Apple Developer 签名/公证**：只适合本机/同信任环境测试；发给他人需 Developer ID（$99/年）+ `notarytool` 公证。
- 仅 arm64（Intel Mac 需另出 x86_64 或 universal 包）。
- 模型随包 → 体积大；若要轻量包，删 `dist-mac/models` 后重建（模型缺失时字幕功能禁用）。
- 终端窗口即日志窗口（内测保留 console 便于排错）；正式 Mac 版应改 windowed + 菜单栏退出。
- 应用默认 8765 端口；与开发版同时运行需用 `QCMIX_PORT` 区分。
- **透明窗口的观感代价（v4.79）**：透明窗没有系统投影、窗口四角是直角（v4.1 目标观感里的「30 圆角窗口」还要做
  frameless + 自绘标题栏，未排期）；壁纸很花时玻璃后面偏吵，用设置「减少透明」回实底。
