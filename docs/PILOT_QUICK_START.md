# Ezy-Clipper (v0.2.0-rc1) — Pilot Quick-Start Guide

Welcome to the **Ezy-Clipper** pilot testing program! This guide will get you up and running with Ezy-Clipper in under 5 minutes.

---

## What is Ezy-Clipper?

**Ezy-Clipper** is a local-first desktop application that transforms long-form videos into viral vertical clips for platforms like TikTok, YouTube Shorts, and Instagram Reels. It analyzes spoken audio with speech AI, identifies key highlight moments, provides a modern multitrack video editor with text overlays, and renders high-definition MP4 videos directly on your computer.

> [!IMPORTANT]
> **Prerelease Status:**
> This version (`v0.2.0-rc1`) is a **Release Candidate** distributed to a small, controlled group of pilot testers. It is designed for testing on **Windows 10 or Windows 11 (64-bit)**.

---

## 1. Prerequisites (Check Before Starting)

Before running Ezy-Clipper, ensure your system has the following:

1. **Windows 10 or 11 (64-bit x64)**
2. **Python 3.10 or higher** (Python 3.11, 3.12, 3.13, or 3.14 x64)
3. **FFmpeg & FFprobe** (essential for audio/video decoding and encoding)
4. **Microsoft Visual C++ 2015–2022 Redistributable (x64)** (required by speech AI libraries)
5. **Internet connection** for initial setup and the very first AI transcription model download (~480 MB). Subsequent runs operate 100% offline.

> [!TIP]
> **Fast Prerequisite Installation:**
> Open PowerShell and run:
> ```powershell
> winget install Python.Python.3.14
> winget install Gyan.FFmpeg
> winget install Microsoft.VCRedist.2015+.x64
> ```
> *Restart your PowerShell or Command Prompt window after installing.*

---

## 2. Verify Your Environment

Before starting setup, run the standalone verification tool to confirm your computer is ready:

1. Double-click **`verify-ezy-clipper-environment.cmd`** (or right-click `verify-ezy-clipper-environment.ps1` and select **Run with PowerShell**).
2. Look at the output:
   - If everything shows **`[PASS]`**, you are ready to proceed!
   - If you see any **`[FAIL]`** items, follow the plain-English resolution instructions displayed in the window.

---

## 3. Extract the Package

1. Locate your archive: `ezy-clipper-v0.2.0-rc1.zip`.
2. Right-click the ZIP file and select **Extract All...**.
3. Choose a permanent, normal folder (for example, `C:\Ezy-Clipper` or `D:\Ezy-Clipper`).
   - *Do not extract into cloud-synced folders like OneDrive or restricted system folders like `C:\Program Files`.*

---

## 4. Run Initial Setup (One-Time Only)

1. Open the extracted `ezy-clipper-v0.2.0-rc1` folder.
2. Double-click **`setup-ezy-clipper.cmd`** (or run `.\setup-ezy-clipper.ps1` in PowerShell).
3. The script will:
   - Check your Python and FFmpeg installations.
   - Create an isolated virtual environment (`backend\.venv`).
   - Install required dependencies automatically.
4. When setup finishes successfully, press any key to close the window.

---

## 5. Launch Ezy-Clipper

1. Double-click **`run-ezy-clipper.cmd`** (or run `.\start-ezy-clipper.ps1 -Production`).
2. The server will start, and your default web browser will automatically open:
   👉 **[http://127.0.0.1:8000](http://127.0.0.1:8000)**
3. You will see the **Ezy-Clipper Studio** dashboard.

---

## 6. Create Your First Clip (Workflow Walkthrough)

1. **Import a Video:**
   - Click **New Project** or drag-and-drop a video file (MP4, MOV, MKV, or WEBM).
2. **Explore AI Highlights or Timeline Editor:**
   - Ezy-Clipper automatically transcribes spoken audio using local Faster-Whisper AI and identifies highlight segments.
   - Click **Open in Editor** to access the modern multitrack timeline.
3. **Add Text Overlays:**
   - Click the **Text** tool on the left toolbar or press the **T** button.
   - Type your text (e.g. `"WATCH THIS!"`), choose your font size, weight, and color.
   - Adjust the overlay start and end handles on the timeline.
4. **Preview Playback:**
   - Press **Spacebar** or click **Play** to preview your video.
   - Use the **Audio Toggle** button (shortcut **M**) to unmute or mute audio preview.
5. **Export Your MP4:**
   - Click **Export Video** in the top right corner.
   - Choose your export settings (default: 9:16 vertical 720x1280 or 1080x1920).
   - Click **Start Export**. Progress is reported in real time.
6. **Locate Your Exported Video:**
   - When rendering completes, click **Open Folder** or navigate to:
     `%USERPROFILE%\Videos\Ezy-Clipper\projects\<project-id>\renders\`

---

## 7. Safely Shut Down

When you are finished using Ezy-Clipper:

1. Double-click **`stop-ezy-clipper.cmd`** (or run `.\stop-ezy-clipper.ps1` in PowerShell).
2. This cleanly stops the background service and releases all files and ports.

---

## Need Help?

- Check **[`PILOT_TROUBLESHOOTING.md`](./PILOT_TROUBLESHOOTING.md)** for common solutions.
- Refer to **[`PILOT_TEST_CHECKLIST.md`](./PILOT_TEST_CHECKLIST.md)** for testing instructions.
- Share your experience using **[`PILOT_FEEDBACK_TEMPLATE.md`](./PILOT_FEEDBACK_TEMPLATE.md)**.
