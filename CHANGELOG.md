# Changelog — Clipper AI

All notable changes to the Clipper AI local-first video clipping engine are documented in this file.

---

## [v0.2.0-mvp] — 2026-10-11

### Added
- **Native YouTube Media Ingestion Adapter:**
  - Automated extraction of eligible public YouTube videos using official YouTube oEmbed metadata coupled with `yt-dlp`.
  - Fallback workflow with dedicated dropzone for matching source videos exported from YouTube Studio when URLs are private, age-restricted, or geoblocked.
- **SSRF & URL Input Security Controls:**
  - Strict host, IP, and scheme validation in `validate_url()` preventing server-side request forgery (SSRF) against loopback (`127.0.0.1`), link-local (`169.254.169.254`), and private subnets before initiating network requests.
  - Synchronous format validation returning structured `INVALID_YOUTUBE_URL` and `UNSUPPORTED_URL_SCHEME` errors.
- **Automated Failure Recovery & Process Protection:**
  - Startup lifespan hook `recover_interrupted_jobs()` that automatically transitions in-flight (`processing`/`downloading`/`transcribing`) jobs to `failed` with code `SERVER_INTERRUPTED` and safely purges temporary render workspaces.
  - Server-side concurrency guard (`MAX_CONCURRENT_JOBS=1`) that synchronously rejects duplicate submissions with HTTP 429 `CONCURRENCY_LIMIT_REACHED` independent of client UI state.
  - Ingestion disk-space threshold enforcement rejecting jobs with HTTP 507 `INSUFFICIENT_DISK_SPACE` before downloading media or exhausting local storage.
  - Non-destructive workspace management ensuring user-owned files outside `data/jobs/<job_id>/` are preserved without risk of corruption or deletion.
- **Service Launcher & Port Guardian:**
  - Preflight environment verification in `start-clipper.ps1 -CheckOnly` validating Python, Node.js, and FFmpeg/FFprobe availability.
  - Safe shutdown in `stop-clipper.ps1` that checks process executable names (`python`, `node`, `uvicorn`) before stopping services on ports 8000 and 5173, preventing accidental termination of unrelated third-party software unless `-Force` is provided.
- **Headless Edge Browser Automation Suite:**
  - Real browser end-to-end verification via Chrome DevTools Protocol (CDP) covering dashboard load, metadata inspection, progress indicators, preview dialogs, and error alerts.

### Changed
- **Speech Transcription Stack:**
  - Upgraded and pinned `faster-whisper>=1.2.1` and `av==19.0.1` for full compatibility with Python 3.14 on Windows.
- **Frontend Dashboard:**
  - Enhanced tactile dark-mode UI with responsive duration chips (10s, 20s, 30s, 45s, 60s), framing presets (9:16, 1:1, 16:9), and subtitle style selectors (`clean`, `bold`, `minimal`, `none`).
  - Added live download and transcription progress indicators with honest percentage and stage reporting.

### Fixed
- Fixed unhandled process termination in `stop-clipper.ps1` that could target non-Clipper software on shared development ports.
- Fixed PyAV audio decode keyword mismatch on Python 3.14.
- Fixed job directory cleanup on FFprobe media validation failure.

---

## [v0.1.0-mvp] — 2026-10-09

### Added
- Initial local-first MVP implementation:
  - Drag-and-drop local video file upload (up to 1000 MB).
  - FFprobe stream validation and metadata probing.
  - Local speech transcription using `faster-whisper`.
  - Deterministic candidate clip selection based on vocal energy and pauses.
  - FFmpeg 9:16 vertical crop, scaling, and subtitle burn-in.
  - SQLite job persistence and FastAPI REST API.
  - React + Vite web dashboard.
