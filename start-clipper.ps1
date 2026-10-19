<#
.SYNOPSIS
    Backward compatibility wrapper for Ezy-Clipper launcher.
#>
[CmdletBinding()]
param(
    [switch]$CheckOnly,
    [switch]$NoBrowser,
    [switch]$Production
)
Write-Host "[MIGRATION NOTICE] start-clipper.ps1 is a legacy launcher. Forwarding to start-ezy-clipper.ps1..." -ForegroundColor Yellow
$targetScript = Join-Path $PSScriptRoot "start-ezy-clipper.ps1"
& $targetScript @PSBoundParameters
