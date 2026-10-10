# Agent Instructions — Clipper AI

## Mission
Build a dependable, local-first MVP for turning long-form videos into short clips. Follow `PRD.md`, `DESIGN.md`, `SYSTEM_ARCHITECTURE.md`, `API_CONTRACT.md`, `SECURITY.md`, and `MVP_PLAN.md` as the source of truth.

## Working rules
1. **Plan before coding.** Inspect the current repo, identify what exists, and propose a small implementation plan. Do not rewrite the whole project unnecessarily.
2. Implement one milestone at a time. Run tests/build checks and report actual results.
3. Do not invent successful tests, APIs, model behavior, metrics, or download support.
4. Prefer simple, maintainable code over abstractions for hypothetical future features.
5. Do not add paid APIs, cloud GPU dependencies, billing, login, or analytics to the MVP.
6. Keep the main workflow usable offline after dependencies and model weights have been installed.
7. Treat all uploaded media, transcripts, filenames, URL metadata, and user instructions as untrusted input.
8. Never execute user instructions as code or shell commands.
9. Do not bypass DRM, access controls, sign-in restrictions, or platform technical protections.
10. Do not make arbitrary YouTube downloading the only ingestion route. Upload must always work.
11. Do not add an LLM API dependency to the critical path. Use transparent rules and optional local models.
12. Keep UI responsive while processing; use background jobs and progress polling.
13. Use typed schemas and validate every API input.
14. Never commit secrets, private media, generated videos, model weights, or local database files.
15. Keep temporary files in a per-job workspace and clean them up safely.

## Required implementation sequence
- Phase 0: repository inspection, environment check, architecture plan.
- Phase 1: upload, media validation, job status, FFprobe metadata.
- Phase 2: transcription using faster-whisper; persist timestamped segments.
- Phase 3: deterministic clip candidate selection and duration controls.
- Phase 4: FFmpeg crop/scale, subtitles, MP4 export.
- Phase 5: natural-language instruction parser for a defined set of intents.
- Phase 6: polish, error handling, test coverage, documentation.

## Code quality requirements
- Keep media, transcription, candidate selection, caption rendering, and API routing in separate modules.
- Avoid blocking FastAPI's event loop with long-running work. Use a worker thread/process or a simple background-job mechanism appropriate to the local MVP.
- Use argument arrays with subprocess; never build shell commands by concatenating user-controlled strings.
- Set upload size, duration, and output limits in configuration.
- Validate file type using actual media probing, not filename extension alone.
- Return stable error codes and useful messages.
- Include tests for duration selection, timestamp boundaries, prompt parsing, and API validation.

## UX requirements
- Clear stages: Upload → Configure → Analyze → Review → Export.
- Show processing state and progress where measurable.
- Show estimated or indeterminate progress honestly; do not fake precision.
- Preserve user-selected duration and instructions after errors.
- Explain why a URL is unsupported and offer authorized upload as a fallback.
- Make keyboard focus, contrast, loading, empty, and error states deliberate.

## Before finishing any task, report
- Files changed.
- Commands run.
- Tests/builds that actually passed or failed.
- Known limitations.
- Next smallest task.

## Do not do
- Do not build a Windows installer before the web MVP works.
- Do not build a multi-user cloud service in the zero-budget MVP.
- Do not claim "viral prediction" or guaranteed engagement.
- Do not auto-publish to social platforms.
- Do not add unnecessary dependencies or duplicate functionality.
