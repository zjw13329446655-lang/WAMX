@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_jianying_preview.ps1"
set "result=%errorlevel%"
if not "%result%"=="0" echo Build incomplete. Keep the first error and the output path.
pause
exit /b %result%
