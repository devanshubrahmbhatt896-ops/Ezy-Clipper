@echo off
setlocal
cd /d "%~dp0"
echo [MIGRATION NOTICE] "run-clipper.cmd" is a legacy launcher. Forwarding to Ezy-Clipper...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-ezy-clipper.ps1" -Production %*
if %ERRORLEVEL% neq 0 (
    echo.
    echo [ERROR] Ezy-Clipper failed to start. Review messages above.
    pause
)
