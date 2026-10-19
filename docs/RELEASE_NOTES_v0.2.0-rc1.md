# Ezy-Clipper v0.2.0-rc1 — Release Notes (Controlled Pilot)

**Release Date:** October 19, 2026
**Artifact:** `dist\ezy-clipper-v0.2.0-rc1.zip`
**Distribution Channel:** Controlled Pilot Testers
**Prerelease Status:** Release Candidate 1 (Not a general stable release)

---

## 1. Overview

**Ezy-Clipper v0.2.0-rc1** is the first official release candidate of the rebranded and modernized Ezy-Clipper engine. It consolidates all features developed under the MVP roadmap into a single-process, local-first Windows application capable of ingesting long-form media, detecting viral highlights via Faster-Whisper AI, providing multitrack timeline editing with text overlays, and rendering high-definition MP4 videos with hardware acceleration.

---

## 2. Implemented & Tested Functionality

### 2.1 Rebranding & System Architecture
- Full transition to **Ezy-Clipper** across the frontend, backend, configuration, and launch scripts.
- Single-process web delivery: production frontend static bundle served directly by FastAPI without needing a local Node.js or Vite process for end users.
- Automatic SQLite migration from legacy `clipper.db` to `ezy_clipper.db` with zero data loss.
- Dual storage root discovery with backward-compatible fallbacks for `CLIPPER_*` environment variables.
- Legacy launch script forwarders (`run-clipper.cmd`, `setup-clipper.cmd`, `stop-clipper.cmd`).

### 2.2 Video Editor & Timeline Controls
- Modern multitrack video timeline with synchronous playhead seeking.
- Real-time text overlays with custom fonts, colors, positions, and live preview rendering.
- Audio toggle control (shortcut **M**) enabling instant mute/unmute during playback.
- Synchronous playback timing preventing video freezing during timeline playhead movement.
- Visual timeline waveforms and trim handles.

### 2.3 Media Ingestion & Export Engine
- Robust multipart form video upload supporting MP4, MOV, MKV, and WEBM formats.
- Offline Faster-Whisper transcription using quantized 8-bit inference.
- Face detection and vertical reframing support via YuNet ONNX models.
- Multitrack MP4 rendering engine burning text overlays into final video at exact timeline timestamps.
- Automatic NVIDIA NVENC hardware acceleration with transparent CPU fallback.

---

## 3. Requirements Users Must Install Separately

The following software dependencies must be installed on your computer before running Ezy-Clipper:

1. **Python 3.10 to 3.14 (64-bit)** with `python.exe` added to system `PATH`.
2. **FFmpeg & FFprobe** available in system `PATH` (e.g. via `winget install Gyan.FFmpeg`).
3. **Microsoft Visual C++ 2015–2022 Redistributable (x64)**.
4. **Internet Connection (First Run Only):** Required to download Python dependencies and the initial speech AI model (~480 MB).

---

## 4. Known Limitations

- **Bundled FFmpeg:** FFmpeg is not bundled inside the ZIP; users must install FFmpeg separately or already have it on their system.
- **Single-User Local Architecture:** Designed for local single-user desktop operation; multi-tenant user accounts and cloud syncing are out of scope.
- **Initial Model Download Delay:** The first transcription job requires downloading the Whisper model weights from Hugging Face (~480 MB), which takes 30–90 seconds depending on bandwidth.
- **Output Framing:** Optimized for 9:16 vertical short-form exports (720x1280 or 1080x1920).

---

## 5. Unverified / Unsupported Environments

- **Windows ARM64 / 32-bit Windows:** Not tested or supported.
- **macOS / Linux:** Not validated in this pilot package (Windows-specific launchers provided).
- **Non-Standard Video Codecs:** Uncompressed RAW or exotic professional codecs (Apple ProRes 4444 XQ, Avid DNxHR 12-bit) should be transcoded to standard H.264/H.265 MP4 prior to import.
- **Clean-Machine Status:** RC1 has been validated in isolated directories on development PCs; it has **not** yet been tested on a fresh, clean-slate Windows installation without developer tools.

---

## 6. Feedback & Issue Reporting

Please submit your feedback using [`PILOT_FEEDBACK_TEMPLATE.md`](./PILOT_FEEDBACK_TEMPLATE.md). Do not include private videos, credentials, or sensitive personal data.
