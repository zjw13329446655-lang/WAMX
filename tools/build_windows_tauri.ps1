# WAMX · Tauri 壳 Windows 构建（W2 预置脚本，2026-12-11）
#
# 前置：Windows 10/11 x64、Python 3.11 x64、Rust（rustup）、Node 18+（仅用于 npx tauri CLI）
#       tools\ffmpeg\win-amd64\ffmpeg.exe + ffprobe.exe（静态版，含 libass）
#       models\whisper-medium（随包模型；缺失会警告，字幕/ASR 不可用）
#
# 用法（仓库根目录，PowerShell）：
#   powershell -ExecutionPolicy Bypass -File tools\build_windows_tauri.ps1
#   powershell -ExecutionPolicy Bypass -File tools\build_windows_tauri.ps1 -SkipPyInstaller   # 复用 dist\wamx-server
#   powershell -ExecutionPolicy Bypass -File tools\build_windows_tauri.ps1 -Model whisper-small
param(
  [string]$Model = "whisper-medium",
  [switch]$SkipPyInstaller
)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root

Write-Host "== WAMX Tauri Windows 构建 ==" -ForegroundColor Cyan

Write-Host "[1/5] 构建 sidecar（PyInstaller onedir，无控制台）"
if ($SkipPyInstaller) {
  if (-not (Test-Path "dist\wamx-server\wamx-server.exe")) { throw "dist\wamx-server 不存在，去掉 -SkipPyInstaller 重新构建" }
  Write-Host "      复用 dist\wamx-server"
} else {
  if (-not (Test-Path ".venv")) { py -3.11 -m venv .venv }
  & .venv\Scripts\python -m pip install -U pip wheel
  & .venv\Scripts\python -m pip install -e . pyinstaller
  $env:WAMX_EXE_NAME = "wamx-server"
  $env:WAMX_CONSOLE = "0"
  & .venv\Scripts\pyinstaller --noconfirm --clean WAMX.spec
  Remove-Item Env:WAMX_EXE_NAME -ErrorAction SilentlyContinue
  Remove-Item Env:WAMX_CONSOLE -ErrorAction SilentlyContinue
}
if (-not (Test-Path "dist\wamx-server\wamx-server.exe")) { throw "sidecar 构建产物缺失：dist\wamx-server\wamx-server.exe" }

Write-Host "[2/5] 组装 bundle 资源（server/web/tools/models）"
$Bundle = Join-Path $Root "desktop\tauri\bundle"
if (Test-Path $Bundle) { Remove-Item -Recurse -Force $Bundle }
New-Item -ItemType Directory -Force -Path $Bundle | Out-Null
Copy-Item -Recurse "dist\wamx-server" (Join-Path $Bundle "server")
Copy-Item -Recurse "web" (Join-Path $Bundle "web")
Copy-Item -Recurse "tools" (Join-Path $Bundle "tools")
$ModelSrc = Join-Path "models" $Model
if (Test-Path $ModelSrc) {
  New-Item -ItemType Directory -Force -Path (Join-Path $Bundle "models") | Out-Null
  Copy-Item -Recurse $ModelSrc (Join-Path $Bundle "models")
} else {
  Write-Warning "缺少 $ModelSrc：安装包将不含 ASR 模型（字幕/生成字幕不可用）"
}

Write-Host "[3/5] 检查 Windows ffmpeg"
if (-not (Test-Path "tools\ffmpeg\win-amd64\ffmpeg.exe")) {
  if (Test-Path "tools\fetch_ffmpeg_win.ps1") {
    Write-Host "      未找到 ffmpeg，自动拉取静态构建（约 150MB）"
    powershell -ExecutionPolicy Bypass -File tools\fetch_ffmpeg_win.ps1
  }
  if (-not (Test-Path "tools\ffmpeg\win-amd64\ffmpeg.exe")) {
    throw "缺少 tools\ffmpeg\win-amd64\ffmpeg.exe（静态版，含 libass）。见 dist-kit\WAMX-build-kit\BUILD-README.md 第 1 步"
  }
}
& tools\ffmpeg\win-amd64\ffmpeg.exe -version | Select-Object -First 1

Write-Host "[4/5] 构建 Tauri 壳 + NSIS 安装器"
Push-Location "desktop\tauri"
try {
  if (Get-Command tauri -ErrorAction SilentlyContinue) {
    tauri build
  } elseif (Get-Command npx -ErrorAction SilentlyContinue) {
    npx --yes @tauri-apps/cli@2 build
  } else {
    throw "找不到 tauri CLI：请安装 Node（npm i -g @tauri-apps/cli@2）或 cargo install tauri-cli --version ^2"
  }
} finally {
  Pop-Location
}

Write-Host "[5/5] 完成"
$Nsis = "desktop\tauri\src-tauri\target\release\bundle\nsis"
if (Test-Path $Nsis) {
  Get-ChildItem $Nsis -Filter *.exe | ForEach-Object { Write-Host "  安装器：$($_.FullName)" }
}
Write-Host "  便携目录：desktop\tauri\src-tauri\target\release\WAMX.exe（与 bundle 资源同级，需手工拷贝 server/web/tools/models 验证）" -ForegroundColor Yellow
