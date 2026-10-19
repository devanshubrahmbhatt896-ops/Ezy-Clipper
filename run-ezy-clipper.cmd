@echo off
setlocal
cd /d "%~dp0"
echo ============================================================
echo  Starting Ezy-Clipper (Single-Process Desktop Server)...
echo ============================================================
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-ezy-clipper.ps1" -Production %*
if %ERRORLEVEL% neq 0 (
    echo.
    echo [ERROR] Ezy-Clipper failed to start. Review messages above.
    pause
)
