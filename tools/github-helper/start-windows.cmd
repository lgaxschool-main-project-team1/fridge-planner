@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0github-helper.ps1" %*
echo.
pause
endlocal
