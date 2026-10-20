# Ezy-Clipper UI Redesign — Pre-Implementation Audit (Phase A)

**Date:** 2026-10-19
**Application:** Ezy-Clipper (v0.2.0)
**Target Visual Specification:** Stitch Project `11378948626694095095` (*Ezy-Clipper — Next Generation Studio*)
**Design System:** `Kinetic Dark Pro` (`assets/d04b58bb32f34519a48c1e2fba1cdcb4`)

---

## 1. Executive Summary & Repository Status

A comprehensive codebase audit was conducted across `D:\Clipper Ai` to establish exact baseline invariants before implementing the new UI design.

- **Git Branch:** `feature/ui-performance-multilingual-captions`
- **Working Tree State:** Clean with untracked user files (`benchmark_nvenc_report.json`, `decisons.md`).
- **File Safety Rules:** `decisons.md` and `benchmark_nvenc_report.json` are strictly preserved without modification. No git commits or pushes will be performed.
- **Frontend Stack:** React 19.2.8, Vite 8.3.4, native Node `--test` test runner, Oxlint 1.81.0.
- **Backend Stack:** FastAPI / Python 3.11+, SQLite local job and editor storage, faster-whisper (CTranslate2), FFmpeg 6.x + FFprobe, NVIDIA NVENC hardware acceleration with CPU `libx264` fallback.
- **Baseline Test Pass Rate:** 100% (102 of 102 tests passing across 16 test suites in 224ms).
- **Baseline Production Build:** Successful (`vite build` completes in 503ms, generating client assets without errors).

---

## 2. Current Application Structure & Architecture

```
d:\Clipper Ai\
├── backend/
│   ├── app/
│   │   ├── main.py                     # FastAPI application endpoints
│   │   ├── config.py                   # Storage, limits, model configurations
│   │   ├── database.py                 # SQLite models for jobs & editor projects
│   │   ├── routers/
│   │   │   ├── jobs.py                 # Video upload, URL import, polling, candidates
│   │   │   ├── editor.py               # Multitrack timeline project persistence & render queue
│   │   │   ├── system.py               # Hardware info, CUDA setup, storage cleanup
│   │   │   └── captions.py             # SRT import/export, transcript generation
│   │   └── services/                   # Media demuxing, faster-whisper, FFmpeg pipeline
├── frontend/
│   ├── package.json                    # React 19, Vite 8, oxlint
│   ├── src/
│   │   ├── App.jsx                     # Core application shell & screen orchestrator (4647 lines)
│   │   ├── App.css                     # Primary styles (168 KB)
│   │   ├── index.css                   # Global CSS custom properties (Obsidian tokens)
│   │   ├── main.jsx                    # React 19 DOM bootstrap
│   │   ├── ErrorBoundary.jsx           # Top-level runtime crash protector
│   │   ├── lib/
│   │   │   └── api.js                  # Typed API client with 40+ endpoints & robust error parsing
│   │   └── components/
│   │       ├── TimelineTrimmer.jsx     # Dual-handle range trimmer
│   │       ├── CUDASetupModal.jsx      # Diagnostic modal for NVIDIA CUDA configuration
│   │       └── editor/
│   │           ├── VideoEditor.jsx     # Adapter delegating to ModernVideoEditor
│   │           ├── ModernVideoEditor.jsx # Full-featured NLE workspace
│   │           ├── ModernTimeline.jsx  # Multi-track magnetic snapping timeline
│   │           ├── ModernVideoPlayer.jsx # Synchronized video playback canvas
│   │           ├── ModernInspector.jsx # Docked properties & transform panel
│   │           ├── ModernMediaBin.jsx  # Media pool asset manager & file importer
│   │           ├── ModernCaptionsPanel.jsx # Subtitle segment editor & SRT generator
│   │           ├── ModernExportModal.jsx # NLE render launcher & queue monitor
│   │           ├── EditorHeader.jsx    # Top editor navigation & version state
│   │           ├── EditorPlaybackControls.jsx # Transport controls & timecode scrub
│   │           ├── InteractiveCanvasGizmo.jsx # Interactive bounding-box transformer
│   │           ├── WaveformRenderer.jsx # Audio peak waveform canvas
│   │           └── editor.css          # Editor layout & timeline stylesheet
└── docs/                               # Documentation, release notes & pilot guides
```

---

## 3. Existing Routes, Screens, and Navigation Flow

The current frontend uses a state-driven view-switching architecture in `App.jsx`:
- **Current Tab Identifier:** `activeTab` with state values:
  - `'new'`: AI Clip Creation & Setup + Generation & Candidate Results (currently combined into a single continuous view).
  - `'editor'`: Professional NLE Clip Editor (`ModernVideoEditor`).
  - `'projects'`: Creative Workspace Project Library (Project list, status, actions).
  - `'settings'`: System Capabilities, Hardware Telemetry, Storage Cleanup, CUDA diagnostics.

### Target 6-Screen Architecture (Stitch Redesign):
1. **Screen 1 (`a811ec7e056a4879850c49a78d422132`): Projects / Creative Workspace**
   - Workstation hub with left dock rail, active queue banner, 4-card project grid, search & filter pills, and quick ingest dropzone.
2. **Screen 2 (`e465337fed8144daaf1b0308f4d64cfe`): AI Clip Creation & Setup**
   - Dedicated source setup screen with 16:9 master video preview, chapter trimmer, and docked parameter rail (Viral Objectives, Aspect Ratios, Duration ranges, Subtitle options, Radiant Generate CTA).
3. **Screen 3 (`ffe8e2d481f24986bd91048423a0ba7c`): AI Generation & Results**
   - Active generation pipeline stepper (Demux → Whisper → Viral Hooks → 9:16 Framing), split-view review player (left), and live candidate card grid with virality scores & tags (right).
4. **Screen 4 (`7afd11880e64413087ff11701516a137`): Professional Clip Editor**
   - Desktop NLE layout with Media Bin (left), 9:16 vertical viewport with speaker face tracking gizmo (center), docked properties inspector (right), and full-width multi-track timeline commanding ~48% vertical height.
5. **Screen 5 (`102e83d44f7641a6a5f7c86937015ab8`): Dedicated Caption Studio**
   - 3-column subtitle suite: 9:16 video player with burned-in subtitles (left), timestamped segment editor with side-by-side original English audio transcription vs. target language translation (center), and typography / animation preset inspector (right).
6. **Screen 6 (`4014e3ac95f545c4be78e8fe74e351a9`): Export Center & Settings**
   - Two-column production mastering suite: Export configuration presets (left) and active render queue, completed export history, failure recovery actions, and local disk storage / model cache footprint gauges (right).

---

## 4. Reusable Components & API Integrations

### Reusable Core Components:
- **`ModernVideoEditor`**: Handles multi-track timeline state, undo/redo stacks (50 levels), optimistic concurrency version counters (`HTTP 409` conflict prevention), and project synchronization.
- **`ModernTimeline`**: Renders 5 stacked tracks (Captions `C1`, B-roll `V2`, Video `V1`, Speech Audio `A1`, Music `A2`), magnetic snapping, clip boundary trimming, and split tools.
- **`ModernVideoPlayer`**: Master playback clock driving both preview canvas and timeline playhead.
- **`ModernMediaBin`**: Multi-format ingestion (`.mp4`, `.mov`, `.webm`, `.mkv`), duration calculation, and automated timeline insertion.
- **`ModernCaptionsPanel`**: SRT import/export, subtitle segment editing, and transcript generation.
- **`ModernExportModal`**: High-performance NVENC / CPU render job dispatcher and real-time polling queue.
- **`TimelineTrimmer`**: Range selection slider for source video boundaries.
- **`CUDASetupModal`**: Diagnostic helper for NVIDIA GPU hardware verification.

### Active API Endpoints (`frontend/src/lib/api.js`):
- **Health & Capabilities:** `fetchHealth`, `fetchHardwareInfo`, `fetchSystemCapabilities`, `refreshSystemCapabilities`
- **Ingestion & Jobs:** `uploadVideoJob`, `importVideoFromUrl`, `fetchJobStatus`, `cancelJob`, `inspectYouTubeUrl`
- **AI Candidates & Transcripts:** `fetchTranscript`, `updateTranscript`, `fetchCandidates`, `reselectCandidates`, `rerenderClip`
- **Streaming & Assets:** `getClipStreamUrl`, `getClipDownloadUrl`, `getClipThumbnailUrl`, `getJobExportPackageUrl`, `openStorageFolder`
- **Projects (Clips):** `fetchProjects`, `createProject`, `updateProject`, `deleteProject`
- **NLE Projects (Editor):** `fetchEditorProjects`, `fetchEditorProject`, `createEditorProject`, `saveEditorProject`, `deleteEditorProject`
- **NLE Subtitles:** `importSRTSubtitles`, `exportSRTSubtitles`, `generateCaptionsFromTranscript`, `fetchCampaignPresets`
- **NLE Rendering:** `startEditorRender`, `fetchEditorRenderStatus`, `fetchEditorRenders`, `cancelEditorRender`, `retryEditorRender`, `getEditorRenderDownloadUrl`
- **Storage Management:** `fetchStorageStats`, `cleanupStorage`

---

## 5. Design-to-Functionality Mapping & Functional Gaps

| Redesign Element | Stitch Design ID | Backed by Existing Codebase? | Implementation Strategy |
| :--- | :--- | :---: | :--- |
| **Workspace Projects Hub** | Screen 1 | **Yes** | Direct connection to `fetchProjects()`, `fetchJobs()`, local project cards, and quick file dropzone. |
| **AI Clip Setup Rail** | Screen 2 | **Yes** | Direct connection to `uploadVideoJob`, `importVideoFromUrl`, aspect ratio, duration, and smart framing params. |
| **Pipeline Stepper & Candidate Grid** | Screen 3 | **Yes** | Uses real `fetchJobStatus()` polling and `fetchCandidates()` results. No simulated telemetry. |
| **Professional NLE Editor** | Screen 4 | **Yes** | Fully backed by `ModernVideoEditor`, multi-track timeline, inspector, and audio waveforms. |
| **Timestamped Caption Editing** | Screen 5 | **Yes** | Fully backed by `updateTranscript`, `importSRTSubtitles`, and `exportSRTSubtitles`. |
| **Multilingual Translation View** | Screen 5 | **Proposed / Planned** | Render the side-by-side comparison layout with explicit `[PLANNED ARCHITECTURE]` labels. Do not pretend translation engine is active. |
| **Export Queue & Settings** | Screen 6 | **Yes** | Direct connection to `fetchEditorRenders`, `startEditorRender`, `fetchHardwareInfo`, `fetchStorageStats`, and `cleanupStorage`. |

---

## 6. Risks, Constraints & Safeguards

1. **Window Size Invariant (1366 × 768):** At 768px height, the multi-track timeline and video preview must both remain comfortably visible. We will ensure adaptive vertical proportions with min-height guards on the preview monitor (min 320px) and collapsible timeline tracks.
2. **State Decoupling:** In the existing app, Screen 2 (Setup) and Screen 3 (Results) were rendered conditionally within `activeTab === 'new'`. We will cleanly separate them into dedicated top-level navigation states (`'create'` and `'generation'`) with smooth automatic transitions when jobs are submitted.
3. **No Breaking Backend Contracts:** All API payloads (`FormData`, JSON bodies) must remain identical to ensure zero regressions in backend job processing.
4. **CSS Token Consistency:** We will replace the legacy `Obsidian` color tokens in `index.css` with the authoritative `Kinetic Dark Pro` tokens (`#0C0D12` graphite canvas, `#141620` elevated docks, `#1A1D29` surfaces, `#9A8CFF` violet accent, `#79A7FF` technical blue, `#8BE4E8` soft cyan).

---

## 7. Files to Modify / Create

- **Create:**
  - `docs/ui-redesign/audit.md` (this file)
  - `docs/ui-redesign/design-system.md`
  - `docs/ui-redesign/functional-mapping.md`
  - `docs/ui-redesign/test-report.md`
  - `docs/ui-redesign/implementation-report.md`
  - `frontend/src/components/NavigationRail.jsx` (New unified modern workstation dock)
  - `frontend/src/components/screens/ProjectsWorkspace.jsx` (Screen 1)
  - `frontend/src/components/screens/ClipCreationWorkspace.jsx` (Screen 2)
  - `frontend/src/components/screens/GenerationResultsWorkspace.jsx` (Screen 3)
  - `frontend/src/components/screens/CaptionStudioWorkspace.jsx` (Screen 5)
  - `frontend/src/components/screens/ExportSettingsWorkspace.jsx` (Screen 6)
- **Refactor / Polish:**
  - `frontend/src/index.css` (Update design tokens to Kinetic Dark Pro)
  - `frontend/src/App.jsx` (Orchestrate the 6 screens, integrate new navigation rail, retain all state & modals)
  - `frontend/src/components/editor/ModernVideoEditor.jsx` (Polish Screen 4 layout, styling, and 1366x768 responsiveness)
  - `frontend/src/components/editor/editor.css` (Apply Kinetic Dark Pro surfaces, hairline borders, and track styling)
