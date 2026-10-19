<#
.SYNOPSIS
    Stops local Ezy-Clipper development services (Uvicorn backend on port 8000 and Vite dev server on port 5173).
.DESCRIPTION
    Identifies and safely terminates only Ezy-Clipper processes listening on ports 8000 and 5173,
    protecting unrelated user processes.
.PARAMETER Force
    If specified, terminates any process listening on the target ports regardless of process ownership verification.
#>
[CmdletBinding()]
param(
    [switch]$Force
)

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " Ezy-Clipper  Shutdown" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

function Stop-PortProcess([int]$port, [string]$name) {
    try {
        $connections = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
        if ($connections) {
            foreach ($conn in $connections) {
                $procId = $conn.OwningProcess
                if ($procId -gt 0) {
                    $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
                    if ($proc) {
                        # Protect unrelated processes: verify command line matches Ezy-Clipper workspace or server
                        $isClipperProcess = $false
                        $cmdLine = ""
                        try {
                            $cim = Get-CimInstance Win32_Process -Filter "ProcessId = $procId" -ErrorAction SilentlyContinue
                            if ($cim -and $cim.CommandLine) {
                                $cmdLine = $cim.CommandLine
                                if ($cmdLine -match "app\.main:app" -or $cmdLine -match "uvicorn" -or $cmdLine -match "Clipper Ai" -or $cmdLine -match "Ezy-Clipper" -or $cmdLine -match "vite") {
                                    $isClipperProcess = $true
                                }
                            }
                        } catch {
                            $isClipperProcess = $false
                        }

                        $allowedNames = @('python', 'node', 'uvicorn')
                        if (($proc.ProcessName.ToLower() -in $allowedNames -and $isClipperProcess) -or $Force) {
                            Write-Host "Stopping $name (PID: $procId, Name: $($proc.ProcessName))..." -ForegroundColor Yellow
                            # Terminate child processes first if any
                            $children = Get-CimInstance Win32_Process -Filter "ParentProcessId = $procId" -ErrorAction SilentlyContinue
                            if ($children) {
                                foreach ($child in $children) {
                                    Stop-Process -Id $child.ProcessId -Force -ErrorAction SilentlyContinue
                                }
                            }
                            Stop-Process -Id $procId -Force
                            Write-Host "[OK] Stopped $name on port $port." -ForegroundColor Green
                        } else {
                            Write-Host "[WARN] Process listening on port $port is '$($proc.ProcessName)' (PID: $procId), not verified as a Ezy-Clipper process. Skipping termination to protect unrelated software." -ForegroundColor Yellow
                            if ($cmdLine) {
                                Write-Host "       Command line: $cmdLine" -ForegroundColor Gray
                            }
                            Write-Host "       To force terminate this specific process, run: .\stop-ezy-clipper.ps1 -Force" -ForegroundColor Gray
                        }
                    }
                }
            }
        } else {
            Write-Host "[INFO] No process listening on port $port ($name)." -ForegroundColor Gray
        }
    } catch {
        Write-Host "[WARN] Could not inspect process on port ${port}: $_" -ForegroundColor Yellow
    }
}

Stop-PortProcess 8000 "FastAPI Backend"
Stop-PortProcess 5173 "Vite Frontend"

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " Ezy-Clipper Shutdown Complete" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
