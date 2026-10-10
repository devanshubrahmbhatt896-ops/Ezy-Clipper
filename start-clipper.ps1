<#
.SYNOPSIS
    Starts Clipper AI local development services (FastAPI Backend + Vite Frontend).
.DESCRIPTION
    Verifies system prerequisites, local environment, and available ports before
    launching FastAPI on 127.0.0.1:8000 and Vite on 127.0.0.1:5173.
.PARAMETER CheckOnly
    If specified, performs preflight environment checks and exits without starting services.
.PARAMETER NoBrowser
    Do not automatically open the default web browser upon startup.
#>
[CmdletBinding()]
param(
    [switch]$CheckOnly,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " Clipper AI  Local MVP Startup" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "Project Root : $ScriptDir" -ForegroundColor Gray

# 1. Directory and file validation
$BackendDir = Join-Path $ScriptDir "backend"
$FrontendDir = Join-Path $ScriptDir "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$NodeModules = Join-Path $FrontendDir "node_modules"

if (-not (Test-Path (Join-Path $BackendDir "app\main.py"))) {
    Write-Host "[ERROR] backend/app/main.py not found. Are you running from the project root?" -ForegroundColor Red
    exit 1
}

if (-not (Test-Path (Join-Path $FrontendDir "package.json"))) {
    Write-Host "[ERROR] frontend/package.json not found." -ForegroundColor Red
    exit 1
}

# 2. Check virtual environment
if (-not (Test-Path $VenvPython)) {
    Write-Host "[ERROR] Backend virtual environment not found at backend\.venv." -ForegroundColor Red
    Write-Host "        Please create and activate it, then install dependencies:" -ForegroundColor Yellow
    Write-Host "        cd backend && python -m venv .venv && .\.venv\Scripts\Activate.ps1 && pip install -r requirements.txt" -ForegroundColor Yellow
    exit 1
}

# 3. Check Node.js and frontend dependencies
try {
    $nodeVersion = & node --version 2>$null
    Write-Host "[OK] Node.js detected: $nodeVersion" -ForegroundColor Green
} catch {
    Write-Host "[ERROR] Node.js is not found in PATH. Please install Node.js (v18+) to run the frontend." -ForegroundColor Red
    exit 1
}

if (-not (Test-Path $NodeModules)) {
    Write-Host "[ERROR] frontend/node_modules not found." -ForegroundColor Red
    Write-Host "        Please install frontend dependencies:" -ForegroundColor Yellow
    Write-Host "        cd frontend && npm install" -ForegroundColor Yellow
    exit 1
}

# 4. Check FFmpeg and FFprobe
try {
    $null = & ffmpeg -version 2>$null
    $null = & ffprobe -version 2>$null
    Write-Host "[OK] FFmpeg and FFprobe detected in PATH." -ForegroundColor Green
} catch {
    Write-Host "[WARN] FFmpeg or FFprobe was not detected in PATH." -ForegroundColor Yellow
    Write-Host "       Video validation and rendering require FFmpeg/FFprobe to be installed." -ForegroundColor Yellow
}

# Preflight check only
if ($CheckOnly) {
    Write-Host "`nAll preflight checks completed successfully." -ForegroundColor Green
    exit 0
}

# 5. Check if ports are already listening to avoid duplicate server instances
function Test-PortInUse([int]$port) {
    try {
        $conn = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
        return ($null -ne $conn)
    } catch {
        return $false
    }
}

$backendPortBusy = Test-PortInUse 8000
$frontendPortBusy = Test-PortInUse 5173

if ($backendPortBusy) {
    Write-Host "[WARN] Port 8000 is already in use. A FastAPI instance may already be running." -ForegroundColor Yellow
    Write-Host "       Check existing terminals or run .\stop-clipper.ps1 to terminate." -ForegroundColor Yellow
}

if ($frontendPortBusy) {
    Write-Host "[WARN] Port 5173 is already in use. A Vite dev server may already be running." -ForegroundColor Yellow
    Write-Host "       Check existing terminals or run .\stop-clipper.ps1 to terminate." -ForegroundColor Yellow
}

if ($backendPortBusy -and $frontendPortBusy) {
    Write-Host "`nBoth services appear to already be running:" -ForegroundColor Cyan
    Write-Host "  Backend API   : http://127.0.0.1:8000" -ForegroundColor White
    Write-Host "  API Docs      : http://127.0.0.1:8000/docs" -ForegroundColor White
    Write-Host "  Health Status : http://127.0.0.1:8000/api/health" -ForegroundColor White
    Write-Host "  Frontend App  : http://127.0.0.1:5173" -ForegroundColor White
    Write-Host "`nIf you wish to restart, run .\stop-clipper.ps1 first." -ForegroundColor Gray
    exit 0
}

Write-Host "`nLaunching Clipper AI local services..." -ForegroundColor Cyan

# 6. Launch Backend in a separate visible PowerShell window if not already busy
if (-not $backendPortBusy) {
    $backendCmd = "Set-Location '$BackendDir'; & '$VenvPython' -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"
    Start-Process powershell.exe -ArgumentList "-NoExit", "-Command", "$backendCmd" -WindowStyle Normal
    Write-Host "[STARTED] Backend process launched on http://127.0.0.1:8000" -ForegroundColor Green
}

# 7. Launch Frontend in a separate visible PowerShell window if not already busy
if (-not $frontendPortBusy) {
    $frontendCmd = "Set-Location '$FrontendDir'; npm run dev -- --host 127.0.0.1 --port 5173"
    Start-Process powershell.exe -ArgumentList "-NoExit", "-Command", "$frontendCmd" -WindowStyle Normal
    Write-Host "[STARTED] Frontend dev server launched on http://127.0.0.1:5173" -ForegroundColor Green
}

Write-Host "`n============================================================" -ForegroundColor Cyan
Write-Host " Clipper AI Services Ready" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Frontend Dashboard : http://127.0.0.1:5173" -ForegroundColor White
Write-Host "  Backend API        : http://127.0.0.1:8000" -ForegroundColor White
Write-Host "  API Docs (Swagger) : http://127.0.0.1:8000/docs" -ForegroundColor White
Write-Host "  Health Check       : http://127.0.0.1:8000/api/health" -ForegroundColor White
Write-Host "------------------------------------------------------------" -ForegroundColor Gray
Write-Host " To stop services: Close the spawned terminal windows or run:" -ForegroundColor Gray
Write-Host "   .\stop-clipper.ps1" -ForegroundColor Yellow
Write-Host "============================================================" -ForegroundColor Cyan

if (-not $NoBrowser) {
    Start-Sleep -Seconds 2
    Start-Process "http://127.0.0.1:5173"
}
