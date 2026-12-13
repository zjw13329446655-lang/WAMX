@echo off
setlocal
rem WAMX portable build for Windows x64.
rem Requires: Python 3.11 x64, and ffmpeg.exe + ffprobe.exe in tools\ffmpeg\win-amd64
cd /d "%~dp0.."

echo [1/5] create venv
if not exist .venv (
  py -3.11 -m venv .venv
  if errorlevel 1 py -3 -m venv .venv
  if errorlevel 1 goto :err
)
call .venv\Scripts\activate.bat

echo [2/5] install dependencies
python -m pip install -U pip wheel
if errorlevel 1 goto :err
pip install -e . pyinstaller
if errorlevel 1 goto :err

echo [3/5] check ffmpeg
if not exist tools\ffmpeg\win-amd64\ffmpeg.exe goto :noffmpeg
if not exist tools\ffmpeg\win-amd64\ffprobe.exe goto :noffmpeg
tools\ffmpeg\win-amd64\ffmpeg.exe -version >nul 2>&1
if errorlevel 1 goto :badffmpeg
echo       ffmpeg OK

rem v4.63: subtitle ASR needs a local whisper model under models\.
rem Build still succeeds without it, but 字幕功能 will be unavailable on the target machine.
set MODEL_OK=0
if exist models\whisper-medium\model.bin set MODEL_OK=1
if exist models\whisper-small\model.bin set MODEL_OK=1
if "%MODEL_OK%"=="0" echo       WARNING: no whisper model in models\ - subtitle ASR will be disabled
if "%MODEL_OK%"=="1" echo       whisper model OK

rem pyinstaller wipes dist\WAMX - keep the test library across rebuilds
if exist "dist\WAMX\library" (
  if exist "library_backup" rmdir /S /Q "library_backup"
  move "dist\WAMX\library" "library_backup" >nul
  echo       library backed up
)

echo [4/5] pyinstaller
pyinstaller --noconfirm --clean WAMX.spec
if errorlevel 1 goto :err

echo [5/5] assemble portable folder
if not exist dist\WAMX\web xcopy /E /I /Y web dist\WAMX\web >nul
if not exist dist\WAMX\tools xcopy /E /I /Y tools dist\WAMX\tools >nul
rem v4.63: copy whisper model next to the exe (large: medium ~1.4 GB)
if not exist dist\WAMX\models mkdir dist\WAMX\models
if exist models\whisper-medium\model.bin xcopy /E /I /Y models\whisper-medium dist\WAMX\models\whisper-medium >nul
if exist models\whisper-small\model.bin xcopy /E /I /Y models\whisper-small dist\WAMX\models\whisper-small >nul
if not exist dist\WAMX\library mkdir dist\WAMX\library
if not exist dist\WAMX\output mkdir dist\WAMX\output

if exist "library_backup" (
  if exist "dist\WAMX\library" rmdir /S /Q "dist\WAMX\library"
  move "library_backup" "dist\WAMX\library" >nul
  echo       library restored
)

echo.
echo DONE - run: dist\WAMX\WAMX.exe
pause
goto :eof

:noffmpeg
echo.
echo ERROR: tools\ffmpeg\win-amd64 needs BOTH ffmpeg.exe and ffprobe.exe
echo Get a STATIC Windows build, then copy bin\ffmpeg.exe and bin\ffprobe.exe there:
echo   https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip
echo   https://github.com/BtbN/FFmpeg-Builds/releases
goto :err

:badffmpeg
echo.
echo ERROR: ffmpeg.exe exists but cannot run. Common causes:
echo   1. wrong platform - a macOS or Linux binary was copied instead
echo   2. shared build without its DLLs - use a static build
echo   3. truncated download - ffmpeg.exe should be 60 MB or larger
goto :err

:err
echo.
echo BUILD FAILED - see the message above
pause
exit /b 1
