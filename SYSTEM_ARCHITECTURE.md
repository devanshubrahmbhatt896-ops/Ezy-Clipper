# System Architecture — Ezy-Clipper

## 1. Decision

Use a **local-first web app** for the MVP:
- React + Vite frontend.
- FastAPI backend on localhost.
- FFmpeg/FFprobe for media processing.
- faster-whisper for local transcription.
- Local disk for source files, outputs, and job metadata.

This is preferable to a hosted web service at ₹0 because video transcoding and speech recognition are compute-heavy. A cloud-hosted product can be evaluated after product validation.

## 2. High-level data flow

```text
Browser UI (React/Vite)
   |
   | HTTP localhost API
   v
FastAPI
   |
   +--> Input validator / FFprobe
   |
   +--> Local job manager
   |       |
   |       +--> Transcription adapter (faster-whisper)
   |       +--> Candidate selector (heuristics)
   |       +--> Caption builder (SRT/ASS)
   |       +--> Renderer (FFmpeg)
   |
   +--> Local job workspace
           +--> source media
           +--> transcript.json
           +--> candidates.json
           +--> captions/
           +--> clips/*.mp4
```

## 3. Suggested modules

### Frontend
- `src/pages/HomePage`
- `src/pages/ConfigurePage`
- `src/pages/JobPage`
- `src/components/UploadDropzone`
- `src/components/DurationSelector`
- `src/components/InstructionInput`
- `src/components/ClipResultCard`
- `src/lib/api.ts`
- `src/types.ts`

### Backend
- `app/main.py`: API and app setup.
- `app/config.py`: limits and paths.
- `app/schemas.py`: Pydantic request/response models.
- `app/jobs.py`: job state and background execution.
- `app/media.py`: file validation and FFprobe.
- `app/transcription.py`: faster-whisper wrapper.
- `app/candidate_selection.py`: candidate windows and scoring.
- `app/instructions.py`: safe intent parser.
- `app/captions.py`: SRT/ASS creation.
- `app/render.py`: FFmpeg commands.
- `app/storage.py`: local job metadata.
- `app/url_import.py`: optional, policy-compliant source adapter.

## 4. Processing sequence

1. Receive upload and stream it to a per-job workspace.
2. Validate file size, media type, streams, and duration with FFprobe.
3. Create a job record and return `job_id`.
4. Run transcription in a background worker/thread/process.
5. Store transcript segments with start/end timestamps.
6. Parse supported instruction intents.
7. Generate candidate windows near sentence boundaries.
8. Score and deduplicate candidate windows.
9. Select a manageable number of candidates.
10. Render clips with FFmpeg and subtitle files.
11. Mark job complete and expose clip metadata and download URLs.
12. Clean temporary files only after the user no longer needs them or after an explicit retention period.

## 5. Candidate scoring — MVP heuristic

A transparent starting score can combine:
- topic keyword match,
- phrase/sentence completeness,
- hook phrases or question openings,
- speech density,
- duration fit,
- penalty for long silence,
- penalty for near-duplicate overlapping windows.

Normalize each feature before combining. Keep weights configurable. Scores are ranking aids, not calibrated probabilities or virality predictions. Provide a short reason for each candidate.

## 6. Duration strategy

Support 10, 20, 30, 45, and 60 seconds. Candidate selection should use transcript boundaries and try to fit the chosen target duration. If the source is shorter than the selected duration, return a clear validation message or offer a shorter supported duration; do not pad the video silently.

If multiple durations are selected, produce a bounded number of candidates per duration to prevent accidental disk/CPU exhaustion.

## 7. Video framing

MVP:
- Vertical: scale-to-fill 9:16 and center crop.
- Square: scale-to-fill 1:1 and center crop.
- Landscape: fit 16:9.
- Keep audio synchronized.
- Face tracking is not a release blocker; add it later as an optional local vision module.

## 8. Background work

Do not perform transcription/rendering directly inside a synchronous HTTP request. Create a job and process it in a background worker. For the single-user local MVP, a simple process/thread worker and local SQLite metadata are sufficient. Keep the interface polling `GET /api/jobs/{job_id}`. If reliability becomes a problem, move to a dedicated worker process later.

## 9. Local storage

Example:
```text
data/
  jobs.sqlite
  jobs/
    <job_id>/
      source/
      transcript.json
      candidates.json
      captions/
      clips/
      logs/
```

Use generated IDs for directory names. Never use user filenames as paths. Configure retention and cleanup. Do not store media in source control.

## 10. Future evolution (not MVP)
- Desktop shell (Tauri/Electron) if users need one-click installation.
- Optional local LLM via Ollama for richer prompt interpretation.
- Optional face-aware reframing.
- Cloud processing only with a clear budget and privacy model.
- Multi-user accounts and job queue only after demand is validated.
