<#
.SYNOPSIS
    Standalone environment verification tool for Ezy-Clipper pilot testers.
.DESCRIPTION
    Validates Windows architecture, Python 3.10+ (64-bit), Microsoft Visual C++ Runtime,
    FFmpeg/FFprobe availability, write permissions, port availability, and GPU acceleration.
    Exits with code 0 if all required checks pass, or code 1 if a critical prerequisite is missing.
.PARAMETER SimulateMissingFFmpeg
    Test flag to simulate missing FFmpeg.
.PARAMETER SimulateOldPython
    Test flag to simulate Python < 3.10.
.PARAMETER NonInteractive
    Disables the 'Press any key to continue' prompt on exit.
#>
[CmdletBinding()]
param(
    [switch]$SimulateMissingFFmpeg,
    [switch]$SimulateOldPython,
    [switch]$NonInteractive
)

$ErrorActionPreference = 'Continue'

$archBits = [string]([System.IntPtr]::Size * 8) + '-bit'
$osVersionStr = [System.Environment]::OSVersion.VersionString
$psVersionStr = $PSVersionTable.PSVersion.ToString()

Write-Host '============================================================' -ForegroundColor Cyan
Write-Host ' Ezy-Clipper — Standalone Environment Verification (v1.0.0)' -ForegroundColor Cyan
Write-Host '============================================================' -ForegroundColor Cyan
Write-Host ('Detected OS : ' + $osVersionStr + ' (' + $archBits + ')') -ForegroundColor Gray
Write-Host ('PowerShell  : ' + $psVersionStr) -ForegroundColor Gray
Write-Host ('Script Path : ' + $PSScriptRoot) -ForegroundColor Gray
Write-Host '------------------------------------------------------------' -ForegroundColor Gray

$results = @()
$failCount = 0
$warnCount = 0
$passCount = 0

function Record-Check {
    param(
        [string]$Name,
        [string]$Status, # PASS, WARN, FAIL, INFO
        [string]$Details,
        [string]$Resolution = ''
    )
    $script:results += [PSCustomObject]@{
        Name       = $Name
        Status     = $Status
        Details    = $Details
        Resolution = $Resolution
    }

    $color = switch ($Status) {
        'PASS' { 'Green' }
        'WARN' { 'Yellow' }
        'FAIL' { 'Red' }
        default { 'Cyan' }
    }

    Write-Host ('[' + $Status + '] ') -ForegroundColor $color -NoNewline
    Write-Host ($Name + ': ') -ForegroundColor White -NoNewline
    Write-Host $Details -ForegroundColor $color

    if ($Resolution -and ($Status -eq 'FAIL' -or $Status -eq 'WARN')) {
        Write-Host ('       Resolution: ' + $Resolution) -ForegroundColor Gray
    }

    if ($Status -eq 'FAIL') { $script:failCount++ }
    elseif ($Status -eq 'WARN') { $script:warnCount++ }
    elseif ($Status -eq 'PASS') { $script:passCount++ }
}

# ---------------------------------------------------------------------------
# 1. Operating System Architecture Check
# ---------------------------------------------------------------------------
$is64Bit = [System.Environment]::Is64BitOperatingSystem
$osVer = [System.Environment]::OSVersion.Version
if ($is64Bit -and $osVer.Major -ge 10) {
    Record-Check -Name 'Windows OS' -Status 'PASS' -Details ('64-bit Windows detected (' + $osVersionStr + ').')
} elseif ($is64Bit) {
    Record-Check -Name 'Windows OS' -Status 'WARN' -Details 'Windows version older than Windows 10 detected.' -Resolution 'Windows 10 or 11 (64-bit) is recommended for modern web components and GPU drivers.'
} else {
    Record-Check -Name 'Windows OS' -Status 'FAIL' -Details '32-bit Windows detected. Ezy-Clipper requires a 64-bit (x64) operating system.' -Resolution 'Install a 64-bit edition of Windows 10 or 11.'
}

# ---------------------------------------------------------------------------
# 2. Python Runtime Check
# ---------------------------------------------------------------------------
$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pyCmd) {
    $pyCmd = Get-Command py -ErrorAction SilentlyContinue
}

if ($SimulateOldPython) {
    Record-Check -Name 'Python Runtime' -Status 'FAIL' -Details 'Simulated: Python 3.8.0 detected (below 3.10 requirement).' -Resolution 'Install Python 3.10+ (64-bit): winget install Python.Python.3.14'
} elseif (-not $pyCmd) {
    Record-Check -Name 'Python Runtime' -Status 'FAIL' -Details 'Python was not found in system PATH.' -Resolution 'Install Python 3.10+ (64-bit): winget install Python.Python.3.14 (ensure Add to PATH is checked).'
} else {
    try {
        $pyInfo = & $pyCmd.Source -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}|{sys.maxsize > 2**32}')" 2>$null
        $parts = $pyInfo.Split('|')
        $pyVerStr = $parts[0]
        $pyIs64 = [bool]::Parse($parts[1])
        $verParts = $pyVerStr.Split('.')
        $major = [int]$verParts[0]
        $minor = [int]$verParts[1]

        if (-not $pyIs64) {
            Record-Check -Name 'Python Runtime' -Status 'FAIL' -Details ('Detected 32-bit Python (' + $pyVerStr + '). 64-bit Python is strictly required.') -Resolution 'Uninstall 32-bit Python and install 64-bit Python 3.10+: winget install Python.Python.3.14'
        } elseif ($major -eq 3 -and $minor -ge 10) {
            Record-Check -Name 'Python Runtime' -Status 'PASS' -Details ('Python ' + $pyVerStr + ' (64-bit) detected at ' + $pyCmd.Source + '.')
        } else {
            Record-Check -Name 'Python Runtime' -Status 'FAIL' -Details ('Python ' + $pyVerStr + ' detected. Ezy-Clipper requires Python 3.10 or higher.') -Resolution 'Upgrade Python: winget install Python.Python.3.14'
        }
    } catch {
        Record-Check -Name 'Python Runtime' -Status 'FAIL' -Details ('Failed to query Python executable: ' + $_.Exception.Message) -Resolution 'Verify your Python installation by running python --version in a terminal.'
    }
}

# ---------------------------------------------------------------------------
# 3. Microsoft Visual C++ Runtime Check
# ---------------------------------------------------------------------------
$vcInstalled = $false
$vcKeys = @(
    'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64',
    'HKLM:\SOFTWARE\WOW6432Node\Microsoft\VisualStudio\14.0\VC\Runtimes\x64'
)
foreach ($k in $vcKeys) {
    if (Test-Path $k) {
        $val = Get-ItemProperty -Path $k -Name 'Installed' -ErrorAction SilentlyContinue
        if ($val -and $val.Installed -eq 1) {
            $vcInstalled = $true
            break
        }
    }
}

if (-not $vcInstalled) {
    $sysDll = Join-Path $env:SystemRoot 'System32\vcruntime140.dll'
    if (Test-Path $sysDll) {
        $vcInstalled = $true
    }
}

if ($vcInstalled) {
    Record-Check -Name 'Visual C++ Runtime' -Status 'PASS' -Details 'Microsoft Visual C++ 2015-2022 x64 Redistributable detected.'
} else {
    Record-Check -Name 'Visual C++ Runtime' -Status 'WARN' -Details 'Visual C++ 2015-2022 x64 runtime could not be verified in registry.' -Resolution 'If speech recognition fails with missing DLL errors, run: winget install Microsoft.VCRedist.2015+.x64'
}

# ---------------------------------------------------------------------------
# 4. FFmpeg & FFprobe Check
# ---------------------------------------------------------------------------
$ffmpegCmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
$ffprobeCmd = Get-Command ffprobe -ErrorAction SilentlyContinue

if ($SimulateMissingFFmpeg) {
    Record-Check -Name 'FFmpeg Engine' -Status 'FAIL' -Details 'Simulated: FFmpeg not found.' -Resolution 'Install FFmpeg: winget install Gyan.FFmpeg (then restart your terminal).'
    Record-Check -Name 'FFprobe Engine' -Status 'FAIL' -Details 'Simulated: FFprobe not found.' -Resolution 'Install FFmpeg: winget install Gyan.FFmpeg'
} elseif ($ffmpegCmd -and $ffprobeCmd) {
    try {
        $ffmpegVer = (& $ffmpegCmd.Source -version 2>$null | Select-Object -First 1)
        Record-Check -Name 'FFmpeg Engine' -Status 'PASS' -Details ('FFmpeg detected: ' + $ffmpegVer)
        Record-Check -Name 'FFprobe Engine' -Status 'PASS' -Details ('FFprobe detected at ' + $ffprobeCmd.Source + '.')
    } catch {
        Record-Check -Name 'FFmpeg Engine' -Status 'FAIL' -Details ('FFmpeg found but failed to run: ' + $_.Exception.Message) -Resolution 'Reinstall FFmpeg via winget: winget install Gyan.FFmpeg'
    }
} else {
    if (-not $ffmpegCmd) {
        Record-Check -Name 'FFmpeg Engine' -Status 'FAIL' -Details 'ffmpeg was not found in system PATH.' -Resolution 'Install FFmpeg via winget: winget install Gyan.FFmpeg (then restart your terminal).'
    }
    if (-not $ffprobeCmd) {
        Record-Check -Name 'FFprobe Engine' -Status 'FAIL' -Details 'ffprobe was not found in system PATH.' -Resolution 'Install FFmpeg via winget: winget install Gyan.FFmpeg (then restart your terminal).'
    }
}

# ---------------------------------------------------------------------------
# 5. Application Directory & Storage Permissions Check
# ---------------------------------------------------------------------------
$appDir = (Get-Item $PSScriptRoot).Parent.FullName
if (-not $appDir -or -not (Test-Path $appDir)) {
    $appDir = (Get-Location).Path
}

$appWriteOk = $false
$testGuid1 = [System.Guid]::NewGuid().ToString('N').Substring(0,8)
$testFileApp = Join-Path $appDir ('.ezy_write_test_' + $testGuid1 + '.tmp')
try {
    [System.IO.File]::WriteAllText($testFileApp, 'ok')
    if (Test-Path $testFileApp) {
        Remove-Item $testFileApp -Force -ErrorAction SilentlyContinue
        $appWriteOk = $true
    }
} catch {
    $appWriteOk = $false
}

if ($appWriteOk) {
    Record-Check -Name 'App Folder Access' -Status 'PASS' -Details ('Application directory (' + $appDir + ') is writable.')
} else {
    Record-Check -Name 'App Folder Access' -Status 'FAIL' -Details ('Cannot write to application folder (' + $appDir + ').') -Resolution 'Move Ezy-Clipper to a standard user directory (e.g. C:\Ezy-Clipper) or adjust folder permissions.'
}

# Check user Videos directory write access
$userVideos = [System.Environment]::GetFolderPath([System.Environment+SpecialFolder]::MyVideos)
if (-not $userVideos) {
    $userVideos = Join-Path $env:USERPROFILE 'Videos'
}
$ezyVideosDir = Join-Path $userVideos 'Ezy-Clipper'

$userVideosWriteOk = $false
try {
    if (-not (Test-Path $ezyVideosDir)) {
        New-Item -ItemType Directory -Path $ezyVideosDir -Force | Out-Null
    }
    $testGuid2 = [System.Guid]::NewGuid().ToString('N').Substring(0,8)
    $testFileVid = Join-Path $ezyVideosDir ('.ezy_vid_write_test_' + $testGuid2 + '.tmp')
    [System.IO.File]::WriteAllText($testFileVid, 'ok')
    if (Test-Path $testFileVid) {
        Remove-Item $testFileVid -Force -ErrorAction SilentlyContinue
        $userVideosWriteOk = $true
    }
} catch {
    $userVideosWriteOk = $false
}

if ($userVideosWriteOk) {
    Record-Check -Name 'Videos Storage Access' -Status 'PASS' -Details ('User video project directory (' + $ezyVideosDir + ') is writable.')
} else {
    Record-Check -Name 'Videos Storage Access' -Status 'WARN' -Details ('Cannot write to ' + $ezyVideosDir + '. Fallback storage will be used.') -Resolution ('Ensure ' + $userVideos + ' is not locked by OneDrive or permission restrictions.')
}

# ---------------------------------------------------------------------------
# 6. Network Port Availability Check
# ---------------------------------------------------------------------------
$targetPort = 8000
if ($env:EZY_CLIPPER_PORT) {
    $targetPort = [int]$env:EZY_CLIPPER_PORT
} elseif ($env:PORT) {
    $targetPort = [int]$env:PORT
}

$portAvailable = $false
try {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $targetPort)
    $listener.Start()
    $listener.Stop()
    $portAvailable = $true
} catch {
    $portAvailable = $false
}

$portStr = [string]$targetPort
if ($portAvailable) {
    Record-Check -Name ('Web Port (' + $portStr + ')') -Status 'PASS' -Details ('Port ' + $portStr + ' is available on 127.0.0.1 for Ezy-Clipper server.')
} else {
    Record-Check -Name ('Web Port (' + $portStr + ')') -Status 'WARN' -Details ('Port ' + $portStr + ' is currently in use by another process.') -Resolution 'If Ezy-Clipper is already running, run stop-ezy-clipper.cmd. To use another port, set $env:PORT = 8080 before launching.'
}

# ---------------------------------------------------------------------------
# 7. Optional GPU & Hardware Acceleration Check
# ---------------------------------------------------------------------------
$smiCmd = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($smiCmd) {
    try {
        $gpuInfo = & $smiCmd.Source --query-gpu=name,driver_version,memory.total --format=csv,noheader,nounits 2>$null | Select-Object -First 1
        if ($gpuInfo) {
            $gpuParts = $gpuInfo.Split(',')
            $gpuName = $gpuParts[0].Trim()
            $gpuDriver = $gpuParts[1].Trim()
            $gpuMem = $gpuParts[2].Trim()
            Record-Check -Name 'GPU Hardware' -Status 'PASS' -Details ('NVIDIA GPU detected: ' + $gpuName + ' (Driver: ' + $gpuDriver + ', VRAM: ' + $gpuMem + ' MB). NVENC hardware encoding enabled.')
        } else {
            Record-Check -Name 'GPU Hardware' -Status 'PASS' -Details 'NVIDIA driver detected. NVENC hardware encoding enabled.'
        }
    } catch {
        Record-Check -Name 'GPU Hardware' -Status 'PASS' -Details 'NVIDIA SMI found. CPU fallback remains available.'
    }
} else {
    Record-Check -Name 'GPU Hardware' -Status 'INFO' -Details 'No NVIDIA GPU detected. Ezy-Clipper will use CPU mode (quantized 8-bit Whisper + libx264 software encoding). This is 100% supported.'
}

# ---------------------------------------------------------------------------
# 8. Ezy-Clipper Virtual Environment Check (if already extracted)
# ---------------------------------------------------------------------------
$venvPython = Join-Path $appDir 'backend\.venv\Scripts\python.exe'
if (Test-Path $venvPython) {
    try {
        $pkgTest = & $venvPython -c "import fastapi, uvicorn, faster_whisper; print('ok')" 2>$null
        if ($pkgTest -match 'ok') {
            Record-Check -Name 'App Virtualenv' -Status 'PASS' -Details 'Ezy-Clipper virtual environment (backend\.venv) is installed and verified.'
        } else {
            Record-Check -Name 'App Virtualenv' -Status 'WARN' -Details 'Virtual environment exists but some packages are missing.' -Resolution 'Run setup-ezy-clipper.cmd to restore required packages.'
        }
    } catch {
        Record-Check -Name 'App Virtualenv' -Status 'WARN' -Details 'Could not verify packages in backend\.venv.' -Resolution 'Run setup-ezy-clipper.cmd to refresh environment.'
    }
} else {
    Record-Check -Name 'App Virtualenv' -Status 'INFO' -Details 'Virtual environment not initialized yet. (Run setup-ezy-clipper.cmd after verification).'
}

# ---------------------------------------------------------------------------
# Summary & Exit
# ---------------------------------------------------------------------------
$summaryColor = if ($failCount -gt 0) { 'Red' } elseif ($warnCount -gt 0) { 'Yellow' } else { 'Green' }
Write-Host ''
Write-Host '============================================================' -ForegroundColor Cyan
Write-Host (' Verification Summary: ' + $passCount + ' PASS, ' + $warnCount + ' WARN, ' + $failCount + ' FAIL') -ForegroundColor $summaryColor
Write-Host '============================================================' -ForegroundColor Cyan

if ($failCount -eq 0) {
    Write-Host ''
    Write-Host '[SUCCESS] Your computer meets all required prerequisites for Ezy-Clipper!' -ForegroundColor Green
    Write-Host 'Next step: Run setup-ezy-clipper.cmd to initialize dependencies.' -ForegroundColor White
    Write-Host 'For a step-by-step walkthrough, see docs\PILOT_QUICK_START.md' -ForegroundColor Gray
    Write-Host ''
    $exitCode = 0
} else {
    Write-Host ''
    Write-Host ('[ACTION REQUIRED] Missing required prerequisites detected (' + $failCount + ' failure(s)).') -ForegroundColor Red
    Write-Host 'Please resolve the [FAIL] items listed above before running setup.' -ForegroundColor White
    Write-Host 'Detailed setup help: docs\PILOT_INSTALLATION_GUIDE.md' -ForegroundColor Gray
    Write-Host ''
    $exitCode = 1
}

if (-not $NonInteractive) {
    Write-Host 'Press any key to exit...' -ForegroundColor Gray
    $null = [System.Console]::ReadKey($true)
}

exit $exitCode
