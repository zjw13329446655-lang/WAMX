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
  [switch]$SkipPyInstaller,
  [switch]$Prepared
)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root

Write-Host "== WAMX Tauri Windows 构建 ==" -ForegroundColor Cyan

# ── 构建溯源（A6b，2026-12-14）：生成 BUILD-INFO 并随包分发 ──────────────────
# build_id = {版本}+{commit[:12]}，同一提交重打两次 build_commit/build_id 一致。
# 落盘两处：work\.cache\build-info\（WAMX.spec 在 PyInstaller 阶段打进 server\_internal\）
#          与 dist\wamx-server\（sidecar 同目录，运行时 build_info() 优先读这里）。
# 离线补打可用环境变量 WAMX_BUILD_COMMIT / WAMX_BUILD_TIME 覆盖注入值。
$BuildInfoDir = Join-Path $Root "work\.cache\build-info"
if (-not $env:WAMX_BUILD_PLATFORM) { $env:WAMX_BUILD_PLATFORM = "windows-amd64" }
if (-not $env:WAMX_BUILD_MODEL) {
  $env:WAMX_BUILD_MODEL = $(if (Test-Path (Join-Path "models" $Model)) { $Model } else { "none" })
}
if (-not $env:WAMX_BUILD_TIME) {
  $env:WAMX_BUILD_TIME = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
}
$FfmpegExe = "tools\ffmpeg\win-amd64\ffmpeg.exe"
if (-not $env:WAMX_BUILD_FFMPEG -and (Test-Path $FfmpegExe)) {
  $env:WAMX_BUILD_FFMPEG = (& $FfmpegExe -version 2>$null | Select-Object -First 1)
}

function Write-BuildInfo {
  # 生成 BUILD-INFO.json/txt 到 staging 目录（不写源码树：work\.cache\ 已被 gitignore）
  $py = Join-Path $Root ".venv\Scripts\python.exe"
  if (-not (Test-Path $py)) {
    Write-Warning "缺少 .venv\Scripts\python.exe：本次构建不含 BUILD-INFO（构建溯源不可用）"
    return
  }
  $oldPyPath = $env:PYTHONPATH
  $env:PYTHONPATH = (Join-Path $Root "backend")
  try {
    & $py -m qcmix.build_info --write $BuildInfoDir | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "qcmix.build_info 退出码 $LASTEXITCODE" }
  } catch {
    throw "BUILD-INFO 生成失败（拒绝继续：否则包内无法溯源）：$($_.Exception.Message)"
  } finally {
    if ($null -eq $oldPyPath) {
      Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
    } else {
      $env:PYTHONPATH = $oldPyPath
    }
  }
  $info = Get-Content (Join-Path $BuildInfoDir "BUILD-INFO.json") -Raw -Encoding UTF8 | ConvertFrom-Json
  Write-Host "      BUILD-INFO：$($info.build_id)（$($info.build_platform)，模型 $($info.model)）"
}

function Copy-BuildInfoToSidecar {
  # BUILD-INFO 放到 sidecar 可执行文件旁（安装器会把 server\ 整个复制进包）
  $target = "dist\wamx-server"
  if (-not (Test-Path $target)) {
    Write-Warning "dist\wamx-server 不存在：BUILD-INFO 未复制到 sidecar 旁（构建溯源不可用）"
    return
  }
  $copied = 0
  foreach ($name in @("BUILD-INFO.json", "BUILD-INFO.txt")) {
    $src = Join-Path $BuildInfoDir $name
    if (Test-Path $src) { Copy-Item -Force $src (Join-Path $target $name); $copied++ }
  }
  if ($copied -eq 0) {
    Write-Warning "BUILD-INFO 未生成：$target\ 里没有构建溯源文件"
  } else {
    Write-Host "      BUILD-INFO 已复制到 $target\（随 server\ 资源进安装器）"
  }
}

Write-Host "[1/5] 构建 sidecar（PyInstaller onedir，无控制台）"
if ($SkipPyInstaller) {
  if (-not (Test-Path "dist\wamx-server\wamx-server.exe")) { throw "dist\wamx-server 不存在，去掉 -SkipPyInstaller 重新构建" }
  Write-Host "      复用 dist\wamx-server"
  Write-BuildInfo
} else {
  if (-not $Prepared) {
    if (-not (Test-Path ".venv")) { py -3.11 -m venv .venv }
    & .venv\Scripts\python -m pip install -U pip wheel
    if ($LASTEXITCODE) { throw "更新 pip 失败" }
    & .venv\Scripts\python -m pip install -e . pyinstaller
    if ($LASTEXITCODE) { throw "安装构建依赖失败" }
  }
  # staging 必须在 PyInstaller 之前生成：WAMX.spec 条件性把它打进 server\_internal\
  Write-BuildInfo
  $env:WAMX_EXE_NAME = "wamx-server"
  $env:WAMX_CONSOLE = "0"
  & .venv\Scripts\pyinstaller --noconfirm --clean WAMX.spec
  if ($LASTEXITCODE) { throw "PyInstaller 打包失败" }
  Remove-Item Env:WAMX_EXE_NAME -ErrorAction SilentlyContinue
  Remove-Item Env:WAMX_CONSOLE -ErrorAction SilentlyContinue
}
if (-not (Test-Path "dist\wamx-server\wamx-server.exe")) { throw "sidecar 构建产物缺失：dist\wamx-server\wamx-server.exe" }
Copy-BuildInfoToSidecar

Write-Host "[2/5] 组装 bundle 资源（server/web/tools/models）"
$Bundle = Join-Path $Root "desktop\tauri\bundle"
foreach ($item in "server", "web", "tools", "models") {
  $staged = Join-Path $Bundle $item
  if (Test-Path $staged) { Remove-Item -Recurse -Force $staged }
}
New-Item -ItemType Directory -Force -Path $Bundle | Out-Null
Copy-Item -Recurse "dist\wamx-server" (Join-Path $Bundle "server")
Copy-Item -Recurse "web" (Join-Path $Bundle "web")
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
$Bin = Join-Path $Bundle "tools\ffmpeg\win-amd64"
$Fonts = Join-Path $Bundle "tools\fonts"
New-Item -ItemType Directory -Force -Path $Bin, $Fonts | Out-Null
Copy-Item "tools\ffmpeg\win-amd64\ffmpeg.exe", "tools\ffmpeg\win-amd64\ffprobe.exe" $Bin
Copy-Item "tools\fonts.conf" (Join-Path $Fonts "fonts.conf")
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
  if ($LASTEXITCODE) { throw "Tauri 打包失败" }
} finally {
  Pop-Location
}

Write-Host "[5/5] 完成"
$Nsis = "desktop\tauri\src-tauri\target\release\bundle\nsis"
if (Test-Path $Nsis) {
  Get-ChildItem $Nsis -Filter *.exe | ForEach-Object { Write-Host "  安装器：$($_.FullName)" }
}
Write-Host "  便携目录：desktop\tauri\src-tauri\target\release\WAMX.exe（与 bundle 资源同级，需手工拷贝 server/web/tools/models 验证）" -ForegroundColor Yellow
