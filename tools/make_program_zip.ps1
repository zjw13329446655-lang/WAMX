# ============================================================
# WAMX · 生成「应用内自更新」程序包（wamx-program-<ver>.zip）
#
# 用途：Windows 客户端应用内自更新（方案 A：程序 zip 增量替换）只替换程序部分，
#       不重下模型/tools：包内只有 WAMX.exe + server/ + web/（约 30–40MB）。
#
# 用法（在 kit 根目录）：
#   powershell -ExecutionPolicy Bypass -File .\tools\make_program_zip.ps1 `
#       -PortableDir .\out\portable -OutFile .\out\wamx-program-0.9.6.zip
#
# 版本号默认从 desktop\tauri\src-tauri\tauri.conf.json 读取；也可用 -Version 覆盖。
# ============================================================
param(
    [Parameter(Mandatory = $true)][string]$PortableDir,
    [Parameter(Mandatory = $true)][string]$OutFile,
    [string]$Version = "",
    [string]$Conf = "desktop\tauri\src-tauri\tauri.conf.json"
)

$ErrorActionPreference = "Stop"

function Info($m) { Write-Host "[program-zip] $m" }

if (-not $Version) {
    if (-not (Test-Path $Conf)) { throw "找不到 tauri.conf.json：$Conf（可用 -Version 直接指定版本）" }
    $cfg = Get-Content $Conf -Raw -Encoding UTF8 | ConvertFrom-Json
    $Version = [string]$cfg.version
}
if (-not $Version) { throw "无法确定版本号（tauri.conf.json 的 version 为空）" }
if (-not (Test-Path $PortableDir)) { throw "便携目录不存在：$PortableDir（先跑 build.ps1）" }

$exe = Join-Path $PortableDir "WAMX.exe"
if (-not (Test-Path $exe)) { throw "便携目录里没有 WAMX.exe：$PortableDir" }
foreach ($name in @("server", "web")) {
    if (-not (Test-Path (Join-Path $PortableDir $name))) { throw "便携目录里没有 $name\：$PortableDir" }
}

$outDir = Split-Path -Parent $OutFile
if ($outDir -and -not (Test-Path $outDir)) { New-Item -ItemType Directory -Force -Path $outDir | Out-Null }
if (Test-Path $OutFile) { Remove-Item $OutFile -Force }

$staging = Join-Path ([System.IO.Path]::GetTempPath()) ("wamx-program-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $staging | Out-Null
try {
    Info "版本：$Version"
    Copy-Item -LiteralPath $exe -Destination (Join-Path $staging "WAMX.exe")
    foreach ($name in @("server", "web")) {
        Copy-Item -LiteralPath (Join-Path $PortableDir $name) -Destination $staging -Recurse
    }
    Compress-Archive -Path (Join-Path $staging "*") -DestinationPath $OutFile -CompressionLevel Optimal -Force
    $size = (Get-Item $OutFile).Length
    $sha = (Get-FileHash -LiteralPath $OutFile -Algorithm SHA256).Hash.ToLower()
    Info ("程序包：$OutFile（{0:N1} MB）" -f ($size / 1MB))
    Info "sha256：$sha"
    # 自检：包内必须能找到 WAMX.exe / server/ / web/
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [System.IO.Compression.ZipFile]::OpenRead($OutFile)
    try {
        $names = $zip.Entries | ForEach-Object { $_.FullName }
    } finally { $zip.Dispose() }
    foreach ($need in @("WAMX.exe", "server/", "web/")) {
        if (-not ($names | Where-Object { $_ -eq $need -or $_.StartsWith($need) })) {
            throw "自检失败：程序包缺少 $need"
        }
    }
    Info "自检通过（WAMX.exe + server/ + web/ 均在包内）"
}
finally {
    Remove-Item -Recurse -Force $staging -ErrorAction SilentlyContinue
}
