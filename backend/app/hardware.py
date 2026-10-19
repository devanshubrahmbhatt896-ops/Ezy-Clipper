import logging
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("ezy_clipper.hardware")


@dataclass
class HardwareCapabilities:
    gpu_detected: bool
    gpu_name: Optional[str]
    cuda_device_count: int
    ctranslate2_cuda_supported: bool
    supported_devices: List[str]
    recommended_mode: str
    active_runtime_device: str
    active_runtime_compute: str
    details: str
    cuda_available: bool = False
    cuda_error_reason: Optional[str] = None
    inference_ready: bool = False
    nvenc_available: bool = False


_cached_capabilities: Optional[HardwareCapabilities] = None
_cached_nvenc_available: Optional[bool] = None
_nvenc_probe_lock = threading.Lock()


def invalidate_hardware_cache():
    """Clear cached hardware capabilities so next probe reflects latest verification/state."""
    global _cached_capabilities, _cached_nvenc_available
    _cached_capabilities = None
    with _nvenc_probe_lock:
        _cached_nvenc_available = None
    try:
        from app.capabilities import invalidate_capabilities_cache
        invalidate_capabilities_cache()
    except Exception:
        pass


def check_nvenc_usable(force_refresh: bool = False) -> bool:
    """
    Verify whether FFmpeg supports and can physically initialize the h264_nvenc encoder.
    Uses centralized capability audit with safe bounded synthetic encode. Thread-safe and cached.
    """
    global _cached_nvenc_available
    with _nvenc_probe_lock:
        if _cached_nvenc_available is not None and not force_refresh:
            return _cached_nvenc_available

        try:
            from app.capabilities import audit_ffmpeg_and_ffprobe, audit_nvenc
            ff_cap = audit_ffmpeg_and_ffprobe()
            nvenc_cap = audit_nvenc(ffmpeg_available=ff_cap.ffmpeg_available, force_test=force_refresh)
            _cached_nvenc_available = nvenc_cap.status == "available" and nvenc_cap.test_passed
        except Exception as exc:
            logger.info("NVENC check exception: %s", exc)
            _cached_nvenc_available = False

        return _cached_nvenc_available


def check_cuda_runtime_usable() -> Tuple[bool, Optional[str]]:
    """
    Verify whether CTranslate2 CUDA inference runtime is actually loadable and functional.
    Specifically checks for essential CUDA runtime DLLs (cublas64_12.dll on Windows)
    to prevent runtime crashes and hangs during transcription.
    """
    try:
        import ctranslate2

        device_count = ctranslate2.get_cuda_device_count()
        if device_count <= 0:
            return False, "No CUDA devices reported by driver."
        supported_types = ctranslate2.get_supported_compute_types("cuda")
        if not supported_types:
            return False, "No supported compute types found for CUDA."
    except Exception as exc:
        return False, f"CTranslate2 CUDA query failed: {exc}"

    if os.name == "nt":
        import ctypes

        # Register persistent CUDA runtime directory if present
        try:
            from app.cuda_manager import register_cuda_dll_directory
            register_cuda_dll_directory()
        except Exception:
            pass

        # Windows requires cublas64_12.dll for CTranslate2 CUDA 12 execution
        h = ctypes.windll.kernel32.LoadLibraryW("cublas64_12.dll")
        if not h:
            err = ctypes.GetLastError()
            return False, f"Library cublas64_12.dll is not found or cannot be loaded (WinError {err})."
        try:
            ctypes.windll.kernel32.FreeLibrary(h)
        except Exception:
            pass

    return True, None


def detect_system_gpu_name() -> Optional[str]:
    """Detect NVIDIA or primary GPU model using Windows CIM/WMI or nvidia-smi."""
    # 1. Try nvidia-smi if installed
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi:
        try:
            res = subprocess.run(
                [nvidia_smi, "--query-gpu=name", "--format=csv,noheader"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=3,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip().splitlines()[0].strip()
        except Exception:
            pass

    # 2. Try powershell CIM query for video controller on Windows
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
                # Prefer NVIDIA GPU name if present
                nvidia_lines = [l for l in lines if "nvidia" in l.lower() or "geforce" in l.lower() or "rtx" in l.lower()]
                if nvidia_lines:
                    return nvidia_lines[0]
                return lines[0]
        except Exception:
            pass

    return None


def probe_hardware_capabilities(force_refresh: bool = False) -> HardwareCapabilities:
    """
    Check runtime inference capabilities for faster-whisper / CTranslate2.
    Ensures CPU is guaranteed fallback, checks actual CUDA device count in CTranslate2,
    and requires verified inference execution before marking CUDA available for user selection.
    """
    global _cached_capabilities
    if _cached_capabilities is not None and not force_refresh:
        return _cached_capabilities

    gpu_name = detect_system_gpu_name()
    cuda_device_count = 0
    try:
        import ctranslate2

        cuda_device_count = ctranslate2.get_cuda_device_count()
    except Exception:
        pass

    cuda_usable, cuda_reason = check_cuda_runtime_usable()
    gpu_detected = bool(gpu_name or cuda_device_count > 0)

    # Check verified inference status from cuda_manager
    try:
        from app.cuda_manager import is_cuda_inference_ready
        inference_ready = is_cuda_inference_ready()
    except Exception:
        inference_ready = False

    supported_devices = ["cpu"]
    cuda_available = cuda_usable and inference_ready

    if cuda_available:
        supported_devices.append("gpu")

    recommended_mode = "gpu" if cuda_available else "cpu"

    if cuda_available:
        details = f"NVIDIA GPU detected ({gpu_name or 'CUDA Device 0'}) with verified CTranslate2 CUDA inference support."
        active_device = "cuda"
        active_compute = "float16"
    elif cuda_usable and not inference_ready:
        details = (
            f"GPU detected ({gpu_name or 'NVIDIA Device'}) with CUDA runtime libraries present, "
            "but GPU inference has not yet been verified. Run GPU Verification in CUDA Setup to activate CUDA. "
            "Running on multi-core CPU (int8 quantization)."
        )
        active_device = "cpu"
        active_compute = "int8"
    elif gpu_detected:
        reason_note = f": {cuda_reason}" if cuda_reason else ""
        details = (
            f"GPU detected ({gpu_name or 'NVIDIA Device'}), but CUDA 12 runtime is unavailable{reason_note}. "
            "Running on multi-core CPU (int8 quantization)."
        )
        active_device = "cpu"
        active_compute = "int8"
    else:
        details = "No discrete CUDA GPU detected. Running on multi-core CPU (int8 quantization)."
        active_device = "cpu"
        active_compute = "int8"

    nvenc_available = check_nvenc_usable(force_refresh=force_refresh)

    _cached_capabilities = HardwareCapabilities(
        gpu_detected=gpu_detected,
        gpu_name=gpu_name,
        cuda_device_count=cuda_device_count,
        ctranslate2_cuda_supported=cuda_usable,
        supported_devices=supported_devices,
        recommended_mode=recommended_mode,
        active_runtime_device=active_device,
        active_runtime_compute=active_compute,
        details=details,
        cuda_available=cuda_available,
        cuda_error_reason=cuda_reason if not cuda_usable else ("GPU verification required before activation" if not inference_ready else None),
        inference_ready=inference_ready,
        nvenc_available=nvenc_available,
    )
    return _cached_capabilities


def resolve_hardware_mode(
    preference: str = "auto",
) -> Tuple[str, str, str, Optional[str]]:
    """
    Resolve requested mode ('auto', 'cpu', 'gpu') into:
    (resolved_mode, device, compute_type, warning_or_error_message).

    - 'cpu': Always uses CPU int8. Never attempts CUDA.
    - 'gpu': Validates verified CUDA availability. If not ready, returns ('gpu_unavailable', 'cpu', 'int8', err_msg).
    - 'auto': If CUDA inference is verified, uses cuda/float16; otherwise cleanly falls back to cpu/int8.
    """
    caps = probe_hardware_capabilities()
    pref = (preference or "auto").strip().lower()

    if pref == "cpu":
        return ("cpu", "cpu", "int8", None)

    if pref == "gpu":
        if caps.cuda_available:
            return ("gpu", "cuda", "float16", None)
        else:
            if caps.ctranslate2_cuda_supported and not caps.inference_ready:
                msg = (
                    "Explicit GPU mode requested, but GPU inference has not been verified yet. "
                    "Please run 'Verify GPU' in CUDA Setup before selecting GPU mode."
                )
            else:
                msg = (
                    f"Explicit GPU mode requested, but CUDA runtime is unavailable: "
                    f"{caps.cuda_error_reason or 'cublas64_12.dll not found'}. "
                    f"Please switch to CPU or Auto mode."
                )
            return ("gpu_unavailable", "cpu", "int8", msg)

    # Mode is "auto"
    if caps.cuda_available:
        return ("auto", "cuda", "float16", None)
    else:
        if caps.ctranslate2_cuda_supported and not caps.inference_ready:
            msg = "Auto mode: CUDA inference unverified. Running on multi-core CPU (int8)."
        else:
            msg = (
                f"Auto mode: CUDA inference unavailable ({caps.cuda_error_reason or 'missing dependencies'}). "
                f"Running on multi-core CPU (int8)."
            )
        return ("auto", "cpu", "int8", msg)


def get_hardware_info_dict() -> Dict[str, Any]:
    """Return serializable hardware capability overview."""
    caps = probe_hardware_capabilities()
    from app.config import settings

    model_cached = False
    if settings.WHISPER_MODELS_DIR.exists():
        matches = list(settings.WHISPER_MODELS_DIR.glob(f"*{settings.WHISPER_MODEL}*"))
        model_cached = len(matches) > 0

    return {
        "gpu_detected": caps.gpu_detected,
        "gpu_name": caps.gpu_name or "None",
        "cuda_device_count": caps.cuda_device_count,
        "ctranslate2_cuda_supported": caps.ctranslate2_cuda_supported,
        "cuda_available": caps.cuda_available,
        "inference_ready": caps.inference_ready,
        "nvenc_available": caps.nvenc_available,
        "supported_modes": ["auto", "cpu", "gpu"],
        "recommended_mode": caps.recommended_mode,
        "active_device": caps.active_runtime_device,
        "active_compute_type": caps.active_runtime_compute,
        "detected_device": caps.gpu_name if caps.cuda_available else "CPU (Multi-Core)",
        "transcription_model": f"faster-whisper ({settings.WHISPER_MODEL})",
        "model_cached": model_cached,
        "version": "0.2.0",
        "details": caps.details,
    }
