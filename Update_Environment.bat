@echo off
setlocal
pushd "%~dp0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1" -Update
set "GEOCRAFT_RESULT=%ERRORLEVEL%"
popd
pause
exit /b %GEOCRAFT_RESULT%
