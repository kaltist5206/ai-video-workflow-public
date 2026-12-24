@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
set "PY=runtime\python.exe"
if not exist "%PY%" set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" goto :failed
"%PY%" -X utf8 -B mcp_server.py --transport streamable-http
if errorlevel 1 goto :failed
popd
exit /b 0
:failed
echo 请确认免安装包已全部解压。源码版请先双击 Start.cmd 安装依赖。
popd
pause
exit /b 1
