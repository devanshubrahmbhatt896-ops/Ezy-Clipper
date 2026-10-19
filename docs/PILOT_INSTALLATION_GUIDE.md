# Ezy-Clipper (v0.2.0-rc1) — Comprehensive Windows Installation Guide

This guide details the complete installation requirements, runtime environment, hardware support, and configuration practices for **Ezy-Clipper**.

---

## 1. Supported and Tested Environments

| Component | Officially Supported & Tested | Unverified / Unsupported |
| :--- | :--- | :--- |
| **Operating System** | Windows 10 (64-bit, Build 19041+) / Windows 11 (64-bit) | Windows 7/8, Windows 32-bit, Windows on ARM64, macOS, Linux* |
| **Architecture** | x86_64 (Intel Core i5/i7/i9 or AMD Ryzen 5/7/9) | 32-bit x86, ARM64 |
| **Python Version** | Python 3.10, 3.11, 3.12, 3.13, 3.14 (64-bit) | Python 2.x, Python 3.9 or earlier, 32-bit Python |
| **Media Engine** | FFmpeg 5.x, 6.x, 7.x (Gyan.FFmpeg build recommended) | Custom builds missing libx264 or AAC encoders |
| **Runtime Libraries** | Microsoft Visual C++ 2015–2022 Redistributable (x64) | Missing C++ runtime DLLs |

*\*Note: While backend code is largely cross-platform, the distribution scripts and pilot release package are packaged and tested specifically for 64-bit Windows environments.*

---

## 2. System Hardware Requirements

### Minimum Requirements (CPU-Only Mode)
- **Processor:** 4-core 64-bit CPU (Intel Core 8th Gen+ or AMD Ryzen 2000+)
- **System Memory (RAM):** 8 GB RAM (16 GB recommended for 1080p video processing)
- **Storage:** 2.5 GB available disk space for dependencies and models + room for video files
- **Display:** 1280 x 720 minimum screen resolution (1920 x 1080 recommended)

### Recommended Hardware (GPU-Accelerated Mode)
- **Graphics Card (GPU):** NVIDIA GeForce GTX 10-series (Pascal), RTX 20/30/40-series, or NVIDIA Quadro
- **Driver:** NVIDIA Game Ready / Studio Driver version 525.60 or newer
- **VRAM:** 4 GB VRAM or higher

> [!NOTE]
> **Optional Acceleration vs. Required Functionality:**
> An NVIDIA GPU is **optional**. Ezy-Clipper defaults to software encoding via FFmpeg `libx264` and CPU speech inference via quantized 8-bit `ctranslate2`. If an NVIDIA GPU with NVENC is detected, video rendering accelerates automatically; if GPU VRAM runs out, it falls back seamlessly to CPU rendering without failing the export.

---

## 3. Step-by-Step Prerequisites Installation

Open **PowerShell** as an administrator or normal user and run:

### Step A: Install Python 3.14 (64-bit)
```powershell
winget install Python.Python.3.14
```
*Alternatively, download from [python.org](https://www.python.org/downloads/) — be sure to check **"Add python.exe to PATH"**.*

### Step B: Install FFmpeg
```powershell
winget install Gyan.FFmpeg
```

### Step C: Install Microsoft Visual C++ Runtime
```powershell
winget install Microsoft.VCRedist.2015+.x64
```

### Step D: Verify Installations
Close and reopen your PowerShell window, then run:
```powershell
python --version
ffmpeg -version
ffprobe -version
```
Each command should return its respective version number without errors.

---

## 4. Disk Space and Directory Structure

Ezy-Clipper organizes data cleanly without polluting system folders:

- **Application Directory:** Extract to a normal user-writable path such as:
  - `C:\Ezy-Clipper\ezy-clipper-v0.2.0-rc1\`
  - `D:\Ezy-Clipper\ezy-clipper-v0.2.0-rc1\`
  - *Avoid OneDrive, SharePoint, or network shares, as real-time SQLite database synchronization can lock files.*
- **Virtual Environment:** `backend\.venv\` (~1.2 GB after installing dependencies).
- **AI Model Cache:** `data\models\` (~480 MB for `faster-whisper-small`).
- **User Video Data & Projects:** `%USERPROFILE%\Videos\Ezy-Clipper\`
  - Projects: `%USERPROFILE%\Videos\Ezy-Clipper\projects\`
  - Rendered Exports: `%USERPROFILE%\Videos\Ezy-Clipper\projects\<project_id>\renders\`
  - Database: `%USERPROFILE%\Videos\Ezy-Clipper\ezy_clipper.db`

---

## 5. First-Run Setup & Internet Requirement

### When is Internet Needed?
1. **Initial Setup:** During execution of `setup-ezy-clipper.cmd`, pip downloads required Python packages from PyPI.
2. **First Speech Transcription:** When you process your first video, Ezy-Clipper downloads the `faster-whisper-small` model (~480 MB) from Hugging Face into `data\models\`. Depending on your connection speed, this takes 30–90 seconds.

### When is Ezy-Clipper Offline?
After the model weights are stored in `data\models\`, **all transcription, AI highlight detection, editing, and rendering run 100% offline with zero cloud API dependencies and zero network egress.**

---

## 6. Execution and Script Reference

The following scripts are provided in the root directory:

| Script Name | Purpose | How to Run |
| :--- | :--- | :--- |
| `verify-ezy-clipper-environment.cmd` | Standalone environment and dependency checker | Double-click or run in cmd |
| `setup-ezy-clipper.cmd` | Creates `backend\.venv` and installs packages | Double-click or run in cmd |
| `run-ezy-clipper.cmd` | Launches production server and opens browser | Double-click or run in cmd |
| `stop-ezy-clipper.cmd` | Safely terminates all running background processes | Double-click or run in cmd |
| `start-ezy-clipper.ps1` | PowerShell native launch script (`-Production`, `-CheckOnly`, `-NoBrowser`) | PowerShell terminal |
| `setup-ezy-clipper.ps1` | PowerShell native environment installer | PowerShell terminal |
| `stop-ezy-clipper.ps1` | PowerShell native safe shutdown script | PowerShell terminal |
| `run-clipper.cmd` / `setup-clipper.cmd` | Backward-compatible forwarders from legacy versions | Double-click |

---

## 7. Port Configurations and Permissions

- **Default Web Port:** `8000` (`http://127.0.0.1:8000`).
- **Changing the Port:** If port 8000 is occupied by another application, set the `PORT` or `EZY_CLIPPER_PORT` environment variable before starting:
  ```powershell
  $env:PORT = "8080"
  .\run-ezy-clipper.cmd
  ```
- **Antivirus Software:** Some aggressive third-party antivirus suites may flag freshly created virtual environments in `backend\.venv\Scripts\python.exe`. If you encounter a `PermissionError` during setup, add an exclusion for the extracted Ezy-Clipper folder.
- **Upgrades and Backups:** To back up your existing projects and settings before trying a new release candidate, copy `%USERPROFILE%\Videos\Ezy-Clipper\` to a backup drive.
