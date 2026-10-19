# Ezy-Clipper (v0.2.0-rc1) — Pilot Tester Verification Checklist

Use this step-by-step checklist to evaluate Ezy-Clipper on your Windows computer.

---

## Pre-Test Setup
- [ ] **Step 1: Check Environment**
  - Run `verify-ezy-clipper-environment.cmd`.
  - Confirm Python 3.10+ and FFmpeg pass with green `[PASS]` marks.
- [ ] **Step 2: Run Setup**
  - Run `setup-ezy-clipper.cmd`.
  - Wait for virtual environment creation and package installation to finish.

---

## Core Application Testing
- [ ] **Step 3: Launch Ezy-Clipper**
  - Run `run-ezy-clipper.cmd`.
  - Verify your default browser opens automatically to `http://127.0.0.1:8000`.
  - Confirm the page title reads: `Ezy-Clipper — Studio v2.4`.
  - Confirm the header displays `Ezy-Clipper`.

- [ ] **Step 4: Import a Test Video**
  - Click **New Project** or drag-and-drop a video file (MP4 or MOV, 1–5 minutes recommended).
  - Verify the upload completes and the video title appears in your project list.

- [ ] **Step 5: AI Transcription & Highlights**
  - Allow speech recognition to run.
  - Verify speech segments and detected highlight clips appear with timestamp ranges.

- [ ] **Step 6: Open the Video Editor**
  - Click **Open in Editor** on any project.
  - Verify the multitrack timeline loads with the video track and audio waveform.

- [ ] **Step 7: Timeline Playback & Audio Control**
  - Press **Spacebar** to start playback.
  - Verify the video plays smoothly and the timecode timer advances.
  - Click the **Audio Toggle** button (or press **M** on your keyboard) to test mute/unmute.

- [ ] **Step 8: Add Text Overlay**
  - Select the **Text Overlay** tool and add a caption (e.g. `"PILOT TEST CLIP"`).
  - Adjust the text color and font size.
  - Verify the text overlay is visible directly on top of the preview video.

- [ ] **Step 9: Save & Reopen**
  - Click the **Exit** button (or navigation back) to return to the Dashboard.
  - Re-open the project; confirm your timeline and text overlays are preserved.

- [ ] **Step 10: Export Video**
  - Click **Export Video** (choose standard 9:16 vertical 720x1280 or 1080x1920).
  - Click **Start Export** and observe the progress bar.
  - When finished, open the exported MP4 in Windows Media Player, Movies & TV, or VLC.
  - Confirm both video and audio play properly and the text overlay appears at the right timestamp.

- [ ] **Step 11: Safe Shutdown**
  - Close your browser tab.
  - Run `stop-ezy-clipper.cmd`.
  - Confirm the terminal window closes cleanly and no background `uvicorn.exe` processes remain.

---

## Post-Test Feedback
- [ ] Fill out the form in **[`PILOT_FEEDBACK_TEMPLATE.md`](./PILOT_FEEDBACK_TEMPLATE.md)** and send your feedback to the development team.
