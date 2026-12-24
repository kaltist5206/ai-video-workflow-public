@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
set "PY=runtime\python.exe"
if not exist "%PY%" set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" goto :failed
"%PY%" -X utf8 -B mcp_server.py --write-config
if errorlevel 1 goto :failed
echo 请把记事本中的配置复制到聊天客户端的 MCP 设置中。已有其他服务时请合并 mcpServers。
start "" notepad.exe "%CD%\MCP-config.json"
popd
exit /b 0
:failed
echo 请确认免安装包已全部解压。源码版请先双击 Start.cmd 安装依赖。
popd
pause
exit /b 1
