# Ezy-Clipper — Windows Packaging & Standalone Desktop Evaluation

This document evaluates packaging options for Ezy-Clipper on Windows 10/11, provides architectural tradeoffs, and documents the single-process production workflow.

---

## 1. Architectural Overview & Current Runtime

Ezy-Clipper is a **local-first, privacy-focused video repurposing engine** designed to run on the user's local workstation without cloud dependencies or paid APIs.

The current system is composed of:
1. **Frontend**: React 19 + Vite SPA with vanilla CSS design system and tactile desktop aesthetics.
2. **Backend**: Python 3.10+ with FastAPI async worker pipeline, SQLite persistence (`data/ezy_clipper.db`), and deterministic job workspace isolation (`data/jobs/{job_id}/`).
3. **Speech-to-Text**: `faster-whisper` (CTranslate2) with `small` model weights cached locally in `data/models/`.
4. **Media Processing**: `ffmpeg` and `ffprobe` binaries for stream validation, audio extraction, audio-beat/speech-pause detection, cropping, caption burning, and H.264 MP4 export.

---

## 2. Evaluation of Packaging Approaches

### Approach A: Single-Process Unified Web Server (Implemented in v0.2.0)
- **Mechanism**: The frontend is built using `npm run build`, producing an optimized production bundle in `frontend/dist/`. FastAPI serves `index.html` at `/` and static assets at `/assets/*`.
- **Pros**:
  - Eliminates the need for a separate Node.js dev server during daily use.
  - Runs on a single local port (`http://127.0.0.1:8000`).
  - Zero added binary overhead or packaging risks.
  - 100% reproducible and easily inspectable by QA and release engineers.
- **Cons**:
  - Requires user to access via browser (or browser launched automatically via `start-ezy-clipper.ps1`).

---

### Approach B: PyInstaller Standalone Executable (Backend)
- **Mechanism**: Bundles Python runtime, FastAPI, CTranslate2, and dependencies into a single folder (`onedir`) or self-extracting archive (`onefile`).
- **Feasibility**: High for `onedir`, Moderate for `onefile`.
- **Tradeoffs & Weight Analysis**:
  - **Distribution Size**: A minimal PyInstaller distribution with CTranslate2 and dependencies is approximately **350 MB to 700 MB**. If bundled with complete CUDA 12 runtime DLLs (`cublas64_12.dll`, `cudnn64_8.dll`), the package grows to **2.5 GB+**.
  - **Cold Start Time**: `onefile` requires extracting hundreds of MBs to `%TEMP%` on every startup, adding 5–15 seconds of launch latency. `onedir` is strongly preferred for desktop performance.
  - **Dynamic Link Libraries (DLLs)**: Windows security (SmartScreen / Defender) frequently flags PyInstaller packed executables as false positives unless signed with an EV Code Signing Certificate.
  - **Antivirus & Path Handling**: Dynamic path lookups (`sys._MEIPASS`) must be carefully wired to prevent escaping workspace boundaries.

---

### Approach C: Electron or Tauri Desktop Shell
- **Mechanism**: Wraps the frontend into a native Windows window while spawning the backend as a child process.
- **Tradeoffs**:
  - **Electron**: Adds Chromium and Node runtime (~180 MB installer size, ~300 MB RAM idle).
  - **Tauri**: Uses Windows native WebView2 (already present on Windows 10/11), resulting in a compact shell (< 15 MB) and negligible idle memory footprint.
- **Recommended Desktop Path**: Tauri v2 + PyInstaller `onedir` sidecar.

---

## 3. Dependency & Model Weight Transparency

> [!IMPORTANT]
> **No false claims of "zero download" portability:**
> Ezy-Clipper must not be advertised as a zero-download offline package unless model weights and FFmpeg binaries are pre-shipped in the distribution archive.

### Storage & Download Requirements:
| Component | Status in Repo | Size | First-Run Requirement |
|---|---|---|---|
| **Python Virtual Environment** | Local (`backend/.venv`) | ~1.2 GB | Pre-installed via `pip install -r requirements.txt` |
| **Node.js Dependencies** | Local (`frontend/node_modules`) | ~180 MB | Pre-installed via `npm install` |
| **FFmpeg / FFprobe** | External PATH | ~150 MB | Installed via `winget install Gyan.FFmpeg` or system PATH |
| **Faster-Whisper Model** | Cached (`data/models/`) | ~480 MB | Pre-cached in `data/models/models--Systran--faster-whisper-small`. If missing, downloaded once on first transcription job. |
| **CUDA 12 Runtime (GPU)** | Local (`data/bin/cuda/`) | ~360 MB | Optional for NVIDIA GPU acceleration. Self-contained in `data/bin/cuda/` via explicit Setup in UI; **does not require the multi-GB NVIDIA CUDA Toolkit installer**. |

---

## 4. Licensing Constraints

1. **FFmpeg**: Distributed under LGPL 2.1 (or GPL 3.0 if compiled with `--enable-gpl` / `x264`). Any installer bundling FFmpeg binaries directly must provide source code access or comply with LGPL dynamic linking requirements. Ezy-Clipper respects this by resolving FFmpeg from the user's system PATH.
2. **faster-whisper / CTranslate2**: MIT License. Safe for commercial and open-source distribution.
3. **OpenAI Whisper Weights**: MIT License.

---

## 5. Safe Startup and Shutdown Verification

Ezy-Clipper provides two PowerShell management scripts that adhere to strict process isolation rules:

### Startup Diagnostics (`start-ezy-clipper.ps1`)
- Checks Python version ($\ge 3.10$).
- Checks Node.js version ($\ge 18$).
- Resolves full paths to `ffmpeg.exe` and `ffprobe.exe`.
- Inspects `data/models` for model weight caching status.
- Detects GPU presence, CUDA 12 runtime loadability, and CPU int8 fallback.
- Checks available disk capacity on the workspace drive ($\ge 2.0\text{ GB}$).
- Checks port availability (`8000` and `5173`).
- Supports non-intrusive preflight check mode via `-CheckOnly`.

### Safe Shutdown (`stop-ezy-clipper.ps1`)
- Identifies processes listening on ports `8000` and `5173`.
- Inspects process command lines via `Win32_Process` (WMI/CIM).
- **Protects unrelated user software**: Terminates processes only if their command line matches `app.main:app`, `uvicorn`, `Clipper Ai`, or `vite`. Unrelated processes are skipped with a warning unless `-Force` is explicitly passed.

---

## 6. Recommended Release Configuration (v0.2.0-mvp)

For the current MVP release:
1. **Production Distribution**: Single-process mode with `start-ezy-clipper.ps1` and `frontend/dist/`.
2. **Preflight Diagnostics**: `powershell -ExecutionPolicy Bypass -File .\start-ezy-clipper.ps1 -CheckOnly`.
3. **Packaging Roadmap**: Evaluate Tauri v2 shell with pre-compiled CTranslate2 CPU/CUDA binaries for v0.3.0.
