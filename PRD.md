# Product Requirements Document — Clipper AI

- Status: MVP specification
- Product: Clipper AI
- Platform: Local-first web application
- Primary users: solo creators, podcast editors, students, streamers, and social media managers
- Budget constraint: ₹0 required service/API spend for the core MVP

## 1. Problem

Turning a long video into several polished short-form clips is repetitive. Users must find interesting moments, trim them, crop the frame, transcribe speech, synchronize captions, and export in the correct format.

## 2. Product vision

A user provides an authorized video, chooses a duration, optionally describes the desired result, and receives editable short clips with captions.

## 3. Goals

- Create usable short clips from an uploaded long video.
- Offer fixed durations: 10, 20, 30, 45, and 60 seconds.
- Generate timestamped speech transcription and readable captions.
- Use user instructions to influence which moments are selected and how clips are formatted.
- Export standard MP4 files suitable for vertical social platforms.
- Run the core pipeline locally without paid API calls.

## 4. Non-goals for MVP

- Guaranteed virality or engagement predictions.
- One-click publishing to social media.
- Collaborative editing or team workspaces.
- Cloud rendering, user accounts, subscriptions, payments.
- Full nonlinear editor with multi-track timeline.
- Perfect automatic face tracking for every scene.
- Guaranteed ingestion of every YouTube or third-party URL.
- Training a custom foundation model.

## 5. User stories

1. As a creator, I can upload a video and see its duration, resolution, and audio availability.
2. I can choose one clip duration or request multiple durations.
3. I can request a topic, person, moment, quote, or tone in plain English.
4. I can choose 9:16, 1:1, or 16:9 output.
5. I can generate automatic captions and choose a caption preset.
6. I can preview generated clips and download them.
7. I can see progress and understandable errors.
8. If URL import is unsupported, I can upload a file I have the right to use instead.

## 6. MVP functional requirements

### FR-1: Ingestion
- Accept MP4, MOV, and WebM where supported by the installed FFmpeg build.
- Enforce configurable file-size and duration limits.
- Probe the actual media streams before processing.
- Provide direct upload as the guaranteed primary path.
- URL import is optional, restricted to permitted sources and authorized content; no DRM/access-control circumvention.

### FR-2: Job management
- Create a job ID for each generation request.
- Expose queued, validating, transcribing, selecting, rendering, completed, and failed states.
- Expose progress only when measured; use stage-based/indeterminate progress otherwise.
- Allow cancellation where practical.

### FR-3: Transcription
- Use faster-whisper locally.
- Save timestamped segments and language metadata.
- Support a configurable model size; start with a small model for CPU compatibility.
- Clearly report missing audio or transcription failures.

### FR-4: Candidate generation
- Generate candidates from transcript windows and sentence boundaries.
- Score candidates using configurable heuristics: instruction keyword relevance, complete thought, strong opening, speech density, low silence, and duration fit.
- Avoid cutting in the middle of words where timestamps permit.
- Deduplicate highly overlapping candidates.
- Explain that ranking is heuristic in MVP, not a promise of virality.

### FR-5: Instruction input
- Optional free-text instruction field.
- Parse a defined set of intents: topic/keywords, include/exclude terms, desired tone, silence removal, caption preset, output ratio, and speaker/framing preference.
- Unknown or unsupported instructions must be acknowledged and ignored safely, not silently misrepresented.
- Local LLM support can be added later behind an optional adapter.

### FR-6: Rendering
- Cut the selected time range using FFmpeg.
- Generate SRT/ASS subtitles from transcript timestamps.
- Export MP4 with H.264 video and AAC audio where available.
- Provide 9:16 vertical crop/scale, square, and landscape presets.
- If face-aware reframing is not implemented, use a center crop and label it as such.
- Include a no-captions option.

### FR-7: Review and export
- List candidate clips with duration, transcript excerpt, and score rationale.
- Preview clips in browser.
- Download individual MP4 files.
- Show generated file size and processing error details where available.

## 7. UX flow

1. **Create:** upload file or enter a supported URL.
2. **Configure:** choose duration(s), ratio, caption preset, and optional instruction.
3. **Analyze:** show job stage and progress.
4. **Review:** show candidate cards, transcript excerpt, preview, and export.
5. **Download:** save selected clips locally.

## 8. Success criteria for a local MVP

- A test video can be uploaded and validated.
- Transcription produces timestamped segments for clear speech.
- At least one candidate is generated for a sufficiently long test video.
- An MP4 clip is rendered at the requested duration within the source's available range.
- Captions are synchronized closely enough for manual review and correction.
- No paid API key is required.
- Unsupported input produces a useful message rather than a crash.

## 9. Risks and mitigations

- CPU processing is slow → start with a small Whisper model and display stage progress.
- Speech recognition errors → allow caption review/editing later; state that accuracy varies.
- Bad clip selection → expose multiple candidates and transcript excerpts; don't claim perfect selection.
- URL import failure → make upload first-class and offer clear fallback.
- Copyright/platform terms → process only content the user is authorized to use; do not circumvent restrictions.
- Large files fill disk → limits, per-job directories, cleanup, and visible storage errors.
- Arbitrary instructions are ambiguous → use a transparent supported-intents parser first.

## 10. Release gates

Do not call the MVP complete until the upload-to-export flow works end-to-end on a local Windows machine, error states are handled, the README setup steps are tested, and no paid service is required for the core path.
