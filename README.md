# Ezy-Clipper — Local-First AI Video Clipping Studio

A dependable, 100% local Windows desktop application that turns long-form videos into vertical short clips with synchronized captions, configurable duration targets, natural-language directives, and custom thumbnail management.

Operates entirely on-device with zero cloud GPU dependencies, no paid transcription APIs, and complete data privacy.

---

## 1. System Overview & Architecture

Ezy-Clipper is engineered as a local-first system designed for Windows:

```
┌────────────────────────────────────────────────────────────────────────┐
│                      React 19 + Vite Frontend                          │
│          (Responsive Dark-Mode UI, 7-Stage Telemetry, Player)          │
│                      http://127.0.0.1:5173                             │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ REST API & SSE / Polling
┌───────────────────────────────────▼────────────────────────────────────┐
│                       FastAPI Backend Service                          │
│               (Background Worker, Hardware Dispatcher)                 │
│                      http://127.0.0.1:8000                             │
└──────────────┬────────────────────┬────────────────────┬───────────────┘
               │                    │                    │
┌──────────────▼─────┐ ┌────────────▼────────┐ ┌─────────▼──────────────┐
│  Ingestion Engine  │ │ Transcription Model │ │   FFmpeg Render Engine │
│ • Direct Upload    │ │ • faster-whisper    │ │ • 9:16 / 1:1 / 16:9    │
│ • yt-dlp Adapter   │ │ • CPU (int8) / CUDA │ │ • Word Subtitles       │
│ • SSRF-Guarded URL │ │ • Hardware Fallback │ │ • Keyframe Thumbnails  │
└────────────────────┘ └─────────────────────┘ └────────────────────────┘
```

- **Frontend:** React 19 + Vite single-page dashboard featuring a dark-mode Vanilla CSS design system, live 7-stage pipeline progress polling, inline HTML5 video streaming, and modal editors.
- **Backend Service:** Python FastAPI worker bound strictly to local loopback (`127.0.0.1:8000`), executing background processing jobs without blocking request handlers.
- **Media Ingestion:** Dual-route ingestion supporting direct drag-and-drop local uploads, SSRF-protected direct HTTP/HTTPS media downloads, and an adapter for public YouTube videos with automatic 1080p format selection.
- **Speech Transcription:** Local `faster-whisper` engine producing time-aligned words and segments, with dynamic hardware selection (`Auto`, `GPU`, or `CPU`) and graceful CPU fallback when CUDA DLLs are missing.
- **Candidate Selection:** Transparent heuristic scoring algorithm that analyzes vocal cadence, speech density, hook openers, and user natural-language directives.
- **Render Engine:** Local FFmpeg pipeline that exports optimized MP4 videos in 9:16 vertical, 1:1 square, or 16:9 landscape aspect ratios with burn-in synchronized subtitles (`Clean`, `Bold`, `Minimal`, or `None`).
- **Thumbnail Management:** Automatic extraction of non-black representative keyframes, accompanied by a custom thumbnail editor supporting exact timestamp frame grabbing, user image uploads, and reset/regeneration.
- **Project Storage:** Structured workspace management saving projects, downloaded source videos, rendered clips, and thumbnails in user-configurable directories with native Windows File Explorer integration.

---

## 2. Feature Matrix

### Implemented & Verified (v0.2.0-mvp)
- **Direct Video Upload:** Drag-and-drop ingestion of `.mp4`, `.mov`, `.webm`, and `.mkv` files (up to 1,000 MB and 2 hours) with strict FFprobe container validation.
- **YouTube Ingestion:** Pre-download metadata inspection via official oEmbed, adaptive 1080p stream acquisition via yt-dlp, file size guardrail detection, and creator fallback instructions for restricted media.
- **Local Speech Recognition:** Offline speech-to-text with `faster-whisper` (`small` model default) with word-level timestamps.
- **Hardware Selection & Transparent Diagnostics:** Configurable inference mode (`Auto`, `GPU`, `CPU`). Probes Windows CUDA 12 runtime (`cublas64_12.dll`) and falls back safely to CPU int8 if unavailable, reporting accurate telemetry.
- **Candidate Quality Intelligence:** Multi-factor heuristic scoring analyzing speech density, hook openers, and vocal energy, with context warnings.
- **Timeline Trimmer & Re-rendering:** Interactive timeline editor with millisecond-precision audio-pause snapping and on-demand MP4 re-rendering.
- **Transcript & Caption Editor:** Word and segment inline editor with unsaved-changes protection and subtitle preset switching (`Clean`, `Bold Creator`, `Cinematic`, `Gaming`, `Minimal`, `None`).
- **Creator Metadata Customization:** Edit and persist custom titles, descriptions, platform hashtags, and distribution targets to SQLite and export manifests.
- **Batch ZIP Export Package:** Secure download of structured ZIP containing selected MP4 clips, SRT/VTT subtitles, full-resolution thumbnails, transcript JSON, and `manifest.json`.
- **Custom Thumbnail Editor:** Intelligent multi-point frame probing with black-frame avoidance, scrubbing to exact timestamps, and custom graphic uploads.
- **Project-First Management:** Create, list, switch, rename, edit hardware settings, and delete local projects with Windows Explorer folder integration.
- **Storage Analytics & Safe Cleaner:** Real-time volume capacity, breakdown tiles, and non-destructive cleanup with dry-run inspection.
- **Live 7-Stage Telemetry:** Visual tracking across `downloading` → `validating` → `transcribing` → `selecting` → `rendering` → `generating_thumbnails` → `finalizing`.
- **Graceful Cancellation & Interruption Recovery:** Immediate subprocess termination on user cancel, and automatic recovery of active jobs on server restart.
- **System Preflight & Safe Process Guardian:** Comprehensive environment verification in `start-ezy-clipper.ps1` and safe, process-verified shutdown in `stop-ezy-clipper.ps1`.
- **Single-Process Production Ready:** FastAPI backend directly serves the built Vite frontend distribution from `/` and `/assets/*`.

### Current Limitations
- **Restricted YouTube Sources:** Videos requiring authentication, age-verification, member access, or protected by DRM cannot be acquired via URL. Creators must export from YouTube Studio and use direct file upload.
- **Speaker Centering:** Re-framing to vertical aspect ratio currently uses centered crop filters; facial recognition and dynamic multi-speaker pan-and-scan are planned for future phases.
- **Cloud & Social Publishing:** No automated uploading to TikTok, YouTube Shorts, or Instagram. All outputs are saved locally as standard MP4 files.
- **GPU Prerequisites on Windows:** GPU acceleration requires an NVIDIA GPU with CUDA 12 and `cublas64_12.dll` in PATH. Systems without this library automatically run on CPU int8 mode.

---

## 3. Windows Prerequisites

Before running Ezy-Clipper, ensure the following prerequisites are installed:

1. **Operating System:** Windows 10 or Windows 11 (64-bit).
2. **Python:** 64-bit Python (Verified on Python 3.14.7 x64; dependencies specify Python >= 3.10 support, but Python 3.10–3.13 have not been independently tested on this machine).
3. **Node.js:** Version 18+ with npm (Verified on Node.js v24 / npm 11).
4. **FFmpeg & FFprobe (Required):** Must be installed and registered in your system `PATH`.
   - Install using Windows Package Manager:
     ```powershell
     winget install Gyan.FFmpeg
     ```
   - Or install using Chocolatey:
     ```powershell
     choco install ffmpeg
     ```
   - Verify in a PowerShell window:
     ```powershell
     ffmpeg -version
     ffprobe -version
     ```
5. **Microsoft Visual C++ 2015-2022 Redistributable (x64):** Required by CTranslate2 and OpenCV (`winget install Microsoft.VCRedist.2015+.x64`).
6. **NVIDIA GPU Acceleration (Optional):** NVIDIA GPU with R525+ driver (CUDA 12 compatible).
   - **Full CUDA Toolkit is NOT required.** Ezy-Clipper includes an integrated in-app CUDA Dependency Manager that downloads and verifies the official NVIDIA cuBLAS 12 runtime (`data/bin/cuda/`) on demand with SHA-256 integrity validation. Systems without NVIDIA hardware run automatically on multi-core CPU (int8).

---

## 4. Installation & Setup

### Clone Repository & Install Dependencies
Open a PowerShell terminal in the project directory:

```powershell
# 1. Setup Backend Python Virtual Environment
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cd ..

# 2. Setup Frontend Dependencies
cd frontend
npm install
cd ..
```

---

## 5. Configuration (`.env`)

Ezy-Clipper runs out of the box with default settings. To customize directories, limits, or models:

```powershell
Copy-Item .env.example .env
```

### Key Configuration Options

| Environment Variable | Default Value | Description |
| :--- | :--- | :--- |
| `APP_HOST` | `127.0.0.1` | Local loopback bind address |
| `APP_PORT` | `8000` | Backend API port |
| `FRONTEND_ORIGIN` | `http://127.0.0.1:5173` | Allowed CORS frontend origin |
| `MAX_UPLOAD_MB` | *Uncapped* (Optional) | Optional override file upload size cap (governed by host disk space) |
| `MAX_DOWNLOAD_SIZE_MB` | *Uncapped* (Optional) | Optional override remote stream download size cap (governed by host disk space) |
| `MAX_VIDEO_DURATION_SECONDS` | `7200` | Maximum video duration (2 hours) |
| `DEFAULT_CLIPS_PER_JOB` | `3` | Default number of candidate clips per job |
| `MAX_CLIPS_PER_JOB` | `30` | Upper limit for candidate clips per job |
| `HARDWARE_PREFERENCE` | `auto` | Default inference mode (`auto`, `cpu`, `gpu`) |
| `WHISPER_MODEL` | `small` | Local Whisper model (`tiny`, `base`, `small`, `medium`) |
| `EZY_CLIPPER_DOWNLOADS_DIR` | `%USERPROFILE%\Videos\Ezy-Clipper\Downloaded videos` | Centralized location for downloaded media |
| `EZY_CLIPPER_PROJECTS_DIR` | `%USERPROFILE%\Videos\Ezy-Clipper\Projects` | Root storage for local project workspaces |
| `ENABLE_YOUTUBE_MEDIA_INGESTION`| `true` | Enable YouTube video download adapter |

---

## 6. Running the Application

### Automated Launcher (Recommended)

From the project root directory in PowerShell:

```powershell
# Perform environment preflight checks without launching
.\start-ezy-clipper.ps1 -CheckOnly

# Start both FastAPI backend and Vite frontend
.\start-ezy-clipper.ps1
```

The startup script validates prerequisites, verifies port availability, launches both services in separate terminal windows, and opens your default browser:
- **Frontend Dashboard:** [http://127.0.0.1:5173](http://127.0.0.1:5173)
- **Backend API Base:** [http://127.0.0.1:8000](http://127.0.0.1:8000)
- **Interactive Swagger Documentation:** [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
- **Health Endpoint:** [http://127.0.0.1:8000/api/health](http://127.0.0.1:8000/api/health)

### Stopping Services
To terminate both background instances cleanly and free ports 8000 and 5173:

```powershell
.\stop-ezy-clipper.ps1
```

### Manual Service Execution

If running services in dedicated terminals manually:

**Terminal 1 (Backend):**
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

**Terminal 2 (Frontend):**
```powershell
cd frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

---

## 7. User Workflow & Features

### 1. Projects Management
- Switch to the **Projects** tab to create dedicated project folders.
- Each project creates an isolated storage directory containing subfolders:
  - `clips/` — Exported MP4 videos and metadata.
  - `sources/` — Copies of imported video files.
  - `thumbnails/` — Thumbnail images.
  - `project.json` — Project metadata and source associations.
- Supports creating, renaming, editing settings, and deleting projects, with one-click **Open in File Explorer** integration.

### 2. Video Ingestion
- **Upload Video:** Drop any local `.mp4`, `.mov`, `.webm`, or `.mkv` file directly onto the dashboard.
- **Import from URL:**
  - Paste a public YouTube URL (`youtube.com/watch?v=...`, `youtu.be/...`, or `youtube.com/shorts/...`).
  - Ezy-Clipper queries the official YouTube oEmbed endpoint to display the title, author, and preview thumbnail.
  - Clicking **Fetch & Clip** downloads the video using yt-dlp (preferring 1080p within a 1,000 MB ceiling), stores the master file in your centralized `Downloaded videos` folder, and queues the job.
  - For direct video URLs (e.g. `https://example.com/stream.mp4`), SSRF protections validate the host and stream the media securely.

### 3. Clip Configuration
- **Target Clip Count:** Choose from presets (3, 5, 10, 15, 20) or specify a custom integer between 1 and 30.
- **Target Durations:** Select one or more duration windows (10s, 20s, 30s, 45s, 60s).
- **Aspect Ratio:** Choose `9:16` (Vertical / Shorts / Reels), `1:1` (Square), or `16:9` (Landscape).
- **Subtitle Styling:** Choose subtitle burn-in presets: `Clean` (subtle outline), `Bold` (high-contrast punch), `Minimal` (compact lower third), or `None`.
- **Hardware Preference:** Select `Auto` (recommended), `GPU (CUDA)`, or `CPU (Safe)`.
- **Natural Language Directives:** Enter text instructions (e.g., *"Focus on the discussion about pricing and omit the introductions"*).

### 4. Progress, Telemetry & Cancellation
- The dashboard displays real-time updates across the 7 pipeline stages.
- View measured stage progress, overall completion percentage, elapsed wall-clock seconds, and dynamic remaining time (ETA).
- Click **Cancel Job** at any time to halt processing and clean up temporary workspaces.

### 5. Review, Streaming & Export
- Generated highlights are presented in ranked cards featuring heuristic quality scores, spoken text excerpts, and keyframe thumbnails.
- Click **Watch Preview** to open the inline HTML5 streaming video player.
- Click **Download Clip** to save the finished MP4 file.

### 6. Custom Thumbnail Editor
- Open the thumbnail editor modal on any clip card.
- **Video Scrubber:** Scrub the video timeline to preview frames and click **Set as Thumbnail** to capture an exact frame using FFmpeg.
- **Upload Custom Image:** Upload your own graphic (`.jpg`, `.png`, `.webp`); the backend scales and crops it to match the clip's aspect ratio.
- **Regenerate / Reset:** Automatically re-scan alternative timestamps to reject dark frames, or restore the original keyframe.

---

## 8. Local Storage Architecture

All persistent files are managed within standard, local Windows directories:

```
%USERPROFILE%\Videos\Ezy-Clipper\
├── Downloaded videos\             # Centralized repository of downloaded YouTube videos
│   └── youtube_<video_id>.mp4
└── Projects\                      # User projects root
    └── <Project_Name>_<hash>\
        ├── clips\                 # Rendered video clips
        │   └── <candidate_id>\
        │       ├── clip.mp4
        │       ├── clip.json
        │       └── thumbnail.jpg
        ├── sources\               # Registered source videos
        ├── thumbnails\            # Project-level thumbnail copies
        └── project.json           # Project manifest
```

Temporary job data is stored in the local repository workspace (excluded from Git):
- `data/ezy_clipper.db`: SQLite database storing jobs, clips, projects, and hardware history.
- `data/jobs/<job_id>/`: Per-job temporary files (`audio.wav`, `transcript.json`, `candidates.json`).
- `data/models/`: Local cache for `faster-whisper` neural network weights.

---

## 9. API Reference

All endpoints are hosted locally at `http://127.0.0.1:8000`:

### System & Health
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Service health, FFmpeg/FFprobe availability, and model status |
| `GET` | `/api/system/hardware` | GPU model, CUDA usability, and recommended inference mode |
| `POST` | `/api/storage/open-folder` | Opens safe project, download, or clip folders in Windows Explorer |

### Jobs & Ingestion
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/jobs` | Upload video file and queue clipping job |
| `POST` | `/api/jobs/from-url` | Ingest video from direct URL or YouTube URL |
| `POST` | `/api/youtube/inspect` | Inspect public YouTube video metadata via oEmbed |
| `GET` | `/api/jobs/{job_id}` | Poll job status, pipeline stage, progress, and ETA |
| `POST` | `/api/jobs/{job_id}/cancel` | Cancel an active processing job |
| `GET` | `/api/jobs/{job_id}/transcript` | Retrieve generated speech transcript segments |
| `GET` | `/api/jobs/{job_id}/candidates` | Retrieve ranked candidate clip definitions |

### Clips & Playback
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/jobs/{job_id}/clips` | List rendered clips for a job |
| `GET` | `/api/jobs/{job_id}/clips/{clip_id}/stream` | Stream rendered MP4 for inline HTML5 video playback |
| `GET` | `/api/jobs/{job_id}/clips/{clip_id}/download` | Download rendered MP4 as file attachment |

### Thumbnails
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/jobs/{job_id}/clips/{clip_id}/thumbnail` | Serve clip thumbnail image |
| `GET` | `/api/jobs/{job_id}/clips/{clip_id}/thumbnail/status` | Get thumbnail generation status and file metadata |
| `POST` | `/api/jobs/{job_id}/clips/{clip_id}/thumbnail/custom` | Extract custom thumbnail from exact video timestamp |
| `POST` | `/api/jobs/{job_id}/clips/{clip_id}/thumbnail/upload` | Upload custom image file as clip thumbnail |
| `POST` | `/api/jobs/{job_id}/clips/{clip_id}/thumbnail/reset` | Reset thumbnail back to default auto keyframe |
| `POST` | `/api/jobs/{job_id}/clips/{clip_id}/thumbnail/regenerate` | Re-run automatic extraction to find alternate keyframe |

### Projects
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/projects` | Create a new local project |
| `GET` | `/api/projects` | List all local projects |
| `GET` | `/api/projects/{project_id}` | Get project details, job list, and source media |
| `PATCH` | `/api/projects/{project_id}` | Update project name or default hardware preference |
| `DELETE` | `/api/projects/{project_id}` | Delete a project and its folder structure |

---

## 10. Verification & Test Suites

The codebase includes automated test suites covering backend API contracts, video processing, hardware resolution, packaging diagnostics, and frontend components:

```powershell
# 1. Run Complete Backend Unit & Regression Suite (136 tests)
$env:PYTHONPATH="backend"
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend/tests -p "test_*.py"

# 2. Run Frontend API & Polish Unit Tests (21 tests)
cd frontend
npm test

# 3. Run Frontend Linter (Oxlint)
npx oxlint

# 4. Validate Production Single-Process Frontend Build
npm run build
cd ..

# 5. Run Full Real-World Spoken Video E2E Verification (11 stages)
$env:PYTHONPATH="backend"
.\backend\.venv\Scripts\python.exe backend/tests/manual_verification_phase6.py
```

For detailed architectural evaluation of standalone Windows desktop executables (PyInstaller, Electron, Tauri), see [PACKAGING.md](PACKAGING.md).

---

## 11. Maintenance & Storage Utility

Ezy-Clipper includes a dedicated script to audit storage and clean up obsolete files safely:

```powershell
# Perform a dry-run storage audit without deleting files
.\backend\.venv\Scripts\python.exe backend/scripts/cleanup.py --dry-run

# Safely delete workspaces of failed jobs
.\backend\.venv\Scripts\python.exe backend/scripts/cleanup.py --clean-failed

# Purge intermediate render artifacts while keeping master media intact
.\backend\.venv\Scripts\python.exe backend/scripts/cleanup.py --clean-temp

# Clean a specific job workspace
.\backend\.venv\Scripts\python.exe backend/scripts/cleanup.py --clean-job <job_id>
```

---

## 12. Security & Privacy Architecture

- **100% Local Processing:** Audio streams and video frames never leave your local machine.
- **Loopback Binding:** FastAPI and Vite bind exclusively to `127.0.0.1` by default to prevent unauthorized access across local network interfaces.
- **SSRF Protection:** URL ingestion rejects private IP ranges (RFC 1918), loopback addresses, link-local subnets, and cloud metadata endpoints (`169.254.169.254`).
- **Command Injection Prevention:** All FFmpeg, FFprobe, and system commands are executed using argument arrays through Python's `subprocess` module; shell command string concatenation is strictly prohibited.
- **Path Traversal Protection:** Project folder operations, thumbnail serving, and Windows Explorer launches validate that resolved paths are contained within approved application storage roots.
- **Input Validation:** User-provided directives are parsed deterministically as text matching rules and are never executed as code or system commands.

---

## 13. Troubleshooting & FAQ

- **`ffmpeg` or `ffprobe` is not recognized:** Ensure FFmpeg is installed and the directory containing `ffmpeg.exe` and `ffprobe.exe` is added to your Windows user or system `PATH`. Restart your terminal after installing.
- **Port 8000 or 5173 is already in use:** Run `.\stop-ezy-clipper.ps1` to stop lingering instances, or inspect listening ports using `Get-NetTCPConnection -LocalPort 8000`.
- **First transcription delay:** On the initial run, `faster-whisper` downloads the model weights (~480 MB for `small`). Subsequent transcriptions run fully offline from the local cache.
- **CUDA / GPU mode fallback:** If you select `GPU (CUDA)` but your system lacks `cublas64_12.dll`, the application alerts you with an actionable warning. Using `Auto` will smoothly use CPU int8 mode with fast multi-threaded execution.
- **Black video frames in thumbnails:** The automatic thumbnail extractor evaluates multiple candidate timestamps (20%, 35%, 50%, 65%, 80% of clip duration) using FFmpeg's `blackdetect` filter to skip black intro screens. You can also pick an exact frame using the **Custom Thumbnail Editor**.
