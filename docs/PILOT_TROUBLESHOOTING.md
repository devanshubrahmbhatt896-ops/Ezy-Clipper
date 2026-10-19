# Ezy-Clipper (v0.2.0-rc1) — Pilot Troubleshooting & Recovery Guide

This document lists actionable solutions for common issues that pilot testers may encounter.

---

## 1. Setup & Python Environment Issues

### Symptom: `python was not found in system PATH`
- **Cause:** Python is not installed, or was installed without checking "Add python.exe to PATH".
- **Recovery:**
  1. Open PowerShell and run: `winget install Python.Python.3.14`
  2. Restart your terminal window and verify with: `python --version`

### Symptom: `setup-ezy-clipper.cmd` fails during `pip install`
- **Cause:** Network timeout, firewall restriction, or missing C++ compiler runtime.
- **Recovery:**
  1. Check your internet connection.
  2. Install Visual C++ Runtime: `winget install Microsoft.VCRedist.2015+.x64`
  3. Delete the failed virtual environment: delete folder `backend\.venv`
  4. Run `setup-ezy-clipper.cmd` again.

---

## 2. FFmpeg & FFprobe Issues

### Symptom: `[WARN] FFmpeg or FFprobe was not detected in system PATH`
- **Cause:** FFmpeg binaries are missing or not registered in the system environment variable `PATH`.
- **Recovery:**
  1. Install via winget: `winget install Gyan.FFmpeg`
  2. Close all open PowerShell and command prompt windows, then reopen.
  3. Verify by typing: `ffmpeg -version` and `ffprobe -version`
  4. If manually installed, add the folder containing `ffmpeg.exe` (e.g. `C:\ffmpeg\bin`) to your user or system PATH.

---

## 3. Server Startup & Port Conflicts

### Symptom: Browser displays `Unable to connect` or `This site can’t be reached` at `http://127.0.0.1:8000`
- **Cause:** Port 8000 is occupied by another application, or the server failed during initialization.
- **Recovery:**
  1. Run `stop-ezy-clipper.cmd` to terminate any previous background instances.
  2. Check if port 8000 is in use:
     ```powershell
     netstat -ano | findstr :8000
     ```
  3. Run on an alternate port:
     ```powershell
     $env:PORT = "8088"
     .\run-ezy-clipper.cmd
     ```
  4. Then open **`http://127.0.0.1:8088`** in your browser.

---

## 4. AI Transcription & Model Download Issues

### Symptom: Processing hangs at `Transcribing audio...` on the first video
- **Cause:** Initial model download (~480 MB from Hugging Face) is in progress or stalled due to a slow internet connection.
- **Recovery:**
  1. Allow 1–3 minutes on slower connections. Check folder `data\models\` to see if files are growing.
  2. If the download fails, verify internet access and restart the application.
  3. Once downloaded, future transcriptions do not require internet access.

### Symptom: `Could not locate cudnn_ops64_9.dll` or CUDA errors during transcription
- **Cause:** NVIDIA CUDA / cuDNN libraries are not installed in the global system path.
- **Recovery:**
  - This is non-fatal. Ezy-Clipper automatically falls back to CPU speech inference using quantized 8-bit weights.
  - To enable GPU speech transcription, open the **CUDA Setup** modal in the UI to stage the runtime into `data/bin/cuda/`.

---

## 5. Video Playback & Rendering Issues

### Symptom: Video preview freezes, but timeline playhead keeps moving
- **Cause:** Fixed in RC7. If observed on rare codecs, the browser hardware video decoder stalled.
- **Recovery:**
  1. Toggle audio mute/unmute (shortcut **M**) to reset the audio-video clock.
  2. Seek the playhead backwards and press **Spacebar** to resume playback.
  3. Convert unconventional source videos (e.g. variable frame-rate screen recordings) to constant 30fps MP4.

### Symptom: Text overlay does not appear in the exported video
- **Cause:** The text element timeline interval did not overlap with the rendered clip.
- **Recovery:**
  1. Open the project in the editor.
  2. Check that the text track duration bar visibly overlaps the section being exported.
  3. Save the project and re-render.

### Symptom: Video export crashes with NVENC error
- **Cause:** Out-of-memory error on the GPU or an outdated NVIDIA graphics driver.
- **Recovery:**
  1. Ezy-Clipper detects NVENC failures and falls back to CPU encoding automatically.
  2. Update your NVIDIA GPU driver to version 525.60 or newer.
  3. Close GPU-heavy games or rendering applications while exporting.

---

## 6. Permissions, OneDrive & Database Issues

### Symptom: `sqlite3.OperationalError: database is locked`
- **Cause:** The application folder or user data directory is being synced by OneDrive or another cloud storage provider.
- **Recovery:**
  1. Move the extracted Ezy-Clipper folder out of `C:\Users\<Name>\OneDrive\` into a local drive like `C:\Ezy-Clipper\` or `D:\Ezy-Clipper\`.
  2. Terminate background processes with `stop-ezy-clipper.cmd`.

### Symptom: Upgrading from Clipper AI to Ezy-Clipper
- **Expected Behavior:** On first launch, Ezy-Clipper detects `%USERPROFILE%\Videos\Clipper AI\clipper.db` and automatically migrates all projects and settings to `%USERPROFILE%\Videos\Ezy-Clipper\ezy_clipper.db` without deleting original data.
- **Recovery:** If your legacy projects do not appear, ensure `%USERPROFILE%\Videos\Clipper AI` was not moved or renamed.

---

## 7. How to Collect a Safe Diagnostic Report

When reporting an issue, follow these steps to generate a diagnostic report **without exposing private videos or sensitive personal information**:

1. Open PowerShell in your Ezy-Clipper folder.
2. Run preflight diagnostics:
   ```powershell
   .\start-ezy-clipper.ps1 -CheckOnly > diagnostic_report.txt
   ```
3. Run the standalone environment verifier:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\verify-ezy-clipper-environment.ps1 >> diagnostic_report.txt
   ```
4. Open `diagnostic_report.txt` and verify:
   - Personal video file paths and names are redacted.
   - Any sensitive user profile directory names are obscured.
5. Attach `diagnostic_report.txt` to your feedback report.
