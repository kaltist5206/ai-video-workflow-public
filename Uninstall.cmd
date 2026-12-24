@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
if exist ".git" goto wrong
if not exist "uninstall.py" goto wrong
if not exist "runtime\python.exe" goto wrong
if not defined TEMP goto tempfailed
set "WORK=%TEMP%\ai-video-uninstall-%RANDOM%-%RANDOM%-%RANDOM%"
mkdir "%WORK%" 2>nul || goto tempfailed
set "FILES=python.exe python3.dll python312.dll python312.zip"
set "FILES=%FILES% vcruntime140.dll vcruntime140_1.dll"
set "FILES=%FILES% _ctypes.pyd libffi-8.dll _hashlib.pyd libcrypto-3.dll"
set "RC=1"
for %%F in (%FILES%) do (
    copy /b "runtime\%%F" "%WORK%\%%F" >nul || goto copyfailed
)
>"%WORK%\python312._pth" echo python312.zip
>>"%WORK%\python312._pth" echo .
"%WORK%\python.exe" -I -B -S -X utf8 "uninstall.py"
set "RC=%ERRORLEVEL%"
goto finish
:copyfailed
echo Cannot stage the runtime. Use the standalone removal tool.
:finish
if not defined WORK goto failed
if not defined FILES goto failed
for %%F in (%FILES% python312._pth) do if exist "%WORK%\%%F" del /q "%WORK%\%%F"
rmdir "%WORK%" 2>nul
if exist "%WORK%" echo Temporary files remain in "%WORK%"
if "%RC%"=="0" goto done
popd
pause
exit /b %RC%
:wrong
echo This tool needs the portable Windows installation, not the source folder.
goto failed
:tempfailed
echo Cannot create a temporary folder. Use the standalone removal tool.
:failed
popd
pause
exit /b 1
:done
pause
popd
rem Release the batch context first. Parse the path before the script disappears.
(goto) 2>nul & del /q "%~f0" && ver >nul
