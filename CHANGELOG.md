# Changelog — Clipper AI

All notable changes to the Clipper AI local-first video clipping engine are documented in this file.

---

## [v0.2.0-rc5] — Windows File Locking, Editor Clip Finalization & Release Gate — 2026-10-17

### Fixed
- **Windows File Lock & `[WinError 5] Access is denied` in Clip Rendering / Editor Import:**
  - Diagnosed and fixed the Win32 `MoveFileEx` sharing violation (`[WinError 5] Access is denied`) occurring when attempting to `os.replace` rendered temporary clips to `clip.mp4` while the file is held by an active streaming reader (e.g. browser preview `<video>` player or HTTP partial-content stream).
  - Implemented `promote_temp_mp4_to_final` in `backend/app/render.py` featuring:
    1. Pre-validation of temporary MP4 with FFprobe (`probe_video`) before any replacement attempt.
    2. Bounded retry loop (6 attempts) with exponential backoff (0.05s to 1.6s) to absorb transient antivirus, indexer, or closing reader locks.
    3. Windows-safe fallback: when `os.replace` encounters `WinError 5` or `WinError 32`, writes to an immutable unique clip file (`clip_<uuid>.mp4`) and updates `clip.json` only after complete validation, ensuring no active reader handle collisions.
    4. Destination protection: existing valid rendered clips are NEVER unlinked or corrupted when replacement fails; raises structured `FILE_LOCKED_BY_SYSTEM` error with actionable remediation.
  - Expanded thread-level locking (`get_clip_lock(job_id, candidate_id)`) across the complete candidate render pipeline, preventing duplicate concurrent FFmpeg renders and collisions for the same candidate clip.
  - Switched temporary filenames from PID+timestamp to globally unique UUIDs (`clip_temp_<uuid>.mp4`) to eliminate concurrent filename collisions.
  - Added fast-path validation in `register_ai_clip_media_asset` (`backend/app/editor.py`) to bypass redundant re-renders when the destination clip is already rendered and valid.
  - Updated `handleOpenInEditor` in `frontend/src/App.jsx` to close active preview modals and unmount HTML5 video elements before triggering import, releasing browser read locks.
- **Regression Test Suite:**
  - Added `backend/tests/test_winerror5_render_promotion.py` with 11 comprehensive tests validating promotion, transient sharing violation retries, persistent bounded failures, valid destination preservation, FFmpeg failure cleanup, invalid temp file rejection, concurrent render locking, cancellation cleanup, editor import, and real Windows file locking.

---

## [v0.2.0-rc5] — Phase 17: Real-World Acceptance Testing & Release Gate — 2026-10-15

### Added
- **Representative Media Testing Suite (`scratch/test_representative_media_acceptance.py`):**
  - Tested complete pipeline across 7 distinct representative media types: short speech clip, longer talking-head lecture, gaming action with background SFX, music soundtrack with zero speech, multi-speaker panel interview, vertical 9:16 mobile video, and short low-density video.
  - Verified robust handling of zero-candidate scenarios with transparent heuristic explanations and zero application crashes.
- **Animation & Composition Quality Suite (`scratch/test_composition_quality_suite.py`):**
  - End-to-end synthetic quality pass testing dynamic opacity keyframing, rotation without border clipping, scale animations, color grading, highlights/shadows, audio volume keyframes, and frame extraction at $t=0.5, 1.5, 2.5$.
- **Isolated Directory-with-Spaces Release Gate (`scratch/test_rc4_isolated_install.py`):**
  - Confirmed archive extracts and launches cleanly from directories whose paths contain spaces (`Clipper Space Test Dir`).

### Fixed
- **Editor Project List Serialization Error:**
  - Resolved HTTP 500 error on `GET /api/editor/projects` caused by strict Pydantic validation when legacy or test projects in SQLite contained media assets without required `name`, `stream_url`, or `created_at` fields.
  - Provided safe default values in `EditorMediaAsset` and graceful per-project model parsing in `list_editor_projects_endpoint`.
- **Multiprocessing Orphan Termination on Shutdown:**
  - Enhanced `stop-clipper.ps1` to query and terminate all child processes (`ParentProcessId`) before stopping parent services, preventing lingering `multiprocessing.spawn` workers holding port 8000.

---

## [v0.2.0-rc4] — Phase 16: Final Editor Integration, Browser QA & Release Readiness — 2026-10-15

### Added
- **Continuous Dynamic Opacity Keyframe Animation in FFmpeg Export:**
  - Implemented per-frame continuous opacity evaluation using FFmpeg `geq` filter (`format=yuva420p,geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':a='alpha(X,Y)*(<expr_T>)'`).
  - Scales alpha continuously across time using uppercase `T` expressions while multiplying with `alpha(X,Y)` to preserve transparent boundary margins created by rotation without corner artifacts.
  - Full support for linear, hold, and smooth (cosine) interpolation curves matching preview and export behavior.
  - Added automated frame-inspection verification test (`test_15_dynamic_opacity_keyframe_render`) proving continuous luma progression across keyframed timestamps.
- **Full 14-Step End-to-End Acceptance Pass (`tests/manual_e2e_acceptance.py`):**
  - Validated complete real-world workflow from live server startup, local video upload, media probing, transcription and candidate selection, editor project creation, media asset import, multitrack timeline assembly, clip transform and color adjustments, continuous keyframes, optimistic concurrency versioning, project reload persistence, multitrack MP4 export, FFprobe stream probing, and immediate cancellation with temp workspace cleanup.

### Changed
- **Editor Media Upload Route (`main.py`):**
  - Enhanced `/api/editor/media/upload` to seamlessly accept `project_id` via multipart form data or URL query parameter, automatically associating uploaded assets into the project media bin.
- **Workspace Lifecycle Cleanup (`composition.py`):**
  - Enforced guaranteed removal of per-job temporary render workspaces (`data/render_workspaces/{render_id}`) in a `finally:` block across all execution paths (success, user cancellation, or unexpected errors), preventing stale workspace accumulation.

---

## [Phase 15: Advanced Editor QA & Animation Export Reliability] — 2026-10-15

### Added
- **Continuous Dynamic Scale & Rotation Keyframe Animation in FFmpeg Export:**
  - Implemented per-frame dynamic scale keyframe evaluation (`scale=w='trunc(...)':h='trunc(...)':eval=frame`) preserving clip-relative keyframe timing across linear, hold, and smooth (cosine) interpolation.
  - Implemented continuous rotation keyframe animation (`format=yuva420p,rotate=a='...':c=none:ow='hypot(iw,ih)':oh='hypot(iw,ih)'`) preventing corner clipping or black borders by expanding the bounding box to hypotenuse dimensions with transparent margins.
  - Overlay centering with dynamic expression math `'(W-w)/2+(expr_x)'` and `'(H-h)/2+(expr_y)'` ensuring rotated and scaled elements remain centered without drifting.
- **Highlights & Shadows Color Grading Pipeline:**
  - Added FFmpeg `colorlevels` filter integration to `build_color_filter_string()` for highlights and shadows adjustments.
  - Neutral settings bypass (`enabled=False` or all zero adjustments) to avoid unnecessary FFmpeg filter graph overhead.
  - Added highlights/shadows CSS filter approximation in `VideoPlayer.jsx` to ensure preview consistency with exports.
- **Comprehensive Phase 15 Editor QA Suite (`test_phase15_editor_qa.py`):**
  - 14 automated tests covering dynamic scale/rotation rendering, color grading pixel verification via FFmpeg showinfo, visual effects (blur, sharpen, vignette, grayscale, sepia, fades), boundary clamping, 10ms keyframe de-duplication, split continuity, and render recovery.

### Changed
- **Multitrack Composition Pipeline (`composition.py`):**
  - Integrated transform crop (`crop=w=in_w*...:h=in_h*...:x=in_w*...:y=in_h*...`) before scaling and canvas fitting.
  - Enhanced overlay coordinates calculation to support centered placement of scaled/rotated clips.

---

## [v0.2.0-mvp] — 2026-10-14

### Added
- **Phase 6: Product Polish, Windows Packaging & Diagnostics:**
  - Enhanced `start-clipper.ps1` with comprehensive preflight diagnostics: checks Python $\ge 3.10$, Node.js $\ge 18$, full paths to FFmpeg/FFprobe binaries, local Whisper model caching status (`data/models`), hardware compute mode & CUDA 12 runtime loadability, and workspace drive disk capacity ($\ge 2$ GB).
  - Enhanced `stop-clipper.ps1` with WMI/CIM command-line inspection, guaranteeing that only processes owned by Clipper AI are terminated.
  - Built-in single-process production mode in FastAPI backend serving Vite production distribution directly from root (`/`) and static assets (`/assets/*`).
  - Added "About Clipper AI & System Diagnostics" modal accessible from sidebar and navigation.
  - Added user confirmation modals for destructive actions (storage cleanup, project deletion) and unsaved edits (transcript editor and creator metadata).
  - Standalone packaging evaluation and architectural tradeoff analysis in `PACKAGING.md`.
- **Phase 5: Candidate Quality Intelligence & Context-Aware Selection:**
  - Multi-factor heuristic scoring evaluating opening hooks, speech density, and lexical energy.
  - Natural-language instruction parser and rule-based filter matching intents without paid LLM APIs.
  - Creator metadata editor (custom title, description, platform-specific hashtags, and target distribution platform) persisted to SQLite and export manifests.
  - Candidate re-selection modal allowing re-scoring with custom clip counts and prompt overrides.
- **Phase 4: Batch Export, Timeline Trimmer & Storage Management:**
  - Comprehensive ZIP export package endpoint (`/api/jobs/{job_id}/export-package`) bundling selected MP4 clips, SRT/VTT subtitles, thumbnails, transcript JSON, and `manifest.json`.
  - Timeline trimmer component with millisecond-precision audio-pause snapping and on-demand re-rendering.
  - Storage analytics (`/api/storage/stats`) and safe temporary workspace cleanup (`/api/storage/cleanup`) with dry-run inspection.
- **Native YouTube Media Ingestion Adapter:**
  - Automated extraction of eligible public YouTube videos using official YouTube oEmbed metadata coupled with `yt-dlp`.
  - Fallback workflow with dedicated dropzone for matching source videos exported from YouTube Studio when URLs are private, age-restricted, or geoblocked.
- **SSRF & URL Input Security Controls:**
  - Strict host, IP, and scheme validation in `validate_url()` preventing server-side request forgery (SSRF) against loopback (`127.0.0.1`), link-local (`169.254.169.254`), and private subnets before initiating network requests.
  - Synchronous format validation returning structured `INVALID_YOUTUBE_URL` and `UNSUPPORTED_URL_SCHEME` errors.
- **Automated Failure Recovery & Process Protection:**
  - Startup lifespan hook `recover_interrupted_jobs()` that automatically transitions in-flight jobs to `failed` with code `SERVER_INTERRUPTED` and safely purges temporary render workspaces.
  - Server-side concurrency guard (`MAX_CONCURRENT_JOBS=1`) that synchronously rejects duplicate submissions with HTTP 429 `CONCURRENCY_LIMIT_REACHED`.
  - Ingestion disk-space threshold enforcement rejecting jobs with HTTP 507 `INSUFFICIENT_DISK_SPACE`.
- **Custom Thumbnail Editor & Windows Explorer Integration:**
  - Custom keyframe extraction, thumbnail upload, reset, and direct opening of project and download folders via Windows Explorer.

### Changed
- **Speech Transcription Stack:**
  - Upgraded and pinned `faster-whisper>=1.2.1` and `av==19.0.1` for full compatibility with Python 3.14 on Windows.
- **Frontend Dashboard:**
  - Upgraded UI to v0.2.0-mvp with responsive tactile dark-mode layout, live system telemetry, and unsaved-changes protection.

### Fixed
- Fixed process termination in `stop-clipper.ps1` to prevent terminating unrelated third-party Python or Node processes on shared ports.
- Fixed PyAV audio decode keyword mismatch on Python 3.14.
- Fixed job directory cleanup on FFprobe media validation failure.
- Fixed storage cleanup response handling in API routing.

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
