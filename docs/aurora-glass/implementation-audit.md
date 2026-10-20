# Ezy-Clipper — Aurora Glass Implementation Audit

**Date:** 2026-10-20
**Phase:** Phase A — Codebase Audit & Architecture Verification
**Authoritative Specification:** `Ezy Clipper Premium UI Plan (Aurora Glass).md`
**Baseline Test Results:** 108/108 frontend tests passing, 375/375 backend unittests passing, Vite build successful (0 errors).

---

## 1. Existing Application Architecture

Ezy-Clipper is a local-first desktop creative studio for turning long-form videos into short clips.
- **Frontend:** React 19.2.8 + Vite 8.3.4 SPA, with CSS custom properties and component-scoped styling. Runs on `http://127.0.0.1:5173` in development or statically served by FastAPI.
- **Backend:** Python 3.14 + FastAPI 0.143 + Starlette REST API on `http://127.0.0.1:8000`.
- **Media Engine:** Native FFmpeg 9.0.2 / FFprobe with NVIDIA NVENC (`h264_nvenc`) acceleration and deterministic CPU fallback (`libx264`).
- **Speech Engine:** Local `faster-whisper` (CTranslate2) with cached Whisper weights in `data/models/whisper`.
- **Face & Framing Detection:** OpenCV lightweight YuNet ONNX model for 9:16 portrait re-centering.
- **Persistence:** Local SQLite database (`data/jobs.sqlite` with WAL mode) and disk workspaces in `data/jobs/`, `data/projects/`, and `data/editor_media/`.

---

## 2. Current Routes and Screens

The application currently routes via state-based tab switching in `src/App.jsx` (`activeTab` state), rendered inside a two-column shell (`NavigationRail` + `ApplicationHeader` + `main.studio-stage`):

| Current Tab ID | Screen Name | Component | Status & Role |
|---|---|---|---|
| `projects` | Projects Hub | `src/components/screens/ProjectsWorkspace.jsx` | Project list, quick stats, new project modal, rename/delete modals. |
| `create` / `new` | Create Clips | `src/components/screens/ClipCreationWorkspace.jsx` | Media upload/URL input, duration/aspect-ratio/count/framing settings, job dispatch. |
| `generation` | AI Generation & Results | `src/components/screens/GenerationResultsWorkspace.jsx` | Combined pipeline tracker (7 stages) and candidate results grid/review player. |
| `editor` | Professional Video Editor | `src/components/screens/EditorWorkspace.jsx` / `src/components/editor/VideoEditor.jsx` | Multi-track timeline, canvas gizmo, properties inspector, media bin, caption panel. |
| `captions` | Caption Studio | `src/components/screens/CaptionStudioWorkspace.jsx` | Editable transcript, caption styling presets, SRT export, burned MP4 re-render. |
| `export` | Export & Storage Settings | `src/components/screens/ExportSettingsWorkspace.jsx` | Render quality, aspect ratio, hardware acceleration status, storage stats & cleanup. |

### Planned Aurora Glass Screen-to-Route Mapping:
The specification introduces a dedicated **Processing Screen** (`processing`) while separating it from **AI Results** (`results` / `generation`), adds a **Splash & Onboarding Modal**, an omni-present **Command Palette** (`Ctrl+K`), and a unified **Settings & Storage** modal/screen:
1. `splash-onboarding`: First-launch modal (auto-triggered on first visit or via Help/Settings).
2. `projects`: Projects Hub (Hero strip, Quick drop bar, Recent project resume, All projects tilt grid, Film-reel crystal).
3. `create`: Create Clips (Two-column layout: 3D drop portal + progressive settings stack).
4. `processing`: Dedicated Processing Screen (Neural footage tunnel, 7-node active pipeline, live ticker, live transcript, cancel/background controls).
5. `results`: AI Results (Cover-flow 3D carousel, Solar Amber hook orb, review player, ranked candidate list with breakdown).
6. `editor`: Professional Video Editor (Tilting 3D phone stage, collapsible media bin & inspector, multi-track magnetic timeline, floating toolbar).
7. `captions`: Caption Studio (3-column layout: transcript search & editing, device preview with animations, style preset cards, word-level strip).
8. `export`: Export Center (Format & quality choices, boarding pass summary ticket, animated render-engine core, real export history).
9. `settings`: Dedicated Settings & Storage (General, Performance, Models, Storage breakdown, Shortcuts, Appearance).
10. Global Overlays: Command palette (`Ctrl+K`), Aurora glass toasts, blurred confirmation dialogs.

---

## 3. Existing Feature-to-API Mapping

| Feature / Screen Requirement | API Endpoint / Function | Status in Codebase |
|---|---|---|
| Health check & model status | `GET /api/health` -> `fetchHealth()` | Verified, operational |
| System diagnostics & hardware info | `GET /api/hardware` -> `fetchHardwareInfo()` | Verified, operational |
| System capabilities probe | `GET /api/system/capabilities` -> `fetchSystemCapabilities()` | Verified, operational |
| Local video file upload | `POST /api/jobs` (multipart) -> `uploadVideoJob()` | Verified, operational (max 1000MB) |
| YouTube & remote URL import | `POST /api/jobs/import-url` -> `importVideoFromUrl()` | Verified, operational |
| YouTube metadata inspection | `POST /api/jobs/inspect-url` -> `inspectYouTubeUrl()` | Verified, operational |
| Job pipeline polling | `GET /api/jobs/{id}` -> `fetchJobStatus()` | Verified, operational (7 stages) |
| Job cancellation | `POST /api/jobs/{id}/cancel` -> `cancelJob()` | Verified, operational |
| Job candidate clips | `GET /api/jobs/{id}/candidates` -> `fetchCandidates()` | Verified, operational |
| Candidate reselection | `POST /api/jobs/{id}/reselect` -> `reselectCandidates()` | Verified, operational |
| Video streaming & playback | `GET /api/jobs/{id}/clips/{cand_id}/stream` -> `getClipStreamUrl()` | Verified, operational |
| Video download | `GET /api/jobs/{id}/clips/{cand_id}/download` -> `getClipDownloadUrl()` | Verified, operational |
| Clip thumbnails | `GET /api/jobs/{id}/clips/{cand_id}/thumbnail` | Verified, operational |
| Project management (CRUD) | `/api/projects` -> `fetchProjects()`, `createProject()`, etc. | Verified, operational |
| Editor project persistence | `/api/editor/projects` -> `fetchEditorProject()`, `saveEditorProject()` | Verified, operational |
| Timeline clip import | `/api/editor/projects/{id}/import-clip` -> `importAIClipToEditor()` | Verified, operational |
| Editor render dispatch | `POST /api/editor/projects/{id}/renders` -> `startEditorRender()` | Verified, operational |
| Storage statistics | `GET /api/storage/stats` -> `fetchStorageStats()` | Verified, operational |
| Safe cache cleanup | `POST /api/storage/cleanup` -> `cleanupStorage()` | Verified, operational |
| Open Explorer folder | `POST /api/storage/open-folder` -> `openStorageFolder()` | Verified, operational |
| Custom thumbnail upload & reset | `POST/DELETE /api/jobs/{id}/clips/{cand_id}/thumbnail` | Verified, operational |
| Transcript fetching & update | `GET/PATCH /api/jobs/{id}/transcript` -> `fetchTranscript()`, `updateTranscript()` | Verified, operational |
| Re-render clip with new captions | `POST /api/jobs/{id}/clips/{cand_id}/rerender` -> `rerenderClip()` | Verified, operational |

---

## 4. Reusable Components and Design-System Constraints

1. **Existing Base:**
   - React 19 functional components with hooks.
   - Design tokens currently in `frontend/src/index.css` and `frontend/src/App.css`.
   - Workspace modules in `src/components/screens/`.
   - Modern editor in `src/components/editor/VideoEditor.jsx`.
2. **Constraints & Rules:**
   - No paid APIs, cloud GPUs, or mock-only data.
   - Strict input validation, zero shell injection risk (all subprocess args passed as arrays).
   - Responsive design must function cleanly across 1920x1080, 1440x900, 1366x768, and <1100px.
   - All 3D moments must have lightweight 2D CSS/canvas fallbacks and obey `prefers-reduced-motion` and user setting (High / Balanced / Off).

---

## 5. Current Runtime Errors and Lint Status

- **Unused Variable Warnings in `App.jsx`:** 115 linter warnings in `oxlint` due to state and helper functions previously duplicated between `App.jsx` and extracted workspace components (`handleDragOver`, `handleDragLeave`, `handleDrop`, `handleFileInputChange`, `handleClipCountPreset`, `handleCustomClipCountChange`, `handleRequestCancel`, `handleConfirmCancel`, `handleReset`, `handleOpenStorageFolder`, `handleOpenThumbnailEditor`, `handleOpenPreview`, etc.).
- **Missing Event Handlers Tested:** `handleInspectYoutube` and `handleStartClipping` were verified and passed in tests `ui_regression_url_inspect.test.js`.
- **CSS Workspaces Integrity:** Tested and verified in `ui_regression_css_workspaces.test.js`.

---

## 6. Existing Test Commands

- **Frontend Tests:** `npm test` (or `node --test tests/*.test.js`) — 108 tests passing.
- **Frontend Build:** `npm run build` (`vite build`) — passing with zero errors.
- **Frontend Lint:** `npm run lint` (`oxlint`) — 0 errors, 115 unused variable warnings.
- **Backend Tests:** `& "d:\Clipper Ai\backend\.venv\Scripts\python.exe" -m unittest discover tests` — 375 tests passing.

---

## 7. Risks and Implementation Decisions

1. **Architecture Preservation:** Work directly inside existing screens and components. Do not blow away working API connections or timeline logic.
2. **Dedicated Processing Route:** `activeTab === 'processing'` will cleanly display the 7-stage neural pipeline whenever a job is active or running, with seamless navigation to `results` upon completion or `projects`/`create` on cancel.
3. **Aurora Glass CSS System:** Implement tokens in `frontend/src/index.css` with exact values from the spec:
   - Void (`#07080C`), Obsidian (`#0E1016`), Graphite (`#161923`), Aurora Violet (`#8B7CFF`), Aurora Cyan (`#3DE0FF`), Aurora Magenta (`#FF5CC8`), Solar Amber (`#FFC86B`), Mint (`#4DF0B0`), Coral (`#FF6B7A`).
   - Signature gradient: `linear-gradient(135deg, #8B7CFF, #3DE0FF, #FF5CC8)`.
   - Materials: Hairline `rgba(255, 255, 255, 0.07)`, backdrop-filter `blur(24px-40px)`, 4-6% white tint, top-edge 10% highlight.
4. **Lightweight 3D and Performance:**
   - Use CSS 3D transforms, SVG, and HTML5 Canvas with `requestAnimationFrame` for maximum 60fps performance and zero heavy WebGL bundle bloat.
   - Implement 3D Quality toggle (`High`, `Balanced`, `Off`) in settings and respect `prefers-reduced-motion`.
5. **Command Palette (`Ctrl+K`):** Global listener navigating directly to all screens, triggering New Project, Import Video, Settings, Storage Cleanup, and project search.
