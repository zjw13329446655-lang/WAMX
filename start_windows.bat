@echo off
rem WAMX launcher (dev mode: uses .venv).
rem Packaged build: use dist\WAMX\WAMX.exe instead.
cd /d "%~dp0"
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe -m qcmix.serve
) else (
  echo Python venv not found. See docs for setup.
)
pause
