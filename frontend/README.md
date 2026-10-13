# Clipper AI — Frontend Client

The frontend client for Clipper AI is built with **React 19** and **Vite**, featuring a responsive, tactile dark-mode UI with zero external CSS frameworks (clean Vanilla CSS design system).

---

## Architecture & Features

The interface operates against the local FastAPI backend (`http://127.0.0.1:8000`) and provides:

1. **Ingestion Dashboard (`New Clip` Tab):**
   - **Upload Tab:** Drag-and-drop local video files (`.mp4`, `.mov`, `.webm`, `.mkv`) up to 1000 MB and 2 hours.
   - **Import from URL Tab:** Public YouTube URL inspection via oEmbed, format validation, and direct HTTP/HTTPS media ingestion.
   - **Clip Configuration:** Duration presets (10s, 20s, 30s, 45s, 60s), target aspect ratios (`9:16`, `1:1`, `16:9`), caption styles (`Clean`, `Bold`, `Minimal`, `None`), and natural-language prompt instructions.
   - **Configurable Clip Count:** Select presets (3, 5, 10, 15, 20) or enter custom targets (1–30 clips).
   - **Hardware Preference Selector:** Choose `Auto (Best)`, `GPU (CUDA)`, or `CPU (Safe)` per job or project.

2. **Telemetry & Progress Tracking:**
   - Visual 7-stage pipeline progress indicator (`downloading` → `validating` → `transcribing` → `selecting` → `rendering` → `generating_thumbnails` → `finalizing`).
   - Wall-clock elapsed timer, active stage percentage, and dynamic remaining time (ETA).
   - Graceful job cancellation with confirmation dialog (`POST /api/jobs/{job_id}/cancel`).

3. **Candidate Review & Video Player:**
   - Ranked highlight cards with heuristic scores, spoken transcript excerpts, duration tags, and real extracted keyframe thumbnails.
   - Inline video playback modal streaming rendered clips via HTML5 video (`/api/jobs/{job_id}/clips/{clip_id}/stream`).
   - One-click direct MP4 downloads (`/api/jobs/{job_id}/clips/{clip_id}/download`).

4. **Custom Thumbnail Editor:**
   - Real keyframe thumbnail preview with timestamp indicator.
   - Video scrubber to select and capture an exact video frame timestamp (`/thumbnail/custom`).
   - Custom thumbnail image upload (`.jpg`, `.png`, `.webp`) with auto-scaling to clip aspect ratio (`/thumbnail/upload`).
   - Actions to reset to default frame (`/thumbnail/reset`) or re-extract frame (`/thumbnail/regenerate`).

5. **Project Management (`Projects` Tab):**
   - Create, list, switch, rename, edit settings, and delete local projects.
   - Project-level hardware preferences and metadata storage.
   - One-click Windows File Explorer integration to open project folders, clips, thumbnails, and source downloads.

6. **System & Hardware Status (`Settings` Tab):**
   - FFmpeg, FFprobe, and storage writability health checks.
   - Hardware detection details (GPU name, CUDA availability, and active runtime).

---

## Development & Build Commands

All commands are run from the `frontend/` directory:

```powershell
# Install dependencies
npm install

# Start Vite development server (http://127.0.0.1:5173)
npm run dev

# Run Oxlint linter
npm run lint

# Run Node test suite (API client tests)
npm test

# Build production distribution (to dist/)
npm run build

# Preview production build locally
npm run preview
```

---

## API Integration

The frontend communicates with the local backend using standard `fetch` wrappers defined in `src/lib/api.js`. The default backend base URL is `http://127.0.0.1:8000`, configurable via `VITE_API_URL` if needed.
