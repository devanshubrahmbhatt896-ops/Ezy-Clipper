import logging
import os
import shutil
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from app.config import settings
from app.schemas import (
    FFmpegCapability,
    GPUCapability,
    NVENCCapability,
    StorageCapability,
    SystemCapabilitiesResponse,
    TranscriptionCapability,
)

logger = logging.getLogger("ezy_clipper.capabilities")

_cached_capabilities: Optional[SystemCapabilitiesResponse] = None
_audit_lock = threading.Lock()


def invalidate_capabilities_cache():
    """Clear cached capabilities so the next query performs a fresh probe."""
    global _cached_capabilities
    with _audit_lock:
        _cached_capabilities = None


def audit_gpu_and_driver() -> GPUCapability:
    """
    Independently inspect NVIDIA GPU, driver version, and VRAM using nvidia-smi.
    Falls back to Windows CIM query if nvidia-smi is unavailable.
    """
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi:
        try:
            cmd = [
                nvidia_smi,
                "--query-gpu=name,driver_version,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ]
            res = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=4,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                first_line = res.stdout.strip().splitlines()[0]
                parts = [p.strip() for p in first_line.split(",")]
                gpu_name = parts[0] if len(parts) > 0 else "NVIDIA GPU"
                driver_ver = parts[1] if len(parts) > 1 else None
                vram_total = int(float(parts[2])) if len(parts) > 2 and parts[2].replace(".", "").isdigit() else None
                vram_free = int(float(parts[3])) if len(parts) > 3 and parts[3].replace(".", "").isdigit() else None

                details = f"NVIDIA GPU: {gpu_name} (Driver {driver_ver or 'N/A'}, VRAM: {vram_free}/{vram_total} MB free)"
                return GPUCapability(
                    status="available",
                    gpu_detected=True,
                    gpu_name=gpu_name,
                    driver_version=driver_ver,
                    vram_total_mb=vram_total,
                    vram_free_mb=vram_free,
                    details=details,
                )
        except subprocess.TimeoutExpired:
            logger.warning("nvidia-smi probe timed out after 4 seconds.")
            return GPUCapability(
                status="error",
                gpu_detected=False,
                details="NVIDIA management utility (nvidia-smi) timed out during probe.",
                error_reason="Diagnostic timeout querying nvidia-smi.",
            )
        except Exception as exc:
            logger.warning("nvidia-smi probe exception: %s", exc)
            return GPUCapability(
                status="error",
                gpu_detected=False,
                details=f"Unexpected error running nvidia-smi: {exc}",
                error_reason=str(exc),
            )

    # Fallback: check Windows CIM controller if on Windows
    if os.name == "nt":
        try:
            cmd = [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_VideoController | Where-Object { $_.Name -match 'NVIDIA|GeForce|RTX|GTX|Radeon|Intel' } | Select-Object -ExpandProperty Name",
            ]
            res = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=4,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                lines = [line.strip() for line in res.stdout.strip().splitlines() if line.strip()]
                nvidia_lines = [l for l in lines if "nvidia" in l.lower() or "geforce" in l.lower() or "rtx" in l.lower()]
                if nvidia_lines:
                    gpu_name = nvidia_lines[0]
                    return GPUCapability(
                        status="available",
                        gpu_detected=True,
                        gpu_name=gpu_name,
                        details=f"NVIDIA GPU detected via Windows CIM: {gpu_name} (nvidia-smi not in PATH).",
                    )
                else:
                    return GPUCapability(
                        status="unavailable",
                        gpu_detected=False,
                        gpu_name=lines[0] if lines else None,
                        details=f"Non-NVIDIA display adapter detected: {lines[0] if lines else 'Generic'}.",
                    )
        except Exception as exc:
            logger.debug("Windows CIM GPU fallback check note: %s", exc)

    return GPUCapability(
        status="unavailable",
        gpu_detected=False,
        gpu_name=None,
        details="No discrete NVIDIA GPU detected on system.",
    )


def audit_ffmpeg_and_ffprobe() -> FFmpegCapability:
    """Check FFmpeg and FFprobe availability and parse version."""
    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")

    if not ffmpeg_bin or not ffprobe_bin:
        missing = []
        if not ffmpeg_bin:
            missing.append("ffmpeg")
        if not ffprobe_bin:
            missing.append("ffprobe")
        return FFmpegCapability(
            status="unavailable",
            ffmpeg_available=bool(ffmpeg_bin),
            ffprobe_available=bool(ffprobe_bin),
            ffmpeg_version=None,
            details=f"Missing required media binary: {', '.join(missing)}. Please install FFmpeg.",
            error_reason=f"Executable not found in PATH: {', '.join(missing)}",
        )

    version_str = None
    try:
        res = subprocess.run(
            [ffmpeg_bin, "-version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            version_str = res.stdout.strip().splitlines()[0].strip()
    except subprocess.TimeoutExpired:
        return FFmpegCapability(
            status="error",
            ffmpeg_available=True,
            ffprobe_available=True,
            ffmpeg_version=None,
            details="FFmpeg executable found, but 'ffmpeg -version' timed out.",
            error_reason="Timeout verifying FFmpeg version.",
        )
    except Exception as exc:
        return FFmpegCapability(
            status="error",
            ffmpeg_available=True,
            ffprobe_available=True,
            ffmpeg_version=None,
            details=f"Error executing FFmpeg: {exc}",
            error_reason=str(exc),
        )

    return FFmpegCapability(
        status="available",
        ffmpeg_available=True,
        ffprobe_available=True,
        ffmpeg_version=version_str or "Available",
        details=f"FFmpeg and FFprobe available ({version_str or 'verified'}).",
    )


def audit_nvenc(ffmpeg_available: bool, force_test: bool = False) -> NVENCCapability:
    """
    Test whether FFmpeg supports and can physically initialize the h264_nvenc encoder.
    Runs a tiny, bounded (40ms null) synthetic encode test.
    Never runs a real user video job as diagnostic.
    """
    if not ffmpeg_available:
        return NVENCCapability(
            status="unavailable",
            encoder_name="h264_nvenc",
            test_passed=False,
            fallback_encoder="libx264",
            details="FFmpeg binary not available; NVENC cannot be tested.",
            error_reason="FFmpeg unavailable",
        )

    if not getattr(settings, "ENABLE_NVENC", True):
        return NVENCCapability(
            status="unavailable",
            encoder_name="h264_nvenc",
            test_passed=False,
            fallback_encoder="libx264",
            details="NVENC hardware acceleration disabled by configuration (ENABLE_NVENC=false).",
            error_reason="Disabled by user configuration",
        )

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return NVENCCapability(
            status="unavailable",
            encoder_name="h264_nvenc",
            test_passed=False,
            fallback_encoder="libx264",
            details="FFmpeg not found in PATH.",
            error_reason="FFmpeg executable missing",
        )

    test_cmd = [
        ffmpeg_bin,
        "-v",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=256x256:d=0.04",
        "-c:v",
        "h264_nvenc",
        "-f",
        "null",
        "-",
    ]

    try:
        res = subprocess.run(
            test_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=4,
            check=False,
        )
        if res.returncode == 0:
            return NVENCCapability(
                status="available",
                encoder_name="h264_nvenc",
                test_passed=True,
                fallback_encoder="libx264",
                details="NVENC hardware encoder verified and functional for rapid MP4 export.",
            )
        else:
            err_msg = res.stderr.strip()[:200] or f"Exit code {res.returncode}"
            return NVENCCapability(
                status="unavailable",
                encoder_name="h264_nvenc",
                test_passed=False,
                fallback_encoder="libx264",
                details=f"NVENC encoder unavailable ({err_msg}). Software encoding (libx264) will be used.",
                error_reason=err_msg,
            )
    except subprocess.TimeoutExpired:
        logger.warning("NVENC probe timed out after 4 seconds.")
        return NVENCCapability(
            status="error",
            encoder_name="h264_nvenc",
            test_passed=False,
            fallback_encoder="libx264",
            details="NVENC probe timed out. Software encoding (libx264) will be used as fallback.",
            error_reason="Diagnostic timeout running NVENC test encode",
        )
    except Exception as exc:
        logger.warning("NVENC probe exception: %s", exc)
        return NVENCCapability(
            status="error",
            encoder_name="h264_nvenc",
            test_passed=False,
            fallback_encoder="libx264",
            details=f"Unexpected error probing NVENC: {exc}. Software encoding (libx264) will be used.",
            error_reason=str(exc),
        )


def audit_transcription(gpu_detected: bool, model_name: Optional[str] = None) -> TranscriptionCapability:
    """
    Audit CTranslate2 / faster-whisper transcription capabilities.
    Distinguishes CUDA status (available, not_tested, unavailable, error) and guarantees CPU fallback.
    """
    model_name = model_name or getattr(settings, "WHISPER_MODEL", "small")

    # 1. CPU transcription verification
    cpu_status = "unavailable"
    try:
        import ctranslate2
        cpu_types = ctranslate2.get_supported_compute_types("cpu")
        if cpu_types:
            cpu_status = "available"
    except Exception as exc:
        logger.debug("CTranslate2 CPU check note: %s", exc)

    # 2. CUDA transcription check
    cuda_device_count = 0
    cuda_status = "unavailable"
    cublas_loadable = False
    cuda_error_reason = None
    inference_ready = False

    try:
        from app.cuda_manager import is_cuda_inference_ready
        inference_ready = is_cuda_inference_ready()
    except Exception:
        pass

    try:
        import ctranslate2
        cuda_device_count = ctranslate2.get_cuda_device_count()
    except Exception as exc:
        logger.debug("CTranslate2 CUDA query note: %s", exc)

    # Check cublas library loadability on Windows
    if os.name == "nt":
        import ctypes
        try:
            from app.cuda_manager import register_cuda_dll_directory
            register_cuda_dll_directory()
        except Exception:
            pass

        h = ctypes.windll.kernel32.LoadLibraryW("cublas64_12.dll")
        if h:
            cublas_loadable = True
            try:
                ctypes.windll.kernel32.FreeLibrary(h)
            except Exception:
                pass
        else:
            win_err = ctypes.GetLastError()
            cuda_error_reason = f"cublas64_12.dll not loadable (WinError {win_err})"
    else:
        cublas_loadable = cuda_device_count > 0

    if inference_ready and cuda_device_count > 0 and cublas_loadable:
        cuda_status = "available"
        active_device = "cuda"
        active_compute = "float16"
        details = "NVIDIA CUDA acceleration verified and active for faster-whisper (float16)."
    elif cuda_device_count > 0 and cublas_loadable:
        cuda_status = "not_tested"
        active_device = "cpu"
        active_compute = "int8"
        details = (
            "NVIDIA GPU and CUDA 12 runtime detected. Full GPU inference is ready to be verified. "
            "Running on multi-core CPU (int8) until verified."
        )
    elif gpu_detected:
        cuda_status = "unavailable"
        active_device = "cpu"
        active_compute = "int8"
        details = (
            f"NVIDIA GPU detected, but CUDA 12 runtime is unavailable ({cuda_error_reason or 'missing dependencies'}). "
            "Running safely on multi-core CPU (int8)."
        )
    else:
        cuda_status = "unavailable"
        active_device = "cpu"
        active_compute = "int8"
        details = "No discrete CUDA GPU detected. Running safely on multi-core CPU (int8)."

    # 3. Model cache check
    model_cached = False
    models_dir = getattr(settings, "WHISPER_MODELS_DIR", None)
    if models_dir and Path(models_dir).exists():
        matches = list(Path(models_dir).glob(f"*{model_name}*"))
        model_cached = len(matches) > 0

    return TranscriptionCapability(
        cuda_status=cuda_status,
        cpu_status=cpu_status,
        active_device=active_device,
        active_compute_type=active_compute,
        cuda_device_count=cuda_device_count,
        cublas_loadable=cublas_loadable,
        inference_ready=inference_ready,
        model_cached=model_cached,
        model_name=model_name,
        details=details,
        cuda_error_reason=cuda_error_reason,
    )


def audit_storage() -> StorageCapability:
    """Verify write permissions to data and jobs directories."""
    data_dir = getattr(settings, "DATA_DIR", Path("./data"))
    jobs_dir = getattr(settings, "JOBS_DIR", Path("./data/jobs"))

    try:
        Path(data_dir).mkdir(parents=True, exist_ok=True)
        Path(jobs_dir).mkdir(parents=True, exist_ok=True)

        test_file = Path(jobs_dir) / f".write_audit_{os.getpid()}"
        test_file.write_text("ok", encoding="utf-8")
        test_file.unlink(missing_ok=True)

        return StorageCapability(
            status="available",
            storage_writable=True,
            data_dir=str(data_dir),
            jobs_dir_writable=True,
            details=f"Storage writable at {data_dir}.",
        )
    except Exception as exc:
        return StorageCapability(
            status="error",
            storage_writable=False,
            data_dir=str(data_dir),
            jobs_dir_writable=False,
            details=f"Storage directory write failure: {exc}",
            error_reason=str(exc),
        )


def audit_system_capabilities(force_refresh: bool = False) -> SystemCapabilitiesResponse:
    """
    Perform complete capability audit across GPU, NVENC, transcription, FFmpeg, and storage.
    Thread-safe and cached.
    """
    global _cached_capabilities
    with _audit_lock:
        if _cached_capabilities is not None and not force_refresh:
            return _cached_capabilities

        # Run independent component checks
        gpu_cap = audit_gpu_and_driver()
        ffmpeg_cap = audit_ffmpeg_and_ffprobe()
        nvenc_cap = audit_nvenc(ffmpeg_available=ffmpeg_cap.ffmpeg_available)
        transcribe_cap = audit_transcription(gpu_detected=gpu_cap.gpu_detected)
        storage_cap = audit_storage()

        # Compute overall status
        if ffmpeg_cap.status != "available" or storage_cap.status != "available":
            overall_status = "degraded"
            summary = "System is in a degraded state: required media tools or storage are unavailable."
            recommended_mode = "cpu"
        elif transcribe_cap.cuda_status == "available" and nvenc_cap.status == "available":
            overall_status = "gpu_ready"
            summary = "Full GPU acceleration active: verified CUDA transcription and NVENC video encoding."
            recommended_mode = "gpu"
        elif (
            transcribe_cap.cuda_status == "available"
            or nvenc_cap.status == "available"
            or (gpu_cap.gpu_detected and (nvenc_cap.test_passed or transcribe_cap.cublas_loadable))
        ):
            overall_status = "partial_gpu"
            active_parts = []
            if nvenc_cap.status == "available":
                active_parts.append("NVENC video rendering")
            if transcribe_cap.cuda_status == "available":
                active_parts.append("CUDA transcription")
            elif transcribe_cap.cuda_status == "not_tested":
                active_parts.append("CUDA runtime detected (unverified, CPU fallback active)")
            summary = f"Partial GPU acceleration: {', '.join(active_parts) if active_parts else 'GPU detected with CPU fallback'}."
            recommended_mode = "auto"
        elif transcribe_cap.cpu_status == "available" and ffmpeg_cap.status == "available":
            overall_status = "cpu_fallback"
            summary = "Running on multi-core CPU fallback: CPU transcription (int8) and software video encoding (libx264)."
            recommended_mode = "cpu"
        else:
            overall_status = "error"
            summary = "Neither GPU nor CPU processing capabilities are functional."
            recommended_mode = "cpu"

        now_iso = datetime.now(timezone.utc).isoformat()

        _cached_capabilities = SystemCapabilitiesResponse(
            overall_status=overall_status,
            summary=summary,
            checked_at=now_iso,
            gpu=gpu_cap,
            nvenc=nvenc_cap,
            transcription=transcribe_cap,
            ffmpeg=ffmpeg_cap,
            storage=storage_cap,
            recommended_mode=recommended_mode,
        )

        logger.info(
            "System capabilities audited: overall=%s, gpu=%s, nvenc=%s, cuda=%s, cpu=%s",
            overall_status,
            gpu_cap.status,
            nvenc_cap.status,
            transcribe_cap.cuda_status,
            transcribe_cap.cpu_status,
        )

        return _cached_capabilities


def get_cached_capabilities() -> Optional[SystemCapabilitiesResponse]:
    """Retrieve existing cached capabilities without re-running probe."""
    return _cached_capabilities


def run_startup_capability_audit():
    """
    Lightweight background startup audit.
    Executes in a separate daemon thread to ensure FastAPI lifespan is completely non-blocking.
    """
    def _worker():
        try:
            logger.info("Starting automatic startup capability audit...")
            audit_system_capabilities(force_refresh=True)
            logger.info("Automatic startup capability audit completed successfully.")
        except Exception as exc:
            logger.error("Startup capability audit encountered error: %s", exc, exc_info=True)

    thread = threading.Thread(target=_worker, name="StartupCapabilityAudit", daemon=True)
    thread.start()
    return thread


def resolve_processing_capabilities(preference: str = "auto") -> Dict[str, Any]:
    """
    Centralized resolution for processing components (jobs, transcription, and render).
    Returns verified devices for transcription and video encoding independently.
    Decoupled: transcription device does not force video encoding device.
    """
    caps = audit_system_capabilities(force_refresh=False)
    pref = (preference or "auto").strip().lower()

    # Video encoding selection
    nvenc_usable = (
        pref != "cpu"
        and caps.nvenc.status == "available"
        and caps.nvenc.test_passed
    )
    video_encoder = "h264_nvenc" if nvenc_usable else "libx264"

    # Transcription device selection
    if pref == "cpu":
        transcription_device = "cpu"
        transcription_compute = "int8"
        transcription_mode = "cpu"
        warning = None
    elif pref == "gpu":
        if caps.transcription.cuda_status == "available":
            transcription_device = "cuda"
            transcription_compute = "float16"
            transcription_mode = "gpu"
            warning = None
        else:
            transcription_device = "cpu"
            transcription_compute = "int8"
            transcription_mode = "gpu_unavailable"
            warning = (
                f"Explicit GPU mode requested, but verified CUDA transcription is unavailable "
                f"({caps.transcription.cuda_error_reason or 'unverified'}). Please switch to Auto or CPU mode."
            )
    else:  # auto
        if caps.transcription.cuda_status == "available":
            transcription_device = "cuda"
            transcription_compute = "float16"
            transcription_mode = "auto"
            warning = None
        else:
            transcription_device = "cpu"
            transcription_compute = "int8"
            transcription_mode = "auto"
            warning = f"Auto mode: using CPU fallback ({caps.transcription.details})"

    return {
        "transcription_mode": transcription_mode,
        "transcription_device": transcription_device,
        "transcription_compute": transcription_compute,
        "video_encoder": video_encoder,
        "nvenc_usable": nvenc_usable,
        "warning": warning,
        "overall_status": caps.overall_status,
        "checked_at": caps.checked_at,
    }
