# Tauri 打包资源暂存目录（构建时由 tools/build_windows_tauri.ps1 填充）

`tauri.conf.json` 的 `bundle.resources` 把这里的 `server/ web/ tools/ models/`
映射到安装目录（Windows 下即 `<install>/server`、`<install>/web` …）。

| 目录 | 内容 | 来源 |
|---|---|---|
| `server/` | `wamx-server.exe` + PyInstaller onedir（`_internal/` 等） | `WAMX_EXE_NAME=wamx-server WAMX_CONSOLE=0 pyinstaller WAMX.spec` 的 `dist/wamx-server/` |
| `web/` | 前端（index.html + static/） | 仓库 `web/` |
| `tools/` | Windows 静态 ffmpeg/ffprobe（含 libass）+ fonts | 仓库 `tools/` |
| `models/` | whisper 模型（medium int8；随包分发） | 仓库 `models/whisper-medium` |

`library/ output/ logs/` 由安装器/首次启动创建，**不随包**（用户数据）。
Windows 构建步骤见 `docs/打包-Tauri-Windows.md`。
