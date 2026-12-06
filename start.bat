@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")

if not exist ".venv\Scripts\python.exe" (
    echo 首次运行：创建虚拟环境 .venv
    %PY% -m venv .venv || goto :error
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -e . || goto :error
)

".venv\Scripts\python.exe" -m ans_oplusbox %*
exit /b %errorlevel%

:error
echo.
echo 启动失败：请确认已安装 Python 3.11+（勾选 Add to PATH），再重新运行 start.bat
pause
exit /b 1
