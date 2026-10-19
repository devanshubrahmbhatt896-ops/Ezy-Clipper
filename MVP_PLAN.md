# Step-by-Step MVP Plan — Ezy-Clipper

Target: one-person build in Antigravity, on Windows, with no required paid APIs. Estimate is a planning aid, not a guarantee; speed depends on setup and hardware.

## Phase 0 — Define and prepare
**Goal:** avoid a huge, unclear code-generation task.

1. Create an empty folder `clipper-ai`.
2. Open that folder in Antigravity.
3. Add all blueprint Markdown files.
4. Ask the agent to inspect `AGENTS.md`, `PRD.md`, `DESIGN.md`, and `SYSTEM_ARCHITECTURE.md`.
5. Ask it to list prerequisites and propose a Phase 1 plan only.
6. Confirm Python, Node.js, and FFmpeg are installed. Do not edit the Antigravity installation itself.

**Exit check:** architecture plan accepted; tool versions recorded.

## Phase 1 — Skeleton and health check
**Goal:** frontend talks to a local backend.

1. Create `frontend/` with Vite + React.
2. Create `backend/` with FastAPI.
3. Add `GET /api/health`.
4. Build a minimal dark UI with app shell and upload drop zone.
5. Add README setup commands and `.env.example`.
6. Run frontend build and backend health test.

**Exit check:** frontend opens and shows backend health.

## Phase 2 — Upload and inspect video
**Goal:** reliable ingestion before AI.

1. Implement `POST /api/jobs` for uploaded files.
2. Save uploads into generated per-job folders.
3. Run FFprobe and validate duration, streams, file size, and supported media.
4. Return media metadata and clear errors.
5. Add job-status polling and processing states.
6. Test a short MP4, unsupported file, oversized file, and file with no video stream.

**Exit check:** video upload and validation work end-to-end.

## Phase 3 — Local transcription
**Goal:** timestamped transcript.

1. Add faster-whisper as an optional/local dependency.
2. Start with a small model; CPU mode is the safe default.
3. Run transcription in a background worker.
4. Store segment start/end/text in `transcript.json`.
5. Display transcript segments in the UI.
6. Handle missing audio, model download failure, and low-memory errors.

**Exit check:** transcript timestamps appear for a known test video without an API key.

## Phase 4 — Candidate clip selection
**Goal:** propose useful moments.

1. Add duration chips: 10, 20, 30, 45, 60 seconds.
2. Split transcript into sentence/phrase boundaries.
3. Generate candidate windows close to selected duration.
4. Rank by completeness, keyword relevance, speech density, hook patterns, and silence penalty.
5. Deduplicate overlapping candidates.
6. Show transcript excerpt and reasons in result cards.

**Exit check:** multiple candidates are produced and durations stay within source boundaries.

## Phase 5 — Render clips and captions
**Goal:** playable outputs.

1. Create SRT/ASS subtitles from transcript timestamps.
2. Render a first MP4 clip with FFmpeg.
3. Add vertical 9:16 center crop, square, and landscape presets.
4. Add caption presets: Clean, Bold, Minimal, None.
5. Add browser preview and download endpoint.
6. Verify audio sync, subtitle timing, dimensions, and file playback.

**Exit check:** upload → transcript → candidates → captioned MP4 download works end-to-end.

## Phase 6 — Instruction input
**Goal:** make results user-directed.

1. Add a textarea for natural-language instructions.
2. Build a safe rule-based parser for known intents: include topic, exclude terms, tone, remove silence, caption style, ratio.
3. Display the interpreted settings before generation or show a concise summary.
4. Tell users when an instruction is unsupported.
5. Add tests for empty, long, ambiguous, and malicious-looking input.
6. Consider optional local LLM integration only after the deterministic path is stable.

**Exit check:** supported instructions change candidate ranking or rendering settings predictably.

## Phase 7 — Optional URL import
**Goal:** reduce friction without making the product fragile.

1. Keep direct upload as the always-available path.
2. Add source adapters only for permitted sources and content the user is authorized to process.
3. Validate scheme, host, redirects, file size, duration, and content type.
4. Do not bypass DRM, authentication, or technical restrictions.
5. If YouTube import cannot be supported for a particular URL, show a clear error and request an authorized local file.
6. Test redirects, malformed URLs, timeouts, and unsupported sources.

**Exit check:** supported sources work safely; unsupported URLs fail gracefully.

## Phase 8 — QA and polish
1. Test short, long, silent, noisy, and multi-speaker videos.
2. Test all durations and ratios.
3. Test disk-full and process-failure paths.
4. Check keyboard navigation, contrast, and mobile layout.
5. Add cleanup controls and clear local privacy messaging.
6. Run a clean setup from the README on the target Windows machine.
7. Keep a known-limitations list.

**Exit check:** another person can install dependencies, run the app, and export a clip by following the README.

## Do not build yet
- Accounts, payments, cloud GPU, subscriptions.
- A Windows installer.
- Multi-user cloud queues.
- Social publishing integrations.
- Custom model training.
- Full timeline editor.
- Claims of guaranteed virality.

## Suggested Antigravity prompts

### Prompt A — Plan only
"Read AGENTS.md, PRD.md, DESIGN.md, SYSTEM_ARCHITECTURE.md, API_CONTRACT.md, SECURITY.md, and MVP_PLAN.md. Inspect the repository and installed tools. Do not write code yet. Return a concise Phase 1 plan, file tree, commands needed, risks, and acceptance checks. Follow AGENTS.md."

### Prompt B — Phase 1
"Implement Phase 1 only from MVP_PLAN.md. Build a minimal React/Vite frontend and FastAPI backend with GET /api/health. Follow the design tokens in DESIGN.md and contract in API_CONTRACT.md. Do not implement transcription, rendering, URL downloading, accounts, or paid services yet. Run available checks and report exact results."

### Prompt C — One milestone at a time
"Implement Phase [N] only from MVP_PLAN.md. Read the relevant docs first. Avoid unrelated refactors. Add tests for the milestone, run them, and report files changed, commands run, actual results, and remaining limitations. Do not claim anything passed unless it was run."

### Prompt D — Review
"Audit the current implementation against PRD.md, API_CONTRACT.md, SECURITY.md, and the current phase's exit check. Do not add features. Identify reproducible bugs, missing validation, unsafe subprocess/path handling, and incorrect claims. Fix only high-priority issues and run relevant tests."
