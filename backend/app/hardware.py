import logging
import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("clipper.hardware")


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


_cached_capabilities: Optional[HardwareCapabilities] = None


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
    Ensures CPU is guaranteed fallback, and checks actual CUDA device count in CTranslate2.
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
    supported_devices = ["cpu"]
    if cuda_usable:
        supported_devices.append("gpu")

    recommended_mode = "gpu" if cuda_usable else "cpu"

    if cuda_usable:
        details = f"NVIDIA GPU detected ({gpu_name or 'CUDA Device 0'}) with functional CTranslate2 CUDA inference support."
        active_device = "cuda"
        active_compute = "float16"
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
        cuda_available=cuda_usable,
        cuda_error_reason=cuda_reason,
    )
    return _cached_capabilities


def resolve_hardware_mode(
    preference: str = "auto",
) -> Tuple[str, str, str, Optional[str]]:
    """
    Resolve requested mode ('auto', 'cpu', 'gpu') into:
    (resolved_mode, device, compute_type, warning_or_error_message).

    - 'cpu': Always uses CPU int8. Never attempts CUDA.
    - 'gpu': Validates CUDA availability. If missing, returns ('gpu_unavailable', 'cpu', 'int8', err_msg).
    - 'auto': If CUDA is verified working, uses cuda/float16; otherwise cleanly falls back to cpu/int8.
    """
    caps = probe_hardware_capabilities()
    pref = (preference or "auto").strip().lower()

    if pref == "cpu":
        return ("cpu", "cpu", "int8", None)

    if pref == "gpu":
        if caps.cuda_available:
            return ("gpu", "cuda", "float16", None)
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
        msg = (
            f"Auto mode: CUDA inference unavailable ({caps.cuda_error_reason or 'missing dependencies'}). "
            f"Running on multi-core CPU (int8)."
        )
        return ("auto", "cpu", "int8", msg)


def get_hardware_info_dict() -> Dict[str, Any]:
    """Return serializable hardware capability overview."""
    caps = probe_hardware_capabilities()
    from app.config import settings

    return {
        "gpu_detected": caps.gpu_detected,
        "gpu_name": caps.gpu_name or "None",
        "cuda_device_count": caps.cuda_device_count,
        "ctranslate2_cuda_supported": caps.ctranslate2_cuda_supported,
        "cuda_available": caps.cuda_available,
        "supported_modes": ["auto", "cpu", "gpu"],
        "recommended_mode": caps.recommended_mode,
        "active_device": caps.active_runtime_device,
        "active_compute_type": caps.active_runtime_compute,
        "detected_device": caps.gpu_name if caps.cuda_available else "CPU (Multi-Core)",
        "transcription_model": f"faster-whisper ({settings.WHISPER_MODEL})",
        "details": caps.details,
    }
