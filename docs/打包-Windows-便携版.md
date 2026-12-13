# Windows 便携版打包（内测用）

> 决策（2026-12-10，v4.63 更新）：内测**只在 Windows**、测**整条链**（素材入库 → 拆条 → 框架 → 出片 → 拿走文件）；
> **BGM / 字幕已进内测**（v4.63 起），因此包内需带 whisper 模型（`models/whisper-medium`，约 1.4GB，见 BUILD-README 第 1.5 步）；未来落地为 **Win + Mac 双端**。

## 目标

一个目录，拷到 Windows 10/11 x64 上双击就能跑，不装 Python、不装 FFmpeg、不联网。

```
WAMX/
  WAMX.exe                     PyInstaller onedir 主程序
  start.bat                    双击入口（调试用 --console，正式用 --windowed）
  _internal/                   PyInstaller 运行时（自动生成）
  web/                         前端（index.html + static/）
  tools/ffmpeg/win-amd64/
    ffmpeg.exe  ffprobe.exe    静态构建，随包
  library/                     空库；首次启动自动建 library.db
  library/backups/             启动热备份 library-*.db（一天一份、保留 5 份）
  output/                      出片目录
  logs/                        运行日志 wamx-YYYYMMDD.log（保留 7 天，报障发这个）
  models/whisper-medium/       字幕 ASR 模型（可选；缺失时字幕功能不可用，见 BUILD-README 第 1.5 步）
```

## 已经做掉的前置修复（2026-12-08）

1. **`utils.platform_tag()`**：旧实现用 `os.uname()`，Windows 上没有这个函数 → 目录拼成 `tools/ffmpeg/win32-`，
   `tools/ffmpeg/win-amd64` **永远找不到**，只能碰运气走 PATH。现在 Windows 返回 `win-amd64 / win-arm64`，
   macOS 仍是 `darwin-arm64`（已在本机回归验证）。
2. **`PROJECT_ROOT` 打包感知**：`sys.frozen` 时指向 exe 所在目录，否则 `__file__` 上一级。
   否则打包后 `web/`、`library/`、`tools/` 会指到 `_internal/` 里面去。

## 待做（需要一台 Windows 机器或 VM）

1. **放 FFmpeg**：下载 win64 静态构建（gyan.dev `ffmpeg-release-essentials.zip` 或 BtbN `ffmpeg-master-latest-win64-gpl`），
   解出 `ffmpeg.exe` / `ffprobe.exe` 放进 `tools/ffmpeg/win-amd64/`。
   许可：**GPL 构建**会约束分发方式（若闭源分发须用 LGPL 构建或法务确认），内测阶段可先记一笔。
2. **构建（已备好脚本，Windows 上执行；PyInstaller 不可跨平台编译）**：
   现成文件（已放在仓库根）：
   - `run_wamx.py` —— 打包入口（等价 `python -m qcmix.serve`）
   - `WAMX.spec` —— PyInstaller onedir 配置（v4.63 起包含 faster-whisper / ctranslate2 / av / onnxruntime，带图标、console 版先留日志）
   - `tools/build_windows.bat` —— 建 venv → 装依赖 → 检查 ffmpeg/模型 → 打包 → 组装便携目录（web / tools / models / library 复制到 exe 同级）
   - `tools/fetch_ffmpeg_win.ps1` —— 下载 gyan.dev 静态 ffmpeg 到 `tools/ffmpeg/win-amd64/`

   ```bat
   powershell -ExecutionPolicy Bypass -File tools\fetch_ffmpeg_win.ps1
   tools\build_windows.bat
   ```

   产物：`dist\WAMX\WAMX.exe`（双击即用；首次自动建库并打开浏览器）。
3. **启动脚本**：`start.bat` 里 `start "" "%~dp0WAMX.exe"`；调试版加 `--console` 看报错。
4. **首次启动路径**：`db.init_db()` 在 exe 同级建 `library/`；`webbrowser.open("http://127.0.0.1:8765")` 用系统默认浏览器。
5. **重建不丢库**：`build_windows.bat` 在 PyInstaller 之前把 `dist\WAMX\library` 移到 `library_backup`，打包完再移回；测试阶段反复重建不会丢素材（除非手动删）。
6. **验收清单**（整条链）：扫描真实素材 → 拆条 → 打标签 → 建框架/槽位/候选 → 出片（含失败行）→ 打开成片 → 双主题 → 1024 宽。

## 风险与注意

- **无控制台看不到异常**：先用 `--console` 打一轮，稳定后再换 `--windowed`；现在启动时已把 stdout/stderr + 未捕获异常写到 `logs/wamx-YYYYMMDD.log`（保留 7 天），换 `--windowed` 后也能拿到日志；报障优先要 `logs/` 和 `library/backups/` 里的文件。
- **体积**：opencv + scenedetect 占大头；v4.63 起 ASR 依赖（faster-whisper/ctranslate2/av/onnxruntime）与 whisper 模型进包，无模型约 0.4–0.5GB、含 medium 约 1.2–1.5GB（压缩包 0.8–1.0GB）。
- **HEVC/AV1 解码**：取决于 ffmpeg 构建，选带 `libx265`/`libdav1d` 的 full/essentials 构建。
- **杀软误报**：PyInstaller 单文件模式易被拦；用 **onedir**（本方案）可显著降低。
- **双端**：同一份代码在 macOS 用同样参数打 `.app`（`--windowed`），只需换 `tools/ffmpeg/darwin-arm64` 的真二进制
  （现在还是 symlink 到 conda，见交接 §12 依赖排查）。
