# WAMX · 取 Windows 静态 FFmpeg 到 tools\ffmpeg\win-amd64\
# 用法：powershell -ExecutionPolicy Bypass -File tools\fetch_ffmpeg_win.ps1
#       powershell -ExecutionPolicy Bypass -File tools\fetch_ffmpeg_win.ps1 -Url <你自己的下载直链>
# 说明：依次尝试 gyan.dev → BtbN(GitHub)；下载后校验大小与内容再解压，避免半截包。
#       gyan.dev essentials 为 GPL 构建；闭源分发前需换 LGPL 或经法务确认。
param(
    [string]$Url  = "",
    [string]$Dest = ""
)
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
if ([string]::IsNullOrWhiteSpace($Dest)) { $Dest = Join-Path $root "tools\ffmpeg\win-amd64" }
New-Item -ItemType Directory -Force -Path $Dest | Out-Null

$sources = @(
    "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
    "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
)
if (-not [string]::IsNullOrWhiteSpace($Url)) { $sources = @($Url) }

$curl = Get-Command curl.exe -ErrorAction SilentlyContinue
Add-Type -AssemblyName System.IO.Compression.FileSystem

foreach ($src in $sources) {
    Write-Host ""
    Write-Host "== 下载 $src"
    $zip = Join-Path $env:TEMP ("wamx-ffmpeg-" + [Guid]::NewGuid().ToString("N") + ".zip")
    try {
        if ($curl) {
            # 首选镜像限流时可能要求等待 600 秒，交给下一个源处理。
            & curl.exe --fail --location --connect-timeout 20 --max-time 240 --speed-limit 4096 --speed-time 45 -o $zip $src
            if ($LASTEXITCODE -ne 0) { throw "curl 退出码 $LASTEXITCODE（网络中断或被拦）" }
        } else {
            Invoke-WebRequest -Uri $src -OutFile $zip -UseBasicParsing -TimeoutSec 240
        }

        $len = (Get-Item $zip).Length
        if ($len -lt 50MB) { throw "只下到 $([math]::Round($len/1MB,1)) MB，不是完整包" }

        $zipObj = [System.IO.Compression.ZipFile]::OpenRead($zip)
        $found = @{}
        foreach ($e in $zipObj.Entries) {
            if ($e.Name -eq "ffmpeg.exe" -or $e.Name -eq "ffprobe.exe") { $found[$e.Name] = $e }
        }
        if (-not $found.ContainsKey("ffmpeg.exe")) { $zipObj.Dispose(); throw "压缩包里没有 ffmpeg.exe" }
        foreach ($name in $found.Keys) {
            $target = Join-Path $Dest $name
            [System.IO.Compression.ZipFileExtensions]::ExtractToFile($found[$name], $target, $true)
            Write-Host "   解出 $name  ($([math]::Round((Get-Item $target).Length/1MB,1)) MB)"
        }
        $zipObj.Dispose()
        Remove-Item $zip -Force -ErrorAction SilentlyContinue
        Write-Host ""
        Write-Host "OK：已放到 $Dest"
        exit 0
    }
    catch {
        Write-Host "× 失败：$($_.Exception.Message)"
        Remove-Item $zip -Force -ErrorAction SilentlyContinue
    }
}

Write-Host ""
Write-Host "两个源都没成。请用浏览器/下载工具手动下（哪个能下用哪个）："
Write-Host "  https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
Write-Host "  https://github.com/BtbN/FFmpeg-Builds/releases  → 选 *win64-gpl*.zip"
Write-Host ""
Write-Host "解压后把 bin\ffmpeg.exe、bin\ffprobe.exe 复制到："
Write-Host "  $Dest"
Write-Host "放好后直接跑 tools\build_windows.bat（不用再跑本脚本）。"
exit 1
