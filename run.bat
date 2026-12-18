@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"

rem ---- Find a Python interpreter with numpy + Pillow ----
set "PY="
where python >nul 2>nul
if not errorlevel 1 (
  python -c "import numpy, PIL" >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  if exist "%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" (
    "%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" -c "import numpy, PIL" >nul 2>nul
    if not errorlevel 1 set "PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
  )
)
if not defined PY (
  echo [MuseSmith] Python with numpy and Pillow was not found.
  echo Please install Python 3.10+ and run: pip install -r requirements.txt
  echo Or use the bundled DSH Python runtime on this machine if available.
  pause
  exit /b 1
)

echo [MuseSmith] Starting local server at http://127.0.0.1:8420/ ...
echo Keep this window open while using the app. Close it or press Ctrl+C to stop.
"%PY%" app.py --port 8420 %*
if errorlevel 1 pause
endlocal
