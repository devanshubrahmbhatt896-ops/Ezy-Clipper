@echo off
setlocal
cd /d "%~dp0"
echo ============================================================
echo  Ezy-Clipper - Environment and Prerequisites Verifier
echo ============================================================
if exist "%~dp0scripts\verify-ezy-clipper-environment.ps1" (
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\verify-ezy-clipper-environment.ps1" %*
) else if exist "%~dp0verify-ezy-clipper-environment.ps1" (
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0verify-ezy-clipper-environment.ps1" %*
) else (
    echo [ERROR] Could not find verify-ezy-clipper-environment.ps1
    pause
    exit /b 1
)
