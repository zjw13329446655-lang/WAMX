# WAMX · Windows 构建机环境自检（只读，不安装任何东西；2026-12-13）
#
# 用法（把 kit 解压到纯英文路径后，用【管理员】PowerShell）：
#   cd <kit 目录>
#   powershell -ExecutionPolicy Bypass -File .\check-env.ps1
#
# 结果同时打印到屏幕并写入 env-report.txt；请把 env-report.txt（+ 屏幕输出）发回。
# 脚本不会安装/修改任何东西；即使某项 FAIL 也可以继续跑 build.ps1（它会自动补装缺失环境）。

$ErrorActionPreference = "Continue"
$Root = $PSScriptRoot
$Report = Join-Path $Root "env-report.txt"
$global:Lines = New-Object System.Collections.Generic.List[string]

function Say([string]$level, [string]$msg) {
    $line = "[$level] $msg"
    Write-Host $line
    $global:Lines.Add($line)
}

Say "INFO" ("时间：" + (Get-Date).ToString("yyyy-MM-dd HH:mm:ss"))
Say "INFO" ("kit 目录：" + $Root)

# ---------- 1. 系统 ----------
try {
    $os = Get-CimInstance Win32_OperatingSystem
    $cs = Get-CimInstance Win32_ComputerSystem
    $cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
    Say "INFO" ("系统：" + $os.Caption.Trim() + " " + $os.Version + "，64 位：" + [Environment]::Is64BitOperatingSystem)
    Say "INFO" ("CPU：" + $cpu.Name + "（" + $cpu.NumberOfCores + " 核）；内存：" + [math]::Round($cs.TotalPhysicalMemory / 1GB, 1) + " GB")
} catch { Say "WARN" ("读取系统信息失败：" + $_.Exception.Message) }
Say "INFO" ("PowerShell：" + $PSVersionTable.PSVersion.ToString())

# ---------- 2. 管理员 ----------
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Say "PASS" "当前是管理员 PowerShell"
} else {
    Say "FAIL" "当前不是管理员：build.ps1 会直接拒绝。请开始菜单右键 ->「终端(管理员)」重开后再跑。"
}

# ---------- 3. 磁盘 ----------
try {
    $kitDrive = (Split-Path -Qualifier $Root).TrimEnd(":")
    $freeC = [math]::Round((Get-PSDrive C).Free / 1GB, 1)
    $freeKit = [math]::Round((Get-PSDrive $kitDrive).Free / 1GB, 1)
    Say "INFO" ("磁盘：C 盘剩余 " + $freeC + " GB；" + $kitDrive + " 盘剩余 " + $freeKit + " GB")
    if ($freeC -ge 6) { Say "PASS" "C 盘空间足够（>=6GB）" }
    else { Say "FAIL" ("C 盘不足：剩 " + $freeC + " GB，需要 >=6GB（VS/Windows SDK 必须装在 C 盘）") }
    if ($freeKit -ge 15) { Say "PASS" ($kitDrive + " 盘空间足够（>=15GB）") }
    else { Say "WARN" ($kitDrive + " 盘剩 " + $freeKit + " GB，建议 >=15GB（sidecar + cargo + VS 约 8-12GB）") }
} catch { Say "WARN" ("磁盘检查失败：" + $_.Exception.Message) }

# ---------- 4. kit 完整性 ----------
$need = @("build.ps1", "WAMX.spec", "tools\nsis-offline\nsis-3.13.zip",
          "tools\nsis-offline\nsis_tauri_utils.zip", "tools\nsis-offline\MicrosoftEdgeWebview2Setup.exe")
$missing = @()
foreach ($rel in $need) { if (-not (Test-Path (Join-Path $Root $rel))) { $missing += $rel } }
if ($missing.Count -eq 0) { Say "PASS" "kit 离线依赖齐全（NSIS / WebView2 / 构建脚本）" }
else { Say "FAIL" ("kit 不完整，缺：" + ($missing -join "、") + "（重新解压完整 zip；若是杀软隔离先在 Defender 里恢复）") }

# ---------- 5. 已装工具链 ----------
$py = $null
foreach ($cand in @("python", "py")) {
    $cmd = Get-Command $cand -ErrorAction SilentlyContinue
    if (-not $cmd) { continue }
    try {
        if ($cand -eq "py") { $v = & py -3.11 -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null }
        else { $v = & python -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null }
        if ($LASTEXITCODE -eq 0 -and ($v -eq "3.11" -or $v -eq "3.12")) { $py = "$cand（Python $v）"; break }
    } catch { }
}
if ($py) { Say "PASS" ("Python 已装：" + $py) }
else { Say "INFO" "Python 3.11/3.12 未装：build.ps1 会自动安装（首次构建的一部分）" }

$cargo = Get-Command cargo -ErrorAction SilentlyContinue
if ($cargo) { Say "PASS" ("Rust 已装：" + (& cargo --version)) }
else { Say "INFO" "Rust 未装：build.ps1 会通过 rsproxy 镜像自动安装（约 1-3 分钟）" }

$hasVC = $false
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
if (Test-Path $vswhere) {
    $vcPath = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath 2>$null
    if ($vcPath) { $hasVC = $true; Say "PASS" ("VS Build Tools C++ 已装：" + $vcPath) }
}
if (-not $hasVC) { Say "INFO" "VS Build Tools C++ 未装或未装到系统位置：build.ps1 会下载安装（3-5GB，20-40 分钟，占 C 盘约 4-6GB）" }

$node = Get-Command node -ErrorAction SilentlyContinue
if ($node) { Say "PASS" ("Node 已装：" + (& node --version)) }
else { Say "INFO" "Node 未装：build.ps1 会用 winget 安装（或改用 cargo 装 tauri-cli，较慢）" }

$winget = Get-Command winget -ErrorAction SilentlyContinue
if ($winget) { Say "INFO" "winget 可用（Python/Node 自动安装会用到）" }
else { Say "WARN" "winget 不可用：build.ps1 会改用官方安装器/镜像下载（可能更慢）" }

$ffmpeg = Join-Path $Root "tools\ffmpeg\win-amd64\ffmpeg.exe"
if (Test-Path $ffmpeg) { Say "PASS" "Windows ffmpeg 已放好（tools\ffmpeg\win-amd64）" }
else { Say "INFO" "Windows ffmpeg 未放：build.ps1 会尝试自动下载（约 150MB；失败时手动放进 tools\ffmpeg\win-amd64）" }

# ---------- 6. 网络（首次构建需要的主要下载源） ----------
function Test-Site([string]$label, [string]$url) {
    try {
        $req = [System.Net.HttpWebRequest]::Create($url)
        $req.Method = "HEAD"
        $req.Timeout = 12000
        $req.UserAgent = "WAMX-env-check"
        $resp = $req.GetResponse()
        $code = [int]$resp.StatusCode
        $resp.Close()
        Say "PASS" ("网络可达：" + $label + "（HTTP " + $code + "）")
    } catch [System.Net.WebException] {
        $code = 0
        if ($_.Exception.Response) { try { $code = [int]$_.Exception.Response.StatusCode } catch { } }
        if ($code -gt 0 -and $code -lt 500) { Say "PASS" ("网络可达：" + $label + "（HTTP " + $code + "）") }
        else { Say "WARN" ("网络不可达：" + $label + "（" + $_.Exception.Message + "）—— 首次构建会卡在依赖下载") }
    } catch { Say "WARN" ("网络检查失败：" + $label + "（" + $_.Exception.Message + "）") }
}
Test-Site "Rust/rustup 镜像 rsproxy.cn" "https://rsproxy.cn"
Test-Site "PyPI 清华镜像" "https://pypi.tuna.tsinghua.edu.cn/simple/"
Test-Site "ffmpeg 下载站 gyan.dev" "https://www.gyan.dev/ffmpeg/builds/"
Test-Site "Python 官网" "https://www.python.org"
Test-Site "Node 镜像 npmmirror" "https://registry.npmmirror.com"

# ---------- 7. 已有 WAMX 进程 / 端口 ----------
$busy = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
if ($busy) { Say "WARN" "本机 8765 端口已被占用（可能是旧 WAMX 在跑）：build.ps1 的 [9/9] 会自动结束旧 WAMX.exe/wamx-server.exe；仍失败就手动退出旧版再重跑。" }
else { Say "PASS" "8765 端口空闲" }

# ---------- 8. 写报告 ----------
$summary = @()
$summary += "WAMX Windows 构建机环境自检报告"
$summary += "（把本文件发回即可；不含任何密钥/密码）"
$summary += ""
$summary += $global:Lines
try {
    Set-Content -Path $Report -Value ($summary -join "`r`n") -Encoding UTF8
    Write-Host ""
    Write-Host ("环境自检完成，报告已写入：" + $Report) -ForegroundColor Green
    Write-Host "请把 env-report.txt（连同屏幕输出）发回；然后按指引运行 build.ps1 做首次构建。" -ForegroundColor Yellow
} catch {
    Write-Host ("写报告失败（不影响构建）：" + $_.Exception.Message) -ForegroundColor Yellow
}
exit 0
