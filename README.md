# Clipper AI — Zero-Budget MVP Blueprint

A dependable, local-first AI clipping editor that turns long videos into short, vertical clips with synchronized captions, configurable duration targets, and natural-language directives on Windows.

---

## 1. Product Overview & Architecture

Clipper AI runs 100% on-device on your local Windows PC without third-party cloud GPUs, paid transcription APIs, or external data leaks:
- **Frontend:** React 19 + Vite with responsive tactile dark-mode UI, live progress polling, and inline video player.
- **Backend API:** Python FastAPI worker service bound strictly to `127.0.0.1:8000`.
- **Media Ingestion & Validation:** Adapter-based pipeline supporting direct local file uploads, direct HTTP/HTTPS media URLs (with SSRF protections), and public YouTube URLs via the local media ingestion adapter.
- **Speech Transcription:** `faster-whisper` (running locally on CPU int8 or CUDA) with word-level timestamps cached in `data/models/`.
- **Candidate Selection:** Transparent heuristic scoring evaluating vocal energy, pause patterns, viral hooks, and keyword directives.
- **Video Rendering:** Local FFmpeg pipeline with smart vertical 9:16 / 1:1 / 16:9 cropping and burn-in word-synced subtitles.
- **Persistence & Workspace:** SQLite (`data/clipper.db`) and isolated per-job directories (`data/jobs/<job_id>/`).

---

## 2. System Prerequisites

Before starting, ensure the following tools are installed on your Windows machine:

1. **Python 3.11 – 3.14** (Tested and verified on Python 3.14.7).
2. **Node.js 18+** (Tested on Node.js v24.19.0 with npm 11.17.0).
3. **FFmpeg & FFprobe (Essential):** Must be available in system `PATH`.
   - Install via Windows Package Manager:
     ```powershell
     winget install Gyan.FFmpeg
     ```
   - Or install via Chocolatey:
     ```powershell
     choco install ffmpeg
     ```
   - Verify installation in a fresh PowerShell window:
     ```powershell
     ffmpeg -version
     ffprobe -version
     ```

---

## 3. Installation & Quick Start

### Step 1: Clone Repository & Create Virtual Environment
```powershell
cd "D:\Clipper Ai"

# Setup Python Virtual Environment
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cd ..

# Setup Frontend Dependencies
cd frontend
npm install
cd ..
```

### Step 2: Configure Environment (Optional)
Clipper AI works out-of-the-box with sensible defaults. To customize settings:
```powershell
Copy-Item .env.example .env
```
Key configuration options in `.env`:
- `MAX_UPLOAD_MB`: Maximum file upload size in MB (default: `1000`).
- `WHISPER_MODEL`: Model size (`tiny`, `base`, `small`, `medium`) (default: `small`).
- `ENABLE_YOUTUBE_MEDIA_INGESTION`: Enable automatic local ingestion of eligible YouTube URLs (default: `true`).

### Step 3: Launch Services

Use the automated PowerShell launcher from the project root:
```powershell
# Perform environment preflight checks without launching
.\start-clipper.ps1 -CheckOnly

# Start both FastAPI backend and Vite frontend
.\start-clipper.ps1
```

The script verifies prerequisites, checks port availability, launches both services, and opens the frontend dashboard:
- **Frontend Dashboard:** [http://127.0.0.1:5173](http://127.0.0.1:5173)
- **Backend API Base:** [http://127.0.0.1:8000](http://127.0.0.1:8000)
- **Interactive API Docs (Swagger):** [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
- **Health Endpoint:** [http://127.0.0.1:8000/api/health](http://127.0.0.1:8000/api/health)

### Step 4: Stopping Services
To cleanly terminate both services and free ports 8000 & 5173:
```powershell
.\stop-clipper.ps1
```

---

## 4. Supported Ingestion Routes & Usage

### Route A: Direct Video Upload (Primary & Most Dependable)
- **Supported Formats:** `.mp4`, `.mov`, `.webm`, `.mkv` (up to 1000 MB and 2 hours).
- **Workflow:** Drag and drop your video file onto the dropzone in the **Upload Video** tab. Configure target clip duration (10s, 20s, 30s, 45s, 60s), framing ratio (9:16, 1:1, 16:9), and subtitle preset (`Clean`, `Bold`, `Minimal`, `None`), then click **Generate Clips**.

### Route B: Public YouTube URL Ingestion
- **Supported Formats:** Standard watch URLs (`youtube.com/watch?v=...`), short links (`youtu.be/...`), Shorts (`youtube.com/shorts/...`), and embed links.
- **Workflow:** Paste the URL into the **Import from URL** input. Clipper AI immediately inspects public metadata via official YouTube oEmbed. Click **Fetch & Clip** to automatically stream the eligible public video into your local workspace, extract speech, and generate candidate clips.
- **Limitations & Creator Fallback:**
  - Videos that are private, age-restricted, geoblocked, or require user authentication cannot be ingested via URL.
  - In such cases, the UI displays clear diagnostic guidance and provides a **Drop matching source video here** dropzone so you can drop your master file exported from YouTube Studio directly into the workflow.

### Route C: Direct HTTP/HTTPS Media URL
- **Supported Formats:** Direct media files (`https://example.com/podcast.mp4`).
- **Security:** Protected against SSRF; blocks localhost, link-local, private RFC 1918 subnets, and cloud metadata IPs.

---

## 5. Data Storage, Lifecycle & Maintenance

All persistent data is stored in the local `data/` directory (ignored by git):
- `data/clipper.db`: SQLite database storing job statuses, candidate metadata, and configuration.
- `data/jobs/<job_id>/`: Dedicated workspace per job containing:
  - Ingested/uploaded master video file.
  - Audio extraction cache (`audio.wav`).
  - Transcript persistence (`transcript.json`).
  - Ranked candidate clips (`candidates.json`).
  - Rendered subtitle scripts and exported clips (`clips/`).
- `data/models/`: Local cache directory where `faster-whisper` stores model weights. Downloaded once on the first run and reused offline.

### Storage Inspection & Maintenance Utility
To inspect disk usage or safely purge failed jobs:
```powershell
# Safe disk audit (dry run)
.\backend\.venv\Scripts\python.exe backend/scripts/cleanup.py --dry-run

# Safely delete workspaces of failed jobs
.\backend\.venv\Scripts\python.exe backend/scripts/cleanup.py --clean-failed

# Clean temporary render artifacts without removing master videos
.\backend\.venv\Scripts\python.exe backend/scripts/cleanup.py --clean-temp
```
*Note: Routine startup and normal operations never delete completed clips, model weights, or user databases.*

---

## 6. Verification & Automated Test Suites

All tests run locally without cloud dependencies:

```powershell
# 1. Full Backend Unit & Regression Suite (49 tests)
cd backend
.\.venv\Scripts\python.exe -m unittest discover -s tests
cd ..

# 2. Automated End-to-End Browser UI Suite (Headless Edge CDP)
# Verifies dashboard load, YouTube metadata inspection, Fetch & Clip lock, progress bar, preview modal, and error states
.\backend\.venv\Scripts\python.exe "C:\Users\Devanshu\.gemini\antigravity-ide\brain\5d8ca513-6b79-4755-bc0f-5e12174a7dbc\scratch\test_browser_automation.py"

# 3. Frontend Lint (oxlint)
cd frontend
npm run lint

# 4. Frontend Production Build (vite build)
npm run build
cd ..
```

---

## 7. Troubleshooting & FAQ

- **`ffprobe` or `ffmpeg` not found:** Ensure `ffmpeg` is installed and added to your user/system `PATH`. Run `ffmpeg -version` to confirm.
- **Port 8000 or 5173 in use:** Run `.\stop-clipper.ps1` to terminate lingering processes, or run `Get-NetTCPConnection -LocalPort 8000` to find the owning process.
- **Initial model download delay:** On the very first transcription, `faster-whisper` downloads the `small` model (~480 MB). Subsequent runs execute offline and immediately.
- **PyAV compatibility on Python 3.14:** `faster-whisper>=1.2.1` and `av==19.0.1` are fully compatible and pinned in `backend/requirements.txt`.
- **Server Binding Security:** Clipper AI is strictly configured for local loopback on `127.0.0.1`. Do not expose ports 8000 or 5173 to public networks without authentication.
