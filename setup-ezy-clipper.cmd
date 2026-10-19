@echo off
setlocal
cd /d "%~dp0"
echo ============================================================
echo  Ezy-Clipper - Initial Setup & Dependency Verification
echo ============================================================
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup-ezy-clipper.ps1" %*
if %ERRORLEVEL% neq 0 (
    echo.
    echo [ERROR] Setup encountered an issue. Review messages above.
    pause
) else (
    echo.
    echo Press any key to exit setup...
    pause >nul
)
