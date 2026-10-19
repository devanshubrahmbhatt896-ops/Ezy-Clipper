@echo off
setlocal
cd /d "%~dp0"
echo [MIGRATION NOTICE] "stop-clipper.cmd" is a legacy shutdown script. Forwarding to Ezy-Clipper...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop-ezy-clipper.ps1" %*
if %ERRORLEVEL% neq 0 (
    echo.
    echo [ERROR] Clean shutdown encountered an error.
    pause
)
