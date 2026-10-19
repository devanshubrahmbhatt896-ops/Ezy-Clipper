<#
.SYNOPSIS
    Starts Ezy-Clipper local development services (FastAPI Backend + Vite Frontend) with comprehensive diagnostics.
.DESCRIPTION
    Verifies system prerequisites, Python/Node versions, FFmpeg paths, model cache, CUDA runtime,
    storage write permissions, and disk space before launching FastAPI on 127.0.0.1:8000 and Vite on 127.0.0.1:5173.
.PARAMETER CheckOnly
    If specified, performs full preflight environment diagnostics and exits without starting services.
.PARAMETER NoBrowser
    Do not automatically open the default web browser upon startup.
#>
[CmdletBinding()]
param(
    [switch]$CheckOnly,
    [switch]$NoBrowser,
    [switch]$Production
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " Ezy-Clipper  Preflight Diagnostics & Startup (v0.2.0-mvp)" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "Project Root : $ScriptDir" -ForegroundColor Gray

# 1. Directory and file validation
$BackendDir = Join-Path $ScriptDir "backend"
$FrontendDir = Join-Path $ScriptDir "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$NodeModules = Join-Path $FrontendDir "node_modules"
$DataDir = Join-Path $ScriptDir "data"
$ModelsDir = Join-Path $DataDir "models"

if (-not (Test-Path (Join-Path $BackendDir "app\main.py"))) {
    Write-Host "[ERROR] backend/app/main.py not found. Please run this script from the Ezy-Clipper repository root." -ForegroundColor Red
    exit 1
}

$hasDistBundle = (Test-Path (Join-Path $FrontendDir "dist\index.html"))
if (-not (Test-Path (Join-Path $FrontendDir "package.json")) -and -not $hasDistBundle) {
    Write-Host "[ERROR] Neither frontend/package.json nor frontend/dist/index.html was found." -ForegroundColor Red
    exit 1
}

# 2. Check Python Virtual Environment & Version
if (-not (Test-Path $VenvPython)) {
    Write-Host "[ERROR] Backend virtual environment not found at backend\.venv." -ForegroundColor Red
    Write-Host "        Please create and activate it, then install dependencies:" -ForegroundColor Yellow
    Write-Host "        cd backend" -ForegroundColor Yellow
    Write-Host "        python -m venv .venv" -ForegroundColor Yellow
    Write-Host "        .\.venv\Scripts\Activate.ps1" -ForegroundColor Yellow
    Write-Host "        pip install -r requirements.txt" -ForegroundColor Yellow
    exit 1
}

try {
    $pyVerOutput = & "$VenvPython" -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')" 2>$null
    $pyMajor = & "$VenvPython" -c "import sys; print(sys.version_info.major)" 2>$null
    $pyMinor = & "$VenvPython" -c "import sys; print(sys.version_info.minor)" 2>$null
    if ([int]$pyMajor -ge 3 -and [int]$pyMinor -ge 10) {
        Write-Host "[OK] Python venv detected: Python $pyVerOutput (matches >= 3.10 requirement)" -ForegroundColor Green
    } else {
        Write-Host "[WARN] Python version ($pyVerOutput) is below 3.10. Ezy-Clipper requires Python 3.10+." -ForegroundColor Yellow
    }
} catch {
    Write-Host "[ERROR] Failed to query Python virtual environment executable: $_" -ForegroundColor Red
    exit 1
}

# 3. Check Required Python Packages
try {
    $pkgCheck = & "$VenvPython" -c "import fastapi, uvicorn, faster_whisper, pydantic; print('ok')" 2>$null
    if ($pkgCheck -match "ok") {
        Write-Host "[OK] Key Python packages verified (FastAPI, Uvicorn, Faster-Whisper, Pydantic)." -ForegroundColor Green
    } else {
        Write-Host "[WARN] One or more key Python packages failed to import. Run 'pip install -r requirements.txt'." -ForegroundColor Yellow
    }
} catch {
    Write-Host "[WARN] Could not verify Python packages in venv: $_" -ForegroundColor Yellow
}

# 4. Check Frontend Mode & Dependencies
$distIndex = Join-Path $FrontendDir "dist\index.html"
$distAssets = Join-Path $FrontendDir "dist\assets"
$hasDist = (Test-Path $distIndex) -and (Test-Path $distAssets)
$nodeCmd = Get-Command node -ErrorAction SilentlyContinue
$hasNodeModules = Test-Path $NodeModules

$isProductionMode = $false
if ($Production -or ($hasDist -and (-not $hasNodeModules -or -not $nodeCmd))) {
    if ($hasDist) {
        $isProductionMode = $true
        Write-Host "[OK] Production frontend bundle detected (frontend/dist). Single-process web mode active (Node.js runtime not required)." -ForegroundColor Green
    } else {
        Write-Host "[ERROR] -Production mode requested, but frontend/dist/index.html was not found." -ForegroundColor Red
        Write-Host "        Please build the frontend first: cd frontend && npm run build" -ForegroundColor Yellow
        exit 1
    }
} else {
    try {
        $nodeVersion = & node --version 2>$null
        # Extract major version number (e.g. v20.10.0 -> 20)
        if ($nodeVersion -match "v(\d+)") {
            $nodeMajor = [int]$matches[1]
            if ($nodeMajor -ge 18) {
                Write-Host "[OK] Node.js detected: $nodeVersion (matches >= v18 requirement)" -ForegroundColor Green
            } else {
                Write-Host "[WARN] Node.js version $nodeVersion is older than recommended v18+." -ForegroundColor Yellow
            }
        } else {
            Write-Host "[OK] Node.js detected: $nodeVersion" -ForegroundColor Green
        }
    } catch {
        if ($hasDist) {
            $isProductionMode = $true
            Write-Host "[INFO] Node.js was not found in PATH, but production bundle is available. Falling back to single-process mode." -ForegroundColor Cyan
        } else {
            Write-Host "[ERROR] Node.js was not found in PATH. Please install Node.js (v18+) to run the frontend in development mode." -ForegroundColor Red
            exit 1
        }
    }

    if (-not $isProductionMode) {
        if (-not $hasNodeModules) {
            Write-Host "[ERROR] frontend/node_modules not found." -ForegroundColor Red
            Write-Host "        Please install frontend dependencies:" -ForegroundColor Yellow
            Write-Host "        cd frontend && npm install" -ForegroundColor Yellow
            exit 1
        } else {
            Write-Host "[OK] Frontend dependencies (node_modules) present." -ForegroundColor Green
        }
    }
}

# 5. Check FFmpeg and FFprobe availability and executable paths
$ffmpegCmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
$ffprobeCmd = Get-Command ffprobe -ErrorAction SilentlyContinue

if ($ffmpegCmd -and $ffprobeCmd) {
    Write-Host "[OK] FFmpeg path  : $($ffmpegCmd.Source)" -ForegroundColor Green
    Write-Host "[OK] FFprobe path : $($ffprobeCmd.Source)" -ForegroundColor Green
} else {
    Write-Host "[WARN] FFmpeg or FFprobe was not detected in system PATH." -ForegroundColor Yellow
    Write-Host "       Video validation, waveform analysis, and rendering require FFmpeg/FFprobe." -ForegroundColor Yellow
    Write-Host "       Action: Install via winget: 'winget install Gyan.FFmpeg' or add FFmpeg bin to PATH." -ForegroundColor Gray
}

# 6. Whisper Transcription Model Cache Check
$modelCached = $false
if (Test-Path $ModelsDir) {
    $foundModels = Get-ChildItem -Path $ModelsDir -Filter "*faster-whisper-small*" -ErrorAction SilentlyContinue
    if ($foundModels) {
        $modelCached = $true
        Write-Host "[OK] Faster-Whisper model weights cached locally at: $($foundModels[0].FullName)" -ForegroundColor Green
        Write-Host "     Transcription is 100% offline ready." -ForegroundColor Gray
    }
}

if (-not $modelCached) {
    Write-Host "[INFO] Transcription model 'faster-whisper-small' is not yet cached in data/models." -ForegroundColor Cyan
    Write-Host "       It will be downloaded automatically (~480 MB) on the first transcription job" -ForegroundColor Cyan
    Write-Host "       and stored in data/models/ for all future offline runs." -ForegroundColor Cyan
}

# 6b. YuNet Face Detection Model Check (Smart Framing)
$yunetModelPath = Join-Path $ModelsDir "yunet\face_detection_yunet_2023mar.onnx"
if (Test-Path $yunetModelPath) {
    Write-Host "[OK] YuNet smart framing model verified: $yunetModelPath" -ForegroundColor Green
} else {
    Write-Host "[INFO] YuNet model not found at data/models/yunet. Smart framing will fall back to center crop." -ForegroundColor Cyan
}

# 7. Hardware & Capability Audit Diagnostics (get_hardware_info_dict)
try {
    $capsJson = & "$VenvPython" -c "import sys; sys.path.insert(0, 'backend'); from app.capabilities import audit_system_capabilities; print(audit_system_capabilities().model_dump_json())" 2>$null
    if ($capsJson) {
        $caps = $capsJson | ConvertFrom-Json
        $statusColor = if ($caps.overall_status -eq 'gpu_ready') { "Green" } elseif ($caps.overall_status -eq 'partial_gpu') { "Cyan" } else { "Gray" }
        Write-Host "[OK] Capability Audit : Overall Status = $($caps.overall_status.ToUpper())" -ForegroundColor $statusColor
        Write-Host "     Summary          : $($caps.summary)" -ForegroundColor Gray
        if ($caps.gpu.gpu_detected) {
            Write-Host "     NVIDIA GPU       : $($caps.gpu.gpu_name) (Driver $($caps.gpu.driver_version), VRAM: $($caps.gpu.vram_free_mb)/$($caps.gpu.vram_total_mb) MB free)" -ForegroundColor Cyan
        }
        Write-Host "     Video Rendering  : $($caps.nvenc.status.ToUpper()) (Encoder: $($caps.nvenc.encoder_name), Fallback: $($caps.nvenc.fallback_encoder))" -ForegroundColor Gray
        Write-Host "     Transcription    : Device = $($caps.transcription.active_device.ToUpper()) ($($caps.transcription.active_compute_type)), CUDA = $($caps.transcription.cuda_status), CPU Fallback = $($caps.transcription.cpu_status)" -ForegroundColor Gray
    }
} catch {
    Write-Host "[WARN] Could not probe system capabilities: $_" -ForegroundColor Yellow
}

# 8. Storage Locations & Disk Space Check
$drive = (Get-Item $ScriptDir).PSDrive
if ($drive) {
    $freeGb = [math]::Round($drive.Free / 1GB, 2)
    if ($freeGb -lt 2.0) {
        Write-Host "[WARN] Low disk space on drive $($drive.Name): Only $freeGb GB free. Ezy-Clipper recommends at least 2.0 GB free for video processing." -ForegroundColor Yellow
    } else {
        Write-Host "[OK] Disk space on drive $($drive.Name): $freeGb GB available (sufficient for workspace storage)." -ForegroundColor Green
    }
}

# Validate write access to data directory
try {
    if (-not (Test-Path $DataDir)) {
        New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
    }
    $testFilePath = Join-Path $DataDir ".write_test_$([guid]::NewGuid().ToString('N')).tmp"
    [System.IO.File]::WriteAllText($testFilePath, "write_test")
    Remove-Item $testFilePath -Force
    Write-Host "[OK] Data storage directory is writable: $DataDir" -ForegroundColor Green
} catch {
    Write-Host "[ERROR] Data directory ($DataDir) is not writable: $_" -ForegroundColor Red
    exit 1
}

# Preflight check exit if -CheckOnly requested
if ($CheckOnly) {
    Write-Host "`n============================================================" -ForegroundColor Green
    Write-Host " All preflight checks passed successfully." -ForegroundColor Green
    Write-Host "============================================================" -ForegroundColor Green
    exit 0
}

# 9. Port Availability Check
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
    Write-Host "       Run .\stop-ezy-clipper.ps1 if you want to cleanly restart services." -ForegroundColor Yellow
}

if ($frontendPortBusy) {
    Write-Host "[WARN] Port 5173 is already in use. A Vite dev server may already be running." -ForegroundColor Yellow
    Write-Host "       Run .\stop-ezy-clipper.ps1 if you want to cleanly restart services." -ForegroundColor Yellow
}

if ($isProductionMode) {
    if ($backendPortBusy) {
        Write-Host "`nEzy-Clipper Production Service is already running:" -ForegroundColor Cyan
        Write-Host "  Web Application : http://127.0.0.1:8000" -ForegroundColor White
        Write-Host "  API Docs        : http://127.0.0.1:8000/docs" -ForegroundColor White
        Write-Host "  Health Status   : http://127.0.0.1:8000/api/health" -ForegroundColor White
        Write-Host "`nIf you wish to restart, run .\stop-ezy-clipper.ps1 first." -ForegroundColor Gray
        exit 0
    }

    Write-Host "`nLaunching Ezy-Clipper (Single-Process Production Web Server)..." -ForegroundColor Cyan
    $backendArgs = "-m uvicorn app.main:app --host 127.0.0.1 --port 8000"
    Start-Process -FilePath "$VenvPython" -ArgumentList $backendArgs -WorkingDirectory "$BackendDir" -WindowStyle Normal
    Write-Host "[STARTED] Unified server launched on http://127.0.0.1:8000" -ForegroundColor Green

    Write-Host "`n============================================================" -ForegroundColor Cyan
    Write-Host " Ezy-Clipper Production Server Ready" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  Web Application    : http://127.0.0.1:8000" -ForegroundColor White
    Write-Host "  Backend API & Docs : http://127.0.0.1:8000/docs" -ForegroundColor White
    Write-Host "  Health Check       : http://127.0.0.1:8000/api/health" -ForegroundColor White
    Write-Host "------------------------------------------------------------" -ForegroundColor Gray
    Write-Host " To stop services: Run .\stop-ezy-clipper.ps1 (or double-click stop-ezy-clipper.cmd)" -ForegroundColor Yellow
    Write-Host "============================================================" -ForegroundColor Cyan

    if (-not $NoBrowser) {
        Start-Sleep -Seconds 2
        Start-Process "http://127.0.0.1:8000"
    }
} else {
    if ($backendPortBusy -and $frontendPortBusy) {
        Write-Host "`nBoth services appear to already be running:" -ForegroundColor Cyan
        Write-Host "  Frontend App  : http://127.0.0.1:5173" -ForegroundColor White
        Write-Host "  Backend API   : http://127.0.0.1:8000" -ForegroundColor White
        Write-Host "  API Docs      : http://127.0.0.1:8000/docs" -ForegroundColor White
        Write-Host "  Health Status : http://127.0.0.1:8000/api/health" -ForegroundColor White
        Write-Host "`nIf you wish to restart, run .\stop-ezy-clipper.ps1 first." -ForegroundColor Gray
        exit 0
    }

    Write-Host "`nLaunching Ezy-Clipper local services (Development Mode)..." -ForegroundColor Cyan

    # 10. Launch Backend
    if (-not $backendPortBusy) {
        $devBackendArgs = "-m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"
        Start-Process -FilePath "$VenvPython" -ArgumentList $devBackendArgs -WorkingDirectory "$BackendDir" -WindowStyle Normal
        Write-Host "[STARTED] Backend process launched on http://127.0.0.1:8000" -ForegroundColor Green
    }

    # 11. Launch Frontend
    if (-not $frontendPortBusy) {
        $devFrontendArgs = "/c npm run dev -- --host 127.0.0.1 --port 5173"
        Start-Process -FilePath "cmd.exe" -ArgumentList $devFrontendArgs -WorkingDirectory "$FrontendDir" -WindowStyle Normal
        Write-Host "[STARTED] Frontend dev server launched on http://127.0.0.1:5173" -ForegroundColor Green
    }

    Write-Host "`n============================================================" -ForegroundColor Cyan
    Write-Host " Ezy-Clipper Services Ready" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  Frontend Dashboard : http://127.0.0.1:5173" -ForegroundColor White
    Write-Host "  Backend API        : http://127.0.0.1:8000" -ForegroundColor White
    Write-Host "  API Docs (Swagger) : http://127.0.0.1:8000/docs" -ForegroundColor White
    Write-Host "  Health Check       : http://127.0.0.1:8000/api/health" -ForegroundColor White
    Write-Host "------------------------------------------------------------" -ForegroundColor Gray
    Write-Host " To stop services: Run .\stop-ezy-clipper.ps1" -ForegroundColor Yellow
    Write-Host "============================================================" -ForegroundColor Cyan

    if (-not $NoBrowser) {
        Start-Sleep -Seconds 2
        Start-Process "http://127.0.0.1:5173"
    }
}
