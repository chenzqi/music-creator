@echo off
chcp 65001 >nul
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
  echo [谱梦师] 没有找到带 numpy 和 Pillow 的 Python。
  echo 请先在该 Python 环境里执行：
  echo     pip install -r requirements.txt
  echo 或者直接安装 Python 3.10+ 后再运行本脚本。
  pause
  exit /b 1
)

echo [谱梦师 MuseSmith] 正在启动本地服务...
echo 浏览器会自动打开 http://127.0.0.1:8420 ；关闭本窗口即可停止服务。
"%PY%" app.py --port 8420 %*
if errorlevel 1 pause
endlocal
