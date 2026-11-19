@echo off
setlocal
title GeoCraft Studio - Installation
pushd "%~dp0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1"
set "GEOCRAFT_RESULT=%ERRORLEVEL%"
if not "%GEOCRAFT_RESULT%"=="0" echo Installation fehlgeschlagen. Fehlermeldung oben beachten.
popd
pause
exit /b %GEOCRAFT_RESULT%
