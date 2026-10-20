# Ezy-Clipper — Aurora Glass Feature-to-API Mapping

**Specification Version:** 1.0.0
**Status Key:**
- `Implemented (Verified)`: Backed by real operational API endpoints and UI logic.
- `Available in Backend`: Endpoint exists and is bound to UI controls.
- `Planned/Upcoming`: UI element is honestly rendered with descriptive badge (no fake backend calls).

---

## 1. Global Shell & Navigation

| UI Element | Trigger / Event | Backend API / Handler | Status | Notes |
|---|---|---|---|---|
| Floating Dock | Click nav items (`projects`, `create`, `processing`, `results`, `editor`, `captions`, `export`, `settings`) | `setActiveTab(tab)` | Implemented (Verified) | Animated spring pill indicator, hover expansion |
| Breadcrumbs | Project name click | `selectProject(activeProject)` | Implemented (Verified) | Direct navigation to active project |
| Command Palette | `Ctrl+K` / click top pill | Local search index + navigation router | Implemented (Verified) | Real fuzzy search across screens, actions, and projects |
| Hardware Status Capsule | Header chip click | `GET /api/hardware`, `GET /api/system/capabilities` | Implemented (Verified) | Shows actual detected GPU (CUDA) vs. CPU fallback, encoder in use |
| Disk Cache Meter | Header storage capsule | `GET /api/storage/stats` | Implemented (Verified) | Shows real cache usage and opens safe cleanup modal |
| Ambient Aurora | Drifting background blobs | CSS keyframes + reactive state (Cyan on processing, Mint on completed) | Implemented (Verified) | Lightweight blurred radial gradients |

---

## 2. Screen 1: Splash & First-Launch Onboarding

| UI Element | Trigger / Event | Backend API / Handler | Status | Notes |
|---|---|---|---|---|
| Logo Stroke Reveal | Modal mount | CSS SVG stroke animation | Implemented (Verified) | First-launch or reopened from Settings |
| Feature Cards | Next / Previous / Keyboard | Local onboarding state | Implemented (Verified) | 3 concise feature steps |
| Hardware Compatibility Check | Step 4 mount | `fetchHardwareInfo()`, `fetchSystemCapabilities()` | Implemented (Verified) | Live probe showing real CUDA / CPU state |
| Whisper Model Download | One-click download | `GET /api/health` + model cached check | Implemented (Verified) | Explains offline status and cached weights in `data/models/` |

---

## 3. Screen 2: Projects Hub (Home)

| UI Element | Trigger / Event | Backend API / Handler | Status | Notes |
|---|---|---|---|---|
| Hero Greeting & Stats | Page load | Real projects length & completed job count | Implemented (Verified) | Real project stats; no fabricated metrics |
| Quick Drop Bar | Drag video over bar | `uploadVideoJob()` | Implemented (Verified) | Direct drop-to-import with file validation |
| Continue Where You Left Off | "Resume" button | `setActiveProject()`, switch to last view | Implemented (Verified) | Displays most recent active/completed project |
| All Projects Grid | Tab filter / Search | Filters `projects` state | Implemented (Verified) | Filters: All, Processing, Completed, Drafts |
| Project Card Hover | 3D cursor tilt | CSS 3D perspective transform | Implemented (Verified) | High / Balanced / Off tiers |
| Project Actions | Open / Rename / Duplicate / Delete | `openInEditor()`, `updateProject()`, `createProject()`, `deleteProject()` | Implemented (Verified) | Connects to real SQLite database APIs |

---

## 4. Screen 3: Create Clips

| UI Element | Trigger / Event | Backend API / Handler | Status | Notes |
|---|---|---|---|---|
| 3D Drop-Zone Portal | Drag-over / Drop | `validateAndSetFile()` | Implemented (Verified) | Glowing perspective ring portal |
| File Browser Picker | Click portal / Browse button | `fileInputRef.current.click()` | Implemented (Verified) | Checks extensions (.mp4, .mov, .mkv, .webm) and size <= 1000MB |
| Paste Link Tab | Tab switch to URL | Sets `sourceType = 'url'` | Implemented (Verified) | YouTube & supported platform validation |
| Inline Fetch YouTube | "Fetch" button click | `inspectYouTubeUrl(url)` -> `POST /api/jobs/inspect-url` | Implemented (Verified) | Probes title, duration, author, thumbnail |
| Source Filmstrip Card | File/URL validated | Scans duration, resolution, size | Implemented (Verified) | Collapses portal into scrubbable metadata card |
| Objective Preset Tiles | Click tile (Hooks, Funny, Insights, Q&A, Custom) | Updates `instructions` and heuristic scoring parameters | Implemented (Verified) | Passes into candidate selection engine |
| Aspect Ratio Switcher | Click 9:16 / 1:1 / 16:9 | Sets `selectedRatio` | Implemented (Verified) | Bound to FFmpeg crop pipeline |
| Duration Slider & Stepper | Adjust length (15s–60s) & count (1–20) | `setSelectedDuration()`, `setTargetClipCount()` | Implemented (Verified) | Bound to candidate selection envelope |
| Caption Style Chips | Clean / Word-by-word / None | `setSelectedCaptionStyle()` | Implemented (Verified) | Real ASS caption generator styles |
| Smart Framing Toggle | Enable face centering | `setSmartFraming(bool)` | Implemented (Verified) | OpenCV YuNet portrait tracking |
| Engine Selector | CPU / GPU / Auto | `setHardwarePreference(mode)` | Implemented (Verified) | Auto probes NVENC and falls back to CPU |
| Floating Generate Button | Click "Generate" | `uploadVideoJob()` / `importVideoFromUrl()` | Implemented (Verified) | Transitions immediately to Dedicated Processing Screen |

---

## 5. Screen 4: Dedicated Processing Screen

| UI Element | Trigger / Event | Backend API / Handler | Status | Notes |
|---|---|---|---|---|
| Neural Footage Tunnel | Active processing | Canvas / CSS 3D perspective tunnel | Implemented (Verified) | Speed reacts to active stage; zero WebGL bloat |
| 7-Stage Pipeline Tracker | Job status polling | `fetchJobStatus(jobId)` -> `jobStatus.status` | Implemented (Verified) | Ingestion → Probing → Whisper → Highlights → Rendering → Thumbnails → Finalizing |
| Live Detail Card | Active stage | Shows real stage detail and elapsed time | Implemented (Verified) | Uses live timer; honest progress display |
| Live Transcript Ticker | Whisper stage | `fetchTranscript(jobId)` | Implemented (Verified) | Displays real transcribed segments when available |
| Found Clips Tray | Highlights stage | `fetchCandidates(jobId)` | Implemented (Verified) | Real candidate clips appear as they are discovered |
| Run in Background | Button click | Navigates to Projects / Editor while job runs | Implemented (Verified) | Mini indicator in top bar continues polling |
| Cancel Job | "Cancel" button | `cancelJob(jobId)` -> `POST /api/jobs/{id}/cancel` | Implemented (Verified) | Blurred confirmation dialog before executing |

---

## 6. Screen 5: AI Results

| UI Element | Trigger / Event | Backend API / Handler | Status | Notes |
|---|---|---|---|---|
| Cover-flow Carousel | Horizontal drag / scroll / arrow keys | Updates `selectedCandidateIndex` | Implemented (Verified) | 3D vertical glass slabs on curved arc |
| Hook-Score Orb | Clip selection | `cand.score` / `cand.hook_score` | Implemented (Verified) | Dynamic color; Solar Amber crown on #1 clip |
| Vertical Review Player | Video playback | `getClipStreamUrl(jobId, candId)` | Implemented (Verified) | Real MP4 playback with subtitles |
| Source Position Timeline | Playhead scrub | `cand.start_seconds` / `cand.end_seconds` | Implemented (Verified) | Visualizes position inside source video |
| Action: Open in Editor | Button click | `importAIClipToEditor(projectId, cand)` | Implemented (Verified) | Imports clip & timeline tracks into Editor |
| Action: Captions | Button click | Navigates to Caption Studio with candidate | Implemented (Verified) | Preloads transcript for fine-tuning |
| Action: Export | Button click | Navigates to Export Center | Implemented (Verified) | Pre-fills export options |
| Score Breakdown | Expand row | Heuristic metrics: speech density, pause penalty, hook score | Implemented (Verified) | Transparent algorithmic explanation |

---

## 7. Screen 6: Professional Video Editor

| UI Element | Trigger / Event | Backend API / Handler | Status | Notes |
|---|---|---|---|---|
| Collapsible Media Bin | Tab switch (Project, Captions, Audio) | `editorProject.media_pool` | Implemented (Verified) | Collapses into drawer on <=1440px |
| Center Preview Stage | Video playback & timecode scrub | `ModernVideoPlayer` | Implemented (Verified) | 3D phone frame tilt with safe-zone guides |
| Inspector Panel | Clip selection | `ModernInspector` | Implemented (Verified) | Transform, scale, rotation, audio volume |
| Multi-Track Timeline | Clip drag, trim, split, zoom | `ModernTimeline` | Implemented (Verified) | Magnetic snapping, bounding checks, undo/redo |
| Floating Toolbar | Split / Duplicate / Delete / Snap | Timeline editing actions | Implemented (Verified) | Animated feedback; preserves source timing |

---

## 8. Screen 7: Caption Studio

| UI Element | Trigger / Event | Backend API / Handler | Status | Notes |
|---|---|---|---|---|
| Transcript Search & Edit | Input search / Edit text | `updateTranscript()` -> `PATCH /api/jobs/{id}/transcript` | Implemented (Verified) | Auto-scrolls with playhead; saves segment text |
| Live Animated Preview | Video playback | Canvas / CSS caption animator | Implemented (Verified) | Word pop, highlight sweep, bounce, typewriter |
| Style Preset Cards | Click preset (Social Bold, Kinetic, Minimal, Karaoke, Boxed, Neon) | Updates caption style state | Implemented (Verified) | Live phone preview reflects selected preset |
| Word-Level Timeline Strip | Word-level timestamps | `seg.words` | Implemented (Verified) | Draggable pills for word timing adjustment |
| Translation Card | Language selector | Display card: "Offline translation — Coming soon" | Honest UI (Planned) | Clearly labelled preview; no mock API calls |
| Export SRT | Button click | Direct download of generated `.srt` | Implemented (Verified) | Pure client/server file export |
| Burn Captions to MP4 | Button click | `rerenderClip(jobId, candId)` | Implemented (Verified) | Dispatches FFmpeg re-render with new ASS styles |

---

## 9. Screen 8: Export Center

| UI Element | Trigger / Event | Backend API / Handler | Status | Notes |
|---|---|---|---|---|
| Format & Ratio Cards | Select 9:16 / 1:1 / 16:9 | Updates render settings | Implemented (Verified) | Frame rate (24/30/60) & Quality slider |
| Boarding Pass Ticket | Input filename | Updates export manifest | Implemented (Verified) | Live summary of resolution, codec, bitrate |
| Render Engine Core | Start Render | `startEditorRender()` / `rerenderClip()` | Implemented (Verified) | 3D orbiting rings accelerate with render progress |
| Render Completion Burst | Completion event | `GET /api/editor/projects/{id}/renders/{id}` | Implemented (Verified) | Rings resolve into checkmark; Open folder / Play |
| Export History | Page load | `fetchEditorRenders()` | Implemented (Verified) | Real history list with thumbnails, size, dates |

---

## 10. Screen 9: Settings & Storage

| UI Element | Trigger / Event | Backend API / Handler | Status | Notes |
|---|---|---|---|---|
| Performance Sub-nav | CPU/GPU selection | `fetchHardwareInfo()`, `fetchSystemCapabilities()` | Implemented (Verified) | Live NVENC / CUDA verification |
| Models Sub-nav | Whisper model sizes | `fetchHealth()` model cache check | Implemented (Verified) | Honest sizes (Tiny, Base, Small, Medium) |
| Storage Donut Breakdown | Page load | `fetchStorageStats()` -> `GET /api/storage/stats` | Implemented (Verified) | Animated chart of cache, models, exports |
| Clean Safe Cache | Button click | `cleanupStorage()` -> `POST /api/storage/cleanup` | Implemented (Verified) | Real safe temporary file cleanup |
| Appearance Settings | Accent presets, motion, 3D tier | Local storage persistence | Implemented (Verified) | High, Balanced, Off 3D quality tiers |
| Shortcuts Cheatsheet | Filter shortcuts | Keyboard event bindings | Implemented (Verified) | Verified shortcuts list |
