@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
if exist ".env" goto :edit
copy /-y ".env.example" ".env" >nul
if errorlevel 1 goto :failed
:edit
echo 保存后请关闭制作台窗口并重新启动 Start.cmd。请勿分享 .env 文件。
"%SystemRoot%\System32\notepad.exe" "%CD%\.env"
popd
exit /b 0
:failed
echo 无法创建 .env，请确认文件已全部解压且目录可写。
popd
pause
exit /b 1
