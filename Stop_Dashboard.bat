@echo off
setlocal
pushd "%~dp0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\stop.ps1"
set "GEOCRAFT_RESULT=%ERRORLEVEL%"
popd
if not "%GEOCRAFT_RESULT%"=="0" pause
exit /b %GEOCRAFT_RESULT%
