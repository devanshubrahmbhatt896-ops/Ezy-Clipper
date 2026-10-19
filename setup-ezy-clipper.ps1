<#
.SYNOPSIS
    Automated initial environment setup and prerequisite installer helper for Ezy-Clipper.
.DESCRIPTION
    Checks system Python, creates backend\.venv if missing, installs Python requirements,
    and runs full preflight diagnostics.
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " Ezy-Clipper - First-Run Environment Setup (v0.2.0)" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "Project Root : $ScriptDir" -ForegroundColor Gray

# 1. Check for Python in PATH
$systemPython = Get-Command python -ErrorAction SilentlyContinue
if (-not $systemPython) {
    $systemPython = Get-Command py -ErrorAction SilentlyContinue
}

if (-not $systemPython) {
    Write-Host "`n[ERROR] Python was not found in system PATH." -ForegroundColor Red
    Write-Host "        Ezy-Clipper requires Python 3.10+ (64-bit)." -ForegroundColor Yellow
    Write-Host "        To install via Windows Package Manager, run:" -ForegroundColor White
    Write-Host "        winget install Python.Python.3.14" -ForegroundColor Cyan
    Write-Host "        Then restart your PowerShell terminal and re-run this setup." -ForegroundColor Gray
    exit 1
}

$pyVer = & $systemPython.Source -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')" 2>$null
$pyMajor = & $systemPython.Source -c "import sys; print(sys.version_info.major)" 2>$null
$pyMinor = & $systemPython.Source -c "import sys; print(sys.version_info.minor)" 2>$null

if ([int]$pyMajor -lt 3 -or [int]$pyMinor -lt 10) {
    Write-Host "`n[ERROR] Detected Python $pyVer, which is below the minimum required version 3.10." -ForegroundColor Red
    Write-Host "        To install Python 3.14 x64, run: winget install Python.Python.3.14" -ForegroundColor Yellow
    exit 1
}
Write-Host "[OK] Detected Python $pyVer ($($systemPython.Source))" -ForegroundColor Green

# 2. Check for FFmpeg / FFprobe
$ffmpegCmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
$ffprobeCmd = Get-Command ffprobe -ErrorAction SilentlyContinue
if (-not $ffmpegCmd -or -not $ffprobeCmd) {
    Write-Host "`n[WARN] FFmpeg or FFprobe was not detected in system PATH." -ForegroundColor Yellow
    Write-Host "       Ezy-Clipper requires FFmpeg for video processing and rendering." -ForegroundColor Yellow
    Write-Host "       To install via Windows Package Manager, run:" -ForegroundColor White
    Write-Host "       winget install Gyan.FFmpeg" -ForegroundColor Cyan
    Write-Host "       (You may proceed with setup, but media rendering will require FFmpeg)." -ForegroundColor Gray
} else {
    Write-Host "[OK] FFmpeg verified: $($ffmpegCmd.Source)" -ForegroundColor Green
}

# 3. Setup Backend Virtual Environment
$BackendDir = Join-Path $ScriptDir "backend"
$VenvDir = Join-Path $BackendDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "`nCreating Python virtual environment in backend\.venv..." -ForegroundColor Cyan
    & $systemPython.Source -m venv "$VenvDir"
    if (-not (Test-Path $VenvPython)) {
        Write-Host "[ERROR] Failed to create virtual environment at $VenvDir." -ForegroundColor Red
        exit 1
    }
    Write-Host "[OK] Virtual environment created successfully." -ForegroundColor Green
} else {
    Write-Host "[OK] Existing virtual environment found at backend\.venv." -ForegroundColor Green
}

# 4. Install / Verify Requirements
$ReqFile = Join-Path $BackendDir "requirements.txt"
if (Test-Path $ReqFile) {
    Write-Host "`nInstalling / verifying Python dependencies from backend\requirements.txt..." -ForegroundColor Cyan
    & "$VenvPython" -m pip install --upgrade pip --quiet
    & "$VenvPython" -m pip install -r "$ReqFile" --quiet
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[ERROR] pip install failed with exit code $LASTEXITCODE." -ForegroundColor Red
        exit 1
    }
    Write-Host "[OK] Python dependencies verified." -ForegroundColor Green
} else {
    Write-Host "[WARN] backend\requirements.txt not found." -ForegroundColor Yellow
}

# 5. Run Preflight Diagnostics
Write-Host "`nRunning Ezy-Clipper Preflight Diagnostics..." -ForegroundColor Cyan
$preflightScript = Join-Path $ScriptDir "start-ezy-clipper.ps1"
if (Test-Path $preflightScript) {
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$preflightScript" -CheckOnly -Production
}

Write-Host "`n============================================================" -ForegroundColor Cyan
Write-Host " Ezy-Clipper Setup Complete!" -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "To launch Ezy-Clipper in production mode:" -ForegroundColor White
Write-Host "  Double-click : run-ezy-clipper.cmd" -ForegroundColor Yellow
Write-Host "  Or in PowerShell : .\start-ezy-clipper.ps1 -Production" -ForegroundColor Yellow
Write-Host "============================================================" -ForegroundColor Cyan
