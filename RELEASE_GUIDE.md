# Ezy-Clipper — Release Candidate Guide (v0.2.0-rc1)

This document provides complete instructions for validating, installing, operating, troubleshooting, and uninstalling the Ezy-Clipper Release Candidate on Windows 10/11 x64 systems.

---

## 1. System Requirements & Missing Dependency Matrix

A completely fresh Windows 11 installation may be missing several dependencies assumed in development environments. Use this matrix before running Ezy-Clipper:

| Component | Required For | Present on Fresh Windows 11? | Recommended Installation Command |
|---|---|---|---|
| **Windows 10/11 (64-bit)** | Host OS | Yes (Build 19041+) | N/A |
| **Python (64-bit)** | Backend Runtime | No | `winget install Python.Python.3.14` (Verified on Python 3.14.7 x64) |
| **MS Visual C++ 2015-2022 x64** | Native DLLs (`ctranslate2`, `cv2`) | Often missing | `winget install Microsoft.VCRedist.2015+.x64` |
| **FFmpeg & FFprobe** | Probing, Audio Extraction, Rendering | No | `winget install Gyan.FFmpeg` |
| **Node.js 18+ (Optional)** | Frontend Development (`npm run dev`) | No | `winget install OpenJS.NodeJS.LTS` (Not required for Release Candidate) |
| **NVIDIA Driver (Optional)** | CUDA Acceleration (R525+) | Hardware dependent | From official OEM / NVIDIA GeForce Experience |
| **CUDA Toolkit** | **NOT REQUIRED** | No | Ezy-Clipper manages cuBLAS 12 runtime in `data/bin/cuda/` via in-app setup |

---

## 2. Release Artifact Architecture & Packaging Plan

Ezy-Clipper adheres to a reproducible, zero-bloat packaging architecture.

### What is Included in the Release Package
```
Clipper-AI-v0.2.0-rc1/
├── backend/
│   ├── app/                      # FastAPI routes, pipeline, hardware & CUDA managers
│   └── requirements.txt          # Python dependency specifications
├── frontend/
│   └── dist/                     # Optimized production bundle (HTML, JS, CSS, SVG)
├── run-ezy-clipper.cmd               # 1-Click Windows desktop launcher (double-click to run)
├── setup-ezy-clipper.cmd             # 1-Click environment setup helper (double-click to install)
├── stop-ezy-clipper.cmd              # 1-Click service terminator (double-click to stop)
├── setup-ezy-clipper.ps1             # Automated venv creation & dependency installer
├── start-ezy-clipper.ps1             # Universal startup & diagnostic launcher (PowerShell)
├── stop-ezy-clipper.ps1              # Safe process-verified shutdown script (PowerShell)
├── README.md                     # Product overview and usage documentation
├── RELEASE_GUIDE.md              # Clean-environment deployment guide (this document)
└── PACKAGING.md                  # Desktop evaluation and packaging specifications
```

### What is Excluded (Security & Cleanliness Rules)
Per project security standards, release packages MUST NOT contain:
- Development virtual environments (`backend/.venv/`).
- Frontend development packages (`frontend/node_modules/`).
- Local user job directories (`data/jobs/*`).
- SQLite databases (`data/ezy_clipper.db`).
- Large pre-cached model weights (`data/models/*`).
- Machine-specific CUDA binaries (`data/bin/cuda/*`).
- Git metadata (`.git/`) or environment secrets (`.env`).

### Generating the Release Archive
Run the following PowerShell command from the project root to produce a clean release zip:
```powershell
$releaseName = "clipper-ai-v0.2.0-rc1"
$distDir = "dist\$releaseName"
New-Item -ItemType Directory -Path $distDir -Force | Out-Null

# 1. Build frontend distribution
Set-Location frontend
npm run build
Set-Location ..

# 2. Stage files
Copy-Item -Path "backend" -Destination "$distDir\backend" -Recurse -Exclude @(".venv", "__pycache__", "*.pyc")
Copy-Item -Path "frontend\dist" -Destination "$distDir\frontend\dist" -Recurse
Copy-Item -Path "run-ezy-clipper.cmd" -Destination "$distDir\"
Copy-Item -Path "setup-ezy-clipper.cmd" -Destination "$distDir\"
Copy-Item -Path "stop-ezy-clipper.cmd" -Destination "$distDir\"
Copy-Item -Path "setup-ezy-clipper.ps1" -Destination "$distDir\"
Copy-Item -Path "start-ezy-clipper.ps1" -Destination "$distDir\"
Copy-Item -Path "stop-ezy-clipper.ps1" -Destination "$distDir\"
Copy-Item -Path "README.md" -Destination "$distDir\"
Copy-Item -Path "RELEASE_GUIDE.md" -Destination "$distDir\"
Copy-Item -Path "PACKAGING.md" -Destination "$distDir\"

# 3. Compress
Compress-Archive -Path "$distDir\*" -DestinationPath "dist\$releaseName.zip" -Force
Write-Host "Created release archive: dist\$releaseName.zip"
```

---

## 3. Clean-Environment Installation & Setup

### Option 1: 1-Click Automated Setup (Recommended)
1. Extract `ezy-clipper-v0.2.0-rc1.zip` to any folder on your machine.
2. Double-click **`setup-ezy-clipper.cmd`** (or run `powershell -ExecutionPolicy Bypass -File .\setup-ezy-clipper.ps1`).
3. The script automatically:
   - Verifies system Python (3.10+).
   - Verifies FFmpeg and FFprobe in PATH.
   - Creates the Python virtual environment in `backend\.venv\`.
   - Installs all dependencies from `backend\requirements.txt`.
   - Runs full preflight diagnostic checks.

### Option 2: Manual PowerShell Setup
Open PowerShell in the extracted directory:
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cd ..
powershell -ExecutionPolicy Bypass -File .\start-ezy-clipper.ps1 -CheckOnly -Production
```
If any prerequisite is missing (e.g. FFmpeg), the preflight will report exact remediation steps.

---

## 4. Operation Modes

### Mode A: Production Single-Process Web Mode (Recommended for End-Users)
Does NOT require Node.js or `npm install`. FastAPI serves the React application and API on a single port:

- **1-Click Launch**: Double-click **`run-ezy-clipper.cmd`** in Windows Explorer.
- **PowerShell Launch**:
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\start-ezy-clipper.ps1 -Production
  ```
- **Access Dashboard**: `http://127.0.0.1:8000`
- **API Documentation**: `http://127.0.0.1:8000/docs`

### Mode B: Development Mode (For Frontend Developers)
Requires Node.js 18+ and `npm install` inside `frontend/`:
```powershell
powershell -ExecutionPolicy Bypass -File .\start-ezy-clipper.ps1
```
- Access Dashboard: `http://127.0.0.1:5173` (with Vite HMR)
- API Service: `http://127.0.0.1:8000`

### Safe Shutdown
To terminate running Ezy-Clipper services safely without affecting other applications:
- **1-Click Shutdown**: Double-click **`stop-ezy-clipper.cmd`** in Windows Explorer.
- **PowerShell Shutdown**:
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\stop-ezy-clipper.ps1
  ```

---

## 5. CPU-Only vs. Optional GPU Setup

### CPU-Only Operation (Zero Configuration)
- **Status**: Enabled by default out of the box.
- **Hardware Requirement**: Any modern multi-core x64 CPU.
- **Inference Quantization**: `int8` (fast, memory-efficient).
- **Functionality**: Full feature parity. Video ingestion, transcription, candidate scoring, subtitle burning, 9:16 re-framing, and MP4 exports work 100% offline.

### Optional GPU Acceleration (NVIDIA RTX / GTX)
- **Status**: Self-contained, opt-in in the UI.
- **Hardware Requirement**: NVIDIA discrete GPU (Compute Capability $\ge 7.0$) with NVIDIA driver R525+.
- **Setup Procedure**:
  1. Open the Ezy-Clipper web interface.
  2. Click **CUDA Setup** in the top navigation or settings drawer.
  3. Review detected hardware and missing components (`cublas64_12.dll`, `cublasLt64_12.dll`).
  4. Click **Install CUDA Runtime**. The official NVIDIA redistributable archive is downloaded directly from `developer.download.nvidia.com`, checked against archive and component SHA-256 hashes, and staged into `data/bin/cuda/`.
  5. Click **Verify GPU Inference**. The system runs a synthetic GEMM matrix multiplication and a real faster-whisper `float16` test.
  6. Upon verification, select **GPU Acceleration** in project settings.
- **Safety Guarantee**: If installation or verification fails, the system automatically falls back to CPU `int8` mode. Existing projects and jobs are never disrupted.

---

## 6. Model Weight Acquisition & Cache Behavior

- **Model Used**: `Systran/faster-whisper-small` (~480 MB).
- **Cache Location**: `data/models/models--Systran--faster-whisper-small`.
- **First-Run Behavior**: If the model is not pre-cached, Ezy-Clipper automatically downloads it from HuggingFace on the first transcription request.
- **Subsequent Runs**: Once downloaded, transcription is **100% offline ready**. No network requests are made.
- **Offline / Network Error Reporting**: If network is unavailable during first-run acquisition, Ezy-Clipper raises `MODEL_DOWNLOAD_FAILED` with an actionable message prompting the user to connect to the internet once.

---

## 7. Troubleshooting Guide

| Issue | Root Cause | Solution |
|---|---|---|
| `FFmpeg executable not found` | FFmpeg is not installed or not in PATH | Run `winget install Gyan.FFmpeg`, then restart your PowerShell terminal. |
| `ImportError: DLL load failed while importing _ctranslate2` | Microsoft Visual C++ runtime missing | Run `winget install Microsoft.VCRedist.2015+.x64`. |
| `Port 8000 is already in use` | A previous backend instance did not terminate | Run `.\stop-ezy-clipper.ps1`. |
| `Failed to download Whisper model` | Initial internet connection failure | Verify internet access for the initial ~480 MB model download. Subsequent runs require zero internet. |
| `CUDA_DLL_MISSING` / `cublas64_12.dll not found` | GPU mode chosen without runtime setup | Open **CUDA Setup** in the UI and click **Install CUDA Runtime**, or select **CPU** in settings. |
| `Low disk space on drive` | Less than 2 GB available | Use the **Storage Analytics** tab in the UI to clean temporary files or free disk space. |

---

## 8. Data Retention, Privacy & Uninstall Behavior

- **Zero Cloud Leakage**: Ezy-Clipper never sends videos, audio, transcripts, or telemetry to external servers. All processing is local loopback (`127.0.0.1`).
- **Data Storage Directory**:
  - `data/jobs/`: Individual job workspaces containing input media, audio WAVs, transcripts, and rendered clips.
  - `data/ezy_clipper.db`: SQLite database storing project metadata and candidate scores.
  - `data/models/`: Whisper model weights.
  - `data/bin/cuda/`: Local CUDA DLLs.
- **Storage Cleanup**: Use the built-in **Storage** tab to perform safe non-destructive cleanups of intermediate artifacts while keeping final exported clips.
- **Complete Uninstall**: Ezy-Clipper does not install Windows services, create background scheduled tasks, modify the Windows Registry, or touch system-wide environment variables. To completely uninstall Ezy-Clipper, simply delete the project directory.
