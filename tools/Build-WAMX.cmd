@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONPATH="
set "PYTHONHOME="
set "RUNNER=windows_build.py"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -u "%RUNNER%"
  goto finish
)
if exist "..\WAMX-tauri-windows-kit\.venv\Scripts\python.exe" (
  "..\WAMX-tauri-windows-kit\.venv\Scripts\python.exe" -u "%RUNNER%"
  goto finish
)
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
  "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" -u "%RUNNER%"
  goto finish
)
py -3.11 -V >nul 2>&1
if not errorlevel 1 (
  py -3.11 -u "%RUNNER%"
  goto finish
)
python -u "%RUNNER%"
:finish
set "result=%errorlevel%"
if not "%result%"=="0" echo Build incomplete. If there is no report in out, please return a photo of this window.
pause
exit /b %result%
