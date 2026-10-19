<#
.SYNOPSIS
    Backward compatibility wrapper for Ezy-Clipper shutdown script.
#>
[CmdletBinding()]
param(
    [switch]$Force
)
Write-Host "[MIGRATION NOTICE] stop-clipper.ps1 is a legacy shutdown script. Forwarding to stop-ezy-clipper.ps1..." -ForegroundColor Yellow
$targetScript = Join-Path $PSScriptRoot "stop-ezy-clipper.ps1"
& $targetScript @PSBoundParameters
