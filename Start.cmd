@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
title AI Video Workflow
pushd "%~dp0" || goto :badpath
for %%F in (launch.py app.py requirements.txt .env.example microcourse_workflow_v1.json web\index.html workflow\engine.py workflow\media_tools.py) do if not exist "%%F" goto :incomplete
if exist "runtime\python.exe" goto :portable
if exist "runtime" goto :incomplete

echo 正在检查源码版运行环境...
set "PY=.venv\Scripts\python.exe"
if exist "%PY%" goto :packages
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" goto :localpy
py -3.12 -V >nul 2>&1
if not errorlevel 1 goto :pypath
python -c "import sys; sys.exit(sys.version_info[:2] != (3, 12))" >nul 2>&1
if errorlevel 1 goto :missingpy
python -m venv .venv
if errorlevel 1 goto :failed
goto :packages

:localpy
"%LOCALAPPDATA%\Programs\Python\Python312\python.exe" -m venv .venv
if errorlevel 1 goto :failed
goto :packages

:pypath
py -3.12 -m venv .venv
if errorlevel 1 goto :failed

:packages
echo 正在检查项目依赖，首次安装需要联网...
"%PY%" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto :failed
goto :run

:portable
for %%F in (runtime\python312.zip runtime\packages\uvicorn\__init__.py runtime\NotoSansSC-Regular.otf) do if not exist "%%F" goto :incomplete
if not defined MICROCOURSE_NO_BROWSER if exist "MicroCourse.exe" if exist "desktop.py" (
    start "" "%~dp0MicroCourse.exe"
    if not errorlevel 1 (
        popd
        exit /b 0
    )
)
set "PY=runtime\python.exe"

:run
"%PY%" -X utf8 -B "launch.py"
if errorlevel 1 goto :failed
popd
exit /b 0

:incomplete
echo 文件不完整。请先将整个 ZIP 全部解压，再双击 Start.cmd。
goto :failed

:missingpy
echo 源码版需要 Python 3.12。也可在 GitHub Releases 下载 Windows x64 免安装包。
:failed
echo 请查看上面的提示。免安装包下载地址
echo https://github.com/kaltist5206/ai-video-workflow-public/releases/latest
popd
pause
exit /b 1

:badpath
echo 无法进入项目文件夹，请将整个压缩包解压到可写目录。
pause
exit /b 1
