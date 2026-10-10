<#
.SYNOPSIS
    Stops local Clipper AI development services (Uvicorn backend on port 8000 and Vite dev server on port 5173).
.DESCRIPTION
    Identifies and gracefully stops processes listening on port 8000 and 5173.
#>
[CmdletBinding()]
param(
    [switch]$Force
)

Write-Host "Stopping Clipper AI local services..." -ForegroundColor Cyan

function Stop-PortProcess([int]$port, [string]$name) {
    try {
        $connections = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
        if ($connections) {
            foreach ($conn in $connections) {
                $procId = $conn.OwningProcess
                if ($procId -gt 0) {
                    $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
                    if ($proc) {
                        Write-Host "Stopping $name (PID: $procId, Name: $($proc.ProcessName))..." -ForegroundColor Yellow
                        Stop-Process -Id $procId -Force
                        Write-Host "[OK] Stopped $name on port $port." -ForegroundColor Green
                    }
                }
            }
        } else {
            Write-Host "[INFO] No process listening on port $port ($name)." -ForegroundColor Gray
        }
    } catch {
        Write-Host "[WARN] Could not stop process on port ${port}: $_" -ForegroundColor Yellow
    }
}

Stop-PortProcess 8000 "FastAPI Backend"
Stop-PortProcess 5173 "Vite Frontend"

Write-Host "Done." -ForegroundColor Cyan
