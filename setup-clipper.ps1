<#
.SYNOPSIS
    Backward compatibility wrapper for Ezy-Clipper setup script.
#>
[CmdletBinding()]
param()
Write-Host "[MIGRATION NOTICE] setup-clipper.ps1 is a legacy setup script. Forwarding to setup-ezy-clipper.ps1..." -ForegroundColor Yellow
$targetScript = Join-Path $PSScriptRoot "setup-ezy-clipper.ps1"
& $targetScript @PSBoundParameters
