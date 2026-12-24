@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
set "PY=runtime\python.exe"
if not exist "%PY%" set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" goto :failed
"%PY%" -X utf8 -B mcp_server.py --configure-media
if errorlevel 1 goto :failed
popd
pause
exit /b 0
:failed
echo 请完整解压免安装包并检查目录写入权限。也可用 Settings.cmd 手动配置。
popd
pause
exit /b 1
