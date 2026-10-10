# MVP Task Board

Use this file as the single small task list. Do not start later phases until the current phase's exit check passes.

## Phase 0 — Setup
- [x] Create `clipper-ai` folder and open in Antigravity.
- [x] Add blueprint docs.
- [x] Record Node, Python, and FFmpeg versions.
- [ ] Ask agent for a plan only.

## Phase 1 — Skeleton
- [x] Initialize React/Vite frontend.
- [x] Initialize FastAPI backend.
- [x] Add health endpoint.
- [x] Add dark app shell and upload placeholder.
- [x] Add CORS restricted to local frontend origin.
- [x] Verify frontend build and backend health.

## Phase 2 — Upload
- [x] Add per-job workspace.
- [x] Add upload endpoint and file size limits.
- [x] Add FFprobe metadata inspection.
- [x] Add job status polling.
- [x] Add unsupported-file and too-short errors.
- [x] Test valid and invalid media.

## Phase 3 — Transcript
- [x] Add faster-whisper adapter.
- [x] Run transcription outside request handler.
- [x] Save timestamped segments.
- [x] Display transcript in UI.
- [x] Test no-audio and model-error cases.

## Phase 4 — Candidate selection
- [x] Implement duration validation.
- [x] Generate transcript-aligned windows.
- [x] Score and deduplicate candidates.
- [x] Apply supported topic include/exclude filters.
- [x] Display excerpt and score reasons.

## Phase 5 — Export
- [x] Generate SRT/ASS captions.
- [x] Render MP4 with FFmpeg.
- [x] Add 9:16, 1:1, and 16:9 outputs.
- [x] Add caption style selector.
- [x] Add preview and download endpoints.
- [x] Verify output audio/video sync.

## Phase 6 — Instructions & Reliability
- [x] Add instruction parser.
- [x] Summarize interpreted preferences in UI.
- [x] Handle unsupported instructions honestly.
- [x] Add prompt safety tests.

## Phase 7 — Optional URL adapter
- [x] Keep upload fallback visible.
- [x] Define permitted source list and rights confirmation.
- [x] Add strict URL validation and timeouts.
- [x] Test unsupported URL path.
- [x] Do not bypass access controls or DRM.

## Phase 8 — Release checks
- [x] Test end-to-end on a clean Windows setup.
- [x] Check errors, disk cleanup, and cancellation behavior.
- [x] Check accessibility and responsive layout.
- [x] Update README and known limitations.
- [x] Confirm core path requires no paid API.

## Phase 9 — YouTube Integration Feasibility & Supported Source Path
- [x] Consult official YouTube documentation, Terms of Service, and Developer Policies.
- [x] Verify official API capabilities and restrictions (Data API v3 vs raw media downloads).
- [x] Implement YouTube URL recognition across standard, shortened, shorts, and embed formats.
- [x] Implement official metadata inspection via oEmbed (zero API key) and optional Data API v3.
- [x] Provide transparent capability messages delineating metadata access from raw video downloads.
- [x] Preserve direct video URL import and local file upload paths.
- [x] Add comprehensive Phase 9 unit & integration tests (`test_phase9.py`).
- [x] Update documentation (README, API_CONTRACT, SECURITY, .env.example).

