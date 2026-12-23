param([string]$Kit, [string]$Python, [switch]$UseSystemRust)
# Windows PowerShell 5.1。只复用老机已有工具，所有构建产物放入新目录。
$ErrorActionPreference = 'Stop'
$Source = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$ProgramTool = Join-Path $Source 'tools\preview_program.py'
$Stamp = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + $PID
$Out = Join-Path (Split-Path $Source -Parent) "out\$Stamp"
$Work = Join-Path $Out 'src'
$Tauri = Join-Path $Work 'desktop\tauri'
$Bundle = Join-Path $Tauri 'bundle'
$Portable = Join-Path $Out 'portable'
$Roots = @($Source, $Kit, 'H:\WAMX-tauri-windows-kit', 'H:\WAMX-0.9.6-Windows') |
    Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Container) } |
    ForEach-Object { (Resolve-Path -LiteralPath $_).Path } | Select-Object -Unique

function Find-PreviewResource($Dirs, $Names) {
    foreach ($root in $Roots) {
        foreach ($dir in $Dirs) {
            $folder = Join-Path $root $dir
            $ready = $true
            foreach ($name in $Names) {
                if (!(Test-Path -LiteralPath (Join-Path $folder $name) -PathType Leaf)) {
                    $ready = $false
                    break
                }
            }
            if ($ready) { return $folder }
        }
    }
}

Write-Host '[1/4] 检查老机环境，不安装依赖'
# 使用进程内变量，旧套件的路径覆盖、测试探针和构建号不继承到本轮。
Get-ChildItem Env: | Where-Object { $_.Name -match '^(WAMX_|QCMIX_|PYTHONHOME$|PYTHONPATH$)' } |
    ForEach-Object { [Environment]::SetEnvironmentVariable($_.Name, $null, 'Process') }
$env:PYTHONUTF8 = '1'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:CARGO_NET_OFFLINE = 'true'
$env:CARGO_CACHE_AUTO_CLEAN_FREQUENCY = 'never'
$env:RUSTUP_AUTO_INSTALL = '0'
$env:npm_config_offline = 'true'
if (!$Python) {
    $candidates = foreach ($root in $Roots) { Join-Path $root '.venv\Scripts\python.exe' }
} else {
    $candidates = @($Python)
}
$Py = $null
foreach ($exe in $candidates) {
    if (!(Test-Path -LiteralPath $exe -PathType Leaf)) { continue }
    & $exe -c "import sys,importlib.util as u; sys.exit(0 if sys.maxsize>2**32 and sys.version_info>=(3,11) and all(u.find_spec(m) for m in 'PyInstaller fastapi uvicorn multipart faster_whisper ctranslate2 onnxruntime av scenedetect cv2'.split()) else 1)"
    if ($LASTEXITCODE -eq 0) { $Py = (Resolve-Path -LiteralPath $exe).Path; break }
}
if (!$Py) { throw '缺少可复用的 Python x64 环境或 PyInstaller / 项目依赖，请按移交说明指定 -Python。' }
$SourceJson = & $Py -B $ProgramTool
if ($LASTEXITCODE) { throw '构建源码清单或版本校验失败，请在新目录完整解压。' }
$Snapshot = $SourceJson | ConvertFrom-Json
$AppVersion = $Snapshot.version
$Base = $Snapshot.base
$PreviewId = "$AppVersion+$($Base.Substring(0,7))-preview-$Stamp"
Write-Host "手测构建 $PreviewId"
if ((Get-Item -LiteralPath $Source).PSDrive.Free -lt 16106127360) {
    Write-Warning '建议预留至少 15 GB 构建空间，另需热更新压缩包、样本及剪映工程空间。'
}
$Cache = Find-PreviewResource @('.wamx-cache') @('cargo\bin\cargo.exe','cargo\bin\rustc.exe')
if (!$UseSystemRust -and $Cache -and (Test-Path "$Cache\rustup\toolchains")) {
    $env:CARGO_HOME = "$Cache\cargo"
    $env:RUSTUP_HOME = "$Cache\rustup"
    $env:PATH = "$Cache\cargo\bin;$env:PATH"
}
if (!(Get-Command cargo.exe -ErrorAction SilentlyContinue)) { throw '未找到 Rust MSVC 和 Cargo。' }
$Rust = @(& rustc.exe -Vv)
$Version = [regex]::Match([string]$Rust[0], '^rustc (\d+\.\d+\.\d+)')
if ($LASTEXITCODE -or !($Rust -match 'host: x86_64-pc-windows-msvc') -or
    !$Version.Success -or [version]$Version.Groups[1].Value -lt [version]'1.95.0') {
    throw '需要 Rust 1.95+ x64 MSVC，含授权 SDK 的最低版本要求。'
}
$Cli = Get-Command -Name @('cargo-tauri.exe','tauri.exe','tauri.cmd') -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1 -ExpandProperty Source
if (!$Cli) {
    # 老套件用 npx，直接调用已经解压的 Tauri 2，避免 npx 临时安装。
    $npmDirs = @("$env:LOCALAPPDATA\npm-cache", $env:npm_config_cache)
    foreach ($root in $Roots) { $npmDirs += "$root\.wamx-cache\npm" }
    foreach ($npmDir in $npmDirs) {
        if (!$npmDir) { continue }
        foreach ($bin in (Get-ChildItem "$npmDir\_npx\*\node_modules\.bin\tauri.cmd" -ErrorAction SilentlyContinue)) {
            $meta = Join-Path $bin.Directory.Parent.FullName '@tauri-apps\cli\package.json'
            if (!(Test-Path $meta)) { continue }
            $pkg = Get-Content $meta -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($pkg.name -eq '@tauri-apps/cli' -and $pkg.version -like '2.*') { $Cli = $bin.FullName; break }
        }
        if ($Cli) { break }
    }
}
if (!$Cli) { throw '未找到本机 Tauri 2 CLI，需已有 cargo-tauri、tauri 或旧机 npx 缓存。' }
$FF = Find-PreviewResource @('tools\ffmpeg\win-amd64','out\portable\tools\ffmpeg\win-amd64','.wamx-cache\ffmpeg') @('ffmpeg.exe','ffprobe.exe')
if (!$FF) { throw '缺少静态 ffmpeg.exe 或 ffprobe.exe，请按移交说明准备。' }
$ModelFiles = @('model.bin','config.json','vocabulary.txt','tokenizer.json')
$Model = Find-PreviewResource @('models\whisper-medium','model','out\portable\models\whisper-medium') $ModelFiles
if (!$Model -or (Get-Item "$Model\model.bin").Length -lt 1457000000) {
    $Model = $null
    Write-Warning '没有完整 whisper-medium，本次跳过模型复制。手测请关闭自动生成字幕。'
}
Write-Host "Python $Py   Rust $($Rust[0])   Tauri $Cli"
Write-Host "本次输出 $Out"
if (Test-Path -LiteralPath $Out) { throw "本次目录已存在，请另开构建窗口重试 $Out" }
New-Item -ItemType Directory -Path $Out | Out-Null
# 仅复制构建输入，避免写回快照、依赖目录或复用旧的 server、target 和 BUILD-INFO。
$inputs = @('backend\qcmix','run_wamx.py','WAMX.spec','design\logo\wamx-appicon.ico',
    'desktop\tauri\dist','desktop\tauri\package.json','vendor\margin-license\sdk\license\src',
    'vendor\margin-license\sdk\license\Cargo.toml')
foreach ($name in 'Cargo.lock','Cargo.toml','build.rs','src','icons','permissions','capabilities',
                  'tauri.conf.json','tauri.windows.conf.json','nsis-compression.nsh') {
    $inputs += "desktop\tauri\src-tauri\$name"
}
foreach ($rel in $inputs) {
    $dest = Join-Path $Work $rel
    New-Item -ItemType Directory -Force -Path (Split-Path $dest -Parent) | Out-Null
    Copy-Item -LiteralPath (Join-Path $Source $rel) -Destination $dest -Recurse
}
$CheckedJson = & $Py -B $ProgramTool --work $Work
if ($LASTEXITCODE -or $CheckedJson -ne $SourceJson) { throw '复制期间源码已变化，请检查本轮套件。' }
Set-Location -LiteralPath $Work
$env:PYTHONPATH = "$Work\backend"
$env:PYINSTALLER_CONFIG_DIR = "$Out\pyi"
$env:CARGO_TARGET_DIR = "$Out\target"
if ($Snapshot.commit) {
    # 只有已校验的独立构建快照可生成候选，直接在开发树运行仍只构建预览。
    $env:WAMX_BUILD_COMMIT = $Snapshot.commit
    $env:WAMX_BUILD_DIRTY = '0'
    $env:WAMX_BUILD_ID = "$AppVersion+$($Snapshot.commit.Substring(0,12))"
} else {
    $env:WAMX_BUILD_COMMIT = $Base
    $env:WAMX_BUILD_DIRTY = '1'
    $env:WAMX_BUILD_ID = $PreviewId
}
$env:WAMX_BUILD_PLATFORM = 'windows-amd64'
$env:WAMX_BUILD_TIME = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
$env:WAMX_BUILD_MODEL = if ($Model) { 'whisper-medium' } else { 'none' }
$env:WAMX_EXE_NAME = 'wamx-server'
$env:WAMX_CONSOLE = '0'
Write-Host '[2/4] 构建本轮 Python 服务及网页'
$Info = "$Work\work\.cache\build-info"
& $Py -m qcmix.build_info --write $Info
if ($LASTEXITCODE) { throw '写入构建记录失败。' }
& $Py -m PyInstaller WAMX.spec
if ($LASTEXITCODE) { throw '构建 Python 服务失败。' }
New-Item -ItemType Directory -Path "$Bundle\tools\ffmpeg\win-amd64","$Bundle\tools\fonts","$Bundle\models" | Out-Null
Move-Item "$Work\dist\wamx-server" "$Bundle\server"
Copy-Item "$Info\BUILD-INFO.json","$Info\BUILD-INFO.txt" "$Bundle\server"
Copy-Item -Recurse "$Source\web" "$Bundle\web"
Copy-Item "$Source\tools\fonts.conf" "$Bundle\tools\fonts"
Copy-Item "$FF\ffmpeg.exe","$FF\ffprobe.exe" "$Bundle\tools\ffmpeg\win-amd64"
if ($Model) {
    $modelDest = New-Item -ItemType Directory -Path "$Bundle\models\whisper-medium"
    foreach ($file in ($ModelFiles + 'configuration.json')) {
        if (Test-Path "$Model\$file") { Copy-Item "$Model\$file" $modelDest.FullName }
    }
}
Write-Host '[3/4] 编译 Tauri 桌面壳，跳过安装器'
Set-Location $Tauri
if ((Split-Path $Cli -Leaf) -eq 'cargo-tauri.exe') {
    & cargo.exe tauri build --no-bundle
} else {
    & $Cli build --no-bundle
}
if ($LASTEXITCODE) { throw '桌面壳构建失败。请核对离线 Cargo 缓存、MSVC 和 SDK。' }
$Shell = @("$env:CARGO_TARGET_DIR\release\WAMX.exe", "$env:CARGO_TARGET_DIR\release\wamx-shell.exe",
           "$Tauri\src-tauri\target\release\WAMX.exe", "$Tauri\src-tauri\target\release\wamx-shell.exe") |
    Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
if (!$Shell) { throw '本次构建目录未找到 WAMX 桌面壳。' }
Write-Host '[4/4] 组装独立程序更新候选、便携目录及手测入口'
Move-Item $Bundle $Portable
Copy-Item $Shell "$Portable\WAMX.exe"
foreach ($file in 'server\wamx-server.exe','server\BUILD-INFO.json','web\index.html','web\static\app.js','web\static\library.js','web\static\style.css','web\static\jianying.js') {
    if (!(Test-Path "$Portable\$file" -PathType Leaf)) { throw "缺少便携版组件 $file" }
}
$ProgramError = $false
if ($Snapshot.commit) {
    $ProgramDir = Join-Path $Out 'hot-update'
    $ReportJson = & $Py -B $ProgramTool --portable $Portable --out $ProgramDir
    if ($LASTEXITCODE) {
        $ProgramError = $true
        Write-Warning '程序更新候选未通过，勿使用该目录中的不完整文件。继续生成隔离手测入口。'
    } else {
        $Report = $ReportJson | ConvertFrom-Json
        Write-Host "本机热更新候选 $ProgramDir\$($Report.file)   SHA-256 $($Report.sha256)"
        Write-Host '未签名、未发布。勿直接覆盖安装目录。'
    }
    # 候选已独立封包。为本次生成的手测目录写入带基线、时间戳和进程号的预览信息。
    $env:WAMX_BUILD_COMMIT = $Base
    $env:WAMX_BUILD_DIRTY = '1'
    $env:WAMX_BUILD_ID = $PreviewId
    $PreviewInfo = Join-Path $Out 'preview-info'
    & $Py -m qcmix.build_info --write $PreviewInfo
    if ($LASTEXITCODE) { throw '写入预览构建记录失败。' }
    foreach ($dir in "$Portable\server", "$Portable\server\_internal") {
        Copy-Item -LiteralPath "$PreviewInfo\BUILD-INFO.json","$PreviewInfo\BUILD-INFO.txt" -Destination $dir
    }
}
$Preview = Get-Content -LiteralPath "$Portable\server\BUILD-INFO.json" -Raw -Encoding UTF8 | ConvertFrom-Json
if ($Preview.version -ne $AppVersion -or $Preview.build_id -ne $PreviewId -or
    $Preview.build_commit -ne $Base -or $Preview.dirty -ne $true) { throw '预览构建标记不一致。' }
$launcher = @(
    '@echo off','setlocal DisableDelayedExpansion','cd /d "%~dp0"',
    'powershell.exe -NoProfile -Command "if (Get-Process -Name @(''WAMX'',''wamx-shell'',''wamx-server'') -ErrorAction SilentlyContinue) { exit 1 }; if ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains 18765) { exit 1 }; exit 0"',
    'if errorlevel 1 (echo Close the old WAMX or check port 18765 before this isolated test. & pause & exit /b 1)',
    'for /f "tokens=1 delims==" %%G in (''set WAMX_BUILD_ 2^>nul'') do set "%%G="',
    'set "WAMX_PORT=18765"','set "QCMIX_PORT="',
    'set "WAMX_DATA_ROOT=%~dp0test-data"',
    'set "QCMIX_DATA_ROOT=%WAMX_DATA_ROOT%"',
    'set "WAMX_RESOURCE_ROOT=%~dp0."',
    'set "WAMX_SIDECAR_BIN=%~dp0server\wamx-server.exe"',
    'set "QCMIX_LIBRARY_DIR=%WAMX_DATA_ROOT%\library"',
    'set "QCMIX_OUTPUT_DIR=%WAMX_DATA_ROOT%\output"',
    'set "QCMIX_FFMPEG_DIR=%~dp0tools\ffmpeg\win-amd64"',
    'set "QCMIX_ASR_MODEL="','set "HF_HUB_OFFLINE=1"',
    'set "WAMX_UPDATE_DISABLE=1"','set "WAMX_SHELL_SMOKE="','set "WAMX_CLOSE_PROBE="',
    'start "" "%~dp0WAMX.exe"'
)
$launcher | Out-File "$Portable\Start-WAMX-Preview.cmd" -Encoding ascii -NoClobber
Write-Host "构建完成 $env:WAMX_BUILD_ID   模型 $env:WAMX_BUILD_MODEL" -ForegroundColor Green
Write-Host "退出旧版后，手动双击 $Portable\Start-WAMX-Preview.cmd"
if ($ProgramError) { throw '便携版可手测。本次未生成有效的程序热更新候选，请保留前面的错误信息。' }
