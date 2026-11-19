@echo off
setlocal
pushd "%~dp0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\doctor.ps1"
set "GEOCRAFT_RESULT=%ERRORLEVEL%"
popd
pause
exit /b %GEOCRAFT_RESULT%
