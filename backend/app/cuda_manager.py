import ctypes
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.config import settings

logger = logging.getLogger("ezy_clipper.cuda_manager")

CUDA_MANIFEST_FILENAME = "cuda_manifest.json"

# Process-lifetime list to retain _AddedDllDirectory handles returned by os.add_dll_directory
# On Windows, if the handle is garbage collected, the directory is immediately removed from search.
_ACTIVE_DLL_HANDLES: List[Any] = []

_INFERENCE_READY: bool = False
_LAST_VERIFICATION_RESULT: Optional[Dict[str, Any]] = None
_VERIFY_LOCK = threading.Lock()


def is_cuda_inference_ready() -> bool:
    """Return whether CUDA inference has been verified by real computation and transcription in this environment."""
    global _INFERENCE_READY
    return bool(_INFERENCE_READY)


def set_cuda_inference_ready(val: bool, result_payload: Optional[Dict[str, Any]] = None):
    """Set process-level CUDA inference ready flag."""
    global _INFERENCE_READY, _LAST_VERIFICATION_RESULT
    _INFERENCE_READY = bool(val)
    if result_payload is not None:
        _LAST_VERIFICATION_RESULT = result_payload
    try:
        from app.hardware import invalidate_hardware_cache
        invalidate_hardware_cache()
    except Exception:
        pass


def get_last_verification_result() -> Optional[Dict[str, Any]]:
    """Return a copy of the last verification attempt result, if any."""
    return dict(_LAST_VERIFICATION_RESULT) if _LAST_VERIFICATION_RESULT else None


def invalidate_inference_ready():
    """Invalidate verified readiness state."""
    global _INFERENCE_READY, _LAST_VERIFICATION_RESULT
    _INFERENCE_READY = False
    _LAST_VERIFICATION_RESULT = None
    try:
        from app.hardware import invalidate_hardware_cache
        invalidate_hardware_cache()
    except Exception:
        pass


class CUDAManagerError(Exception):
    """Base exception for CUDA dependency management operations."""
    pass


class InstallationCancelledError(CUDAManagerError):
    """Raised when installation or download is safely cancelled by user request."""
    pass


def sanitize_error_message(err_msg: str) -> str:
    """
    Sanitize error message to prevent leaking local filesystem drive paths,
    usernames, or internal environment details to client API responses.
    """
    if not err_msg:
        return "Unknown error occurred during CUDA setup."
    # Replace Windows drive paths like C:\Users\Username\... or D:\Project\...
    sanitized = re.sub(r'[A-Za-z]:\\[^:\s<>"\',;]+', '[app storage]', str(err_msg))
    # Replace Unix paths like /home/user/...
    sanitized = re.sub(r'/(?:Users|home|tmp|var|usr)/[\w\-./]+', '[app storage]', sanitized)
    return sanitized.strip()


def _emit_progress(
    cb: Optional[Callable[..., None]],
    step: str,
    component: Optional[str],
    downloaded: int,
    total: int,
    pct: Optional[float],
    message: str,
):
    """Safely invoke progress callback with support for 2-arg, 6-arg, or kwargs styles."""
    if not cb:
        return
    import inspect
    try:
        sig = inspect.signature(cb)
        num_params = len(sig.parameters)
        if num_params == 2:
            cb(message, (pct / 100.0) if pct is not None else 0.0)
        elif num_params >= 6:
            cb(step, component, downloaded, total, pct, message)
        else:
            cb(step=step, component=component, downloaded=downloaded, total=total, pct=pct, message=message)
    except Exception:
        try:
            cb(message, (pct / 100.0) if pct is not None else 0.0)
        except Exception:
            pass


@dataclass
class ComponentSpec:
    name: str
    filename: str
    version: str
    required: bool
    min_size_bytes: int
    source_archive_name: str
    source_archive_url: str
    source_archive_sha256: str
    archive_internal_path: str
    component_sha256: Optional[str] = None


# Pinned, official NVIDIA CUDA 12 redistributable archives from developer.download.nvidia.com
OFFICIAL_CUDA_COMPONENTS: Dict[str, ComponentSpec] = {
    "cublas": ComponentSpec(
        name="cublas",
        filename="cublas64_12.dll",
        version="12.6.4.1",
        required=True,
        min_size_bytes=10_000_000,
        source_archive_name="libcublas-windows-x86_64-12.6.4.1-archive.zip",
        source_archive_url="https://developer.download.nvidia.com/compute/cuda/redist/libcublas/windows-x86_64/libcublas-windows-x86_64-12.6.4.1-archive.zip",
        source_archive_sha256="1a87ec80f8c0e5a39badc87010d479930c5b63abd788b3a05bd688a5980a3d07",
        archive_internal_path="bin/cublas64_12.dll",
        component_sha256="01d8172b25d8e2d2cb6a276e76e719f5908c6124f484c8c8ca310fbe7b6634f3",
    ),
    "cublasLt": ComponentSpec(
        name="cublasLt",
        filename="cublasLt64_12.dll",
        version="12.6.4.1",
        required=True,
        min_size_bytes=10_000_000,
        source_archive_name="libcublas-windows-x86_64-12.6.4.1-archive.zip",
        source_archive_url="https://developer.download.nvidia.com/compute/cuda/redist/libcublas/windows-x86_64/libcublas-windows-x86_64-12.6.4.1-archive.zip",
        source_archive_sha256="1a87ec80f8c0e5a39badc87010d479930c5b63abd788b3a05bd688a5980a3d07",
        archive_internal_path="bin/cublasLt64_12.dll",
        component_sha256="0d59d264782cec2782b9ac72483e53c9ba485a9d3a1e19b34071a17b8152102e",
    ),
    "cudart": ComponentSpec(
        name="cudart",
        filename="cudart64_12.dll",
        version="12.6.77",
        required=False,
        min_size_bytes=100_000,
        source_archive_name="cuda_cudart-windows-x86_64-12.6.77-archive.zip",
        source_archive_url="https://developer.download.nvidia.com/compute/cuda/redist/cuda_cudart/windows-x86_64/cuda_cudart-windows-x86_64-12.6.77-archive.zip",
        source_archive_sha256="7a313bc0c93b1a50bb03aa9783a199ae70c3b66e2d8084da65e8254a8577b925",
        archive_internal_path="bin/cudart64_12.dll",
    ),
}


@dataclass
class ComponentStatus:
    name: str
    filename: str
    installed: bool
    path: Optional[str]
    size_bytes: int
    is_valid: bool
    source_type: str  # "persistent_cuda_bin", "site_packages", "system_path", "missing"
    error: Optional[str] = None


@dataclass
class CUDADependencyStatus:
    hardware_detected: bool
    gpu_name: Optional[str]
    cuda_driver_version: Optional[str]
    runtime_dir: str
    manifest_exists: bool
    manifest_version: Optional[str]
    components: Dict[str, ComponentStatus]
    missing_components: List[str]
    corrupted_components: List[str]
    is_complete: bool
    dlls_loadable: bool
    inference_ready: bool  # Strictly False until real forward-pass inference test is executed
    cudnn_existing_location: Optional[str]
    message: str

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        return d


def compute_file_sha256(path: Path) -> str:
    """Compute standard SHA256 checksum of a file in 64KB blocks."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest().lower()


def find_existing_cudnn() -> Optional[Path]:
    """
    Check if cudnn64_9.dll is already provided by CTranslate2 in site-packages
    or in system locations. Avoids redundant download of cuDNN.
    """
    try:
        import ctranslate2

        pkg_dir = Path(ctranslate2.__file__).resolve().parent
        cand = pkg_dir / "cudnn64_9.dll"
        if cand.is_file() and cand.stat().st_size > 0:
            return cand
    except Exception:
        pass

    # Check system PATH
    sys_cand = shutil.which("cudnn64_9.dll")
    if sys_cand:
        p = Path(sys_cand)
        if p.is_file() and p.stat().st_size > 0:
            return p

    return None


def register_cuda_dll_directory(cuda_dir: Optional[Path] = None) -> bool:
    """
    Process-local registration for the persistent CUDA runtime directory using os.add_dll_directory().
    Retains directory handles in module-level _ACTIVE_DLL_HANDLES so Windows DLL resolution
    persists across the entire life of the FastAPI backend without global PATH tampering.
    """
    global _ACTIVE_DLL_HANDLES

    target_dir = Path(cuda_dir or settings.CUDA_BIN_DIR).resolve()
    if not target_dir.is_dir():
        return False

    target_str = str(target_dir).lower()

    # Avoid duplicate registrations
    for handle in _ACTIVE_DLL_HANDLES:
        path_prop = getattr(handle, "_clipper_path", None)
        if path_prop and str(path_prop).lower() == target_str:
            return True

    if os.name == "nt":
        # 1. Process-local SetDllDirectoryW allows CTranslate2 C++ runtime to resolve cublas64_12.dll and its sibling dependencies
        try:
            import ctypes
            ctypes.windll.kernel32.SetDllDirectoryW(str(target_dir))
        except Exception:
            pass

        # 2. Process-local PATH prepend guarantees Win32 loaders inspect persistent directory
        target_str_raw = str(target_dir)
        curr_path = os.environ.get("PATH", "")
        if target_str_raw.lower() not in curr_path.lower().split(os.pathsep):
            os.environ["PATH"] = target_str_raw + os.pathsep + curr_path

        # 3. Python process-level add_dll_directory with handle preservation
        if hasattr(os, "add_dll_directory"):
            try:
                handle = os.add_dll_directory(str(target_dir))
                try:
                    handle._clipper_path = target_dir
                except AttributeError:
                    pass
                _ACTIVE_DLL_HANDLES.append(handle)
                logger.info("Registered CUDA runtime directory in process loader: %s", target_dir)
                return True
            except (OSError, ValueError) as exc:
                logger.warning("Failed registering DLL directory %s: %s", target_dir, exc)
                return False

    return False


def get_active_dll_directory_handles() -> List[Any]:
    """Return currently active registered DLL directory handles (for inspection/testing)."""
    return list(_ACTIVE_DLL_HANDLES)


def clear_active_dll_directory_handles_for_test():
    """Testing helper to reset process DLL directory registrations."""
    global _ACTIVE_DLL_HANDLES
    for h in _ACTIVE_DLL_HANDLES:
        if hasattr(h, "close"):
            try:
                h.close()
            except Exception:
                pass
    _ACTIVE_DLL_HANDLES = []


def load_cuda_manifest(cuda_dir: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """Load and parse the local cuda_manifest.json if present."""
    target_dir = Path(cuda_dir or settings.CUDA_BIN_DIR).resolve()
    manifest_path = target_dir / CUDA_MANIFEST_FILENAME
    if manifest_path.is_file():
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and "components" in data:
                return data
        except Exception as exc:
            logger.warning("Failed reading CUDA manifest %s: %s", manifest_path, exc)
    return None


def write_cuda_manifest(
    cuda_dir: Path,
    components_info: Dict[str, Dict[str, Any]],
    cuda_version: str = "12.6",
) -> Path:
    """Atomically write updated manifest recording component versions and hashes."""
    cuda_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = cuda_dir / CUDA_MANIFEST_FILENAME
    manifest_data = {
        "manifest_version": "1.0",
        "cuda_version": cuda_version,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "source": "NVIDIA Official CUDA Redistributables",
        "components": components_info,
    }
    tmp_path = manifest_path.with_suffix(".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(manifest_data, f, indent=2)
    os.replace(tmp_path, manifest_path)
    return manifest_path


def check_cuda_dependencies(
    cuda_dir: Optional[Path] = None,
    verify_load: bool = False,
) -> CUDADependencyStatus:
    """
    Perform a read-only audit of required CUDA dependencies.
    NEVER triggers downloads or modifies disk files.
    """
    target_dir = Path(cuda_dir or settings.CUDA_BIN_DIR).resolve()

    # 1. Hardware probe
    from app.hardware import detect_system_gpu_name

    gpu_name = detect_system_gpu_name()
    hardware_detected = bool(gpu_name and ("nvidia" in gpu_name.lower() or "geforce" in gpu_name.lower() or "rtx" in gpu_name.lower() or "gtx" in gpu_name.lower()))

    # 2. Manifest check
    manifest = load_cuda_manifest(target_dir)
    manifest_exists = manifest is not None
    manifest_version = manifest.get("cuda_version") if manifest else None
    manifest_comps = manifest.get("components", {}) if manifest else {}
    unsupported_version_msg: Optional[str] = None

    if manifest_exists and manifest_version:
        # Require CUDA 12.x for CTranslate2 4.8.2
        if not str(manifest_version).startswith("12."):
            unsupported_version_msg = f"Unsupported CUDA version '{manifest_version}' in manifest. CUDA 12.x is required."

    # 3. Check existing cuDNN in ctranslate2
    existing_cudnn = find_existing_cudnn()
    cudnn_loc_str = str(existing_cudnn) if existing_cudnn else None

    components_status: Dict[str, ComponentStatus] = {}
    missing_required: List[str] = []
    corrupted_comps: List[str] = []

    # Verify each spec
    for comp_key, spec in OFFICIAL_CUDA_COMPONENTS.items():
        comp_file = target_dir / spec.filename
        installed = False
        is_valid = False
        size_bytes = 0
        error_msg = None
        source_type = "missing"
        actual_path: Optional[str] = None

        if comp_file.is_file():
            installed = True
            size_bytes = comp_file.stat().st_size
            actual_path = str(comp_file)
            source_type = "persistent_cuda_bin"

            if unsupported_version_msg:
                is_valid = False
                error_msg = unsupported_version_msg
                corrupted_comps.append(comp_key)
            elif size_bytes < spec.min_size_bytes:
                is_valid = False
                error_msg = f"File size ({size_bytes} bytes) is below minimum threshold ({spec.min_size_bytes} bytes)."
                corrupted_comps.append(comp_key)
            elif manifest_exists and spec.filename not in manifest_comps:
                is_valid = False
                error_msg = f"Missing manifest entry for '{spec.filename}' in {CUDA_MANIFEST_FILENAME}."
                corrupted_comps.append(comp_key)
            elif manifest_comps.get(spec.filename, {}).get("corrupt"):
                is_valid = False
                error_msg = "Manifest marks component as invalid or corrupted."
                corrupted_comps.append(comp_key)
            elif spec.component_sha256 and manifest_comps.get(spec.filename, {}).get("sha256") and manifest_comps[spec.filename]["sha256"] != spec.component_sha256:
                is_valid = False
                error_msg = f"Component hash mismatch for '{spec.filename}' in manifest."
                corrupted_comps.append(comp_key)
            else:
                is_valid = True
        else:
            if spec.required:
                missing_required.append(comp_key)

        components_status[comp_key] = ComponentStatus(
            name=spec.name,
            filename=spec.filename,
            installed=installed,
            path=actual_path,
            size_bytes=size_bytes,
            is_valid=is_valid,
            source_type=source_type,
            error=error_msg,
        )

    # Add cuDNN status
    if existing_cudnn:
        components_status["cudnn"] = ComponentStatus(
            name="cudnn",
            filename="cudnn64_9.dll",
            installed=True,
            path=cudnn_loc_str,
            size_bytes=existing_cudnn.stat().st_size,
            is_valid=True,
            source_type="site_packages",
            error=None,
        )
    else:
        components_status["cudnn"] = ComponentStatus(
            name="cudnn",
            filename="cudnn64_9.dll",
            installed=False,
            path=None,
            size_bytes=0,
            is_valid=False,
            source_type="missing",
            error="cuDNN 9 library not found in CTranslate2 package or system PATH.",
        )
        missing_required.append("cudnn")

    is_complete = (len(missing_required) == 0) and (len(corrupted_comps) == 0) and (unsupported_version_msg is None)

    # 4. Optional DLL loading verification
    dlls_loadable = False
    if is_complete and (verify_load or target_dir.is_dir()):
        register_cuda_dll_directory(target_dir)
        if os.name == "nt":
            # Attempt to load cublas64_12.dll safely
            cublas_file = target_dir / "cublas64_12.dll"
            h = None
            if cublas_file.is_file():
                try:
                    # 0x00000008 = LOAD_WITH_ALTERED_SEARCH_PATH resolves cublasLt64_12.dll in the same directory
                    h = ctypes.windll.kernel32.LoadLibraryExW(str(cublas_file), 0, 0x00000008)
                except Exception:
                    pass
            if not h:
                try:
                    h = ctypes.windll.kernel32.LoadLibraryW("cublas64_12.dll")
                except Exception:
                    pass
            if h:
                dlls_loadable = True
                try:
                    ctypes.windll.kernel32.FreeLibrary(h)
                except Exception:
                    pass

    # Honest readiness state: inference_ready is True ONLY after real CUDA execution passes
    inference_ready = is_cuda_inference_ready() if is_complete else False

    # Status explanation message
    if unsupported_version_msg:
        msg = unsupported_version_msg
    elif not hardware_detected:
        msg = "No compatible NVIDIA CUDA GPU detected."
    elif is_complete and dlls_loadable and inference_ready:
        msg = f"NVIDIA GPU detected ({gpu_name}) with verified CUDA 12 runtime and proven inference acceleration in {target_dir}."
    elif is_complete and dlls_loadable:
        msg = f"NVIDIA GPU detected ({gpu_name}) with verified CUDA 12 runtime DLLs in {target_dir}. GPU inference verification required."
    elif is_complete:
        msg = f"CUDA 12 runtime files present in {target_dir}, but dynamic library loading failed."
    else:
        missing_str = ", ".join(missing_required + corrupted_comps)
        msg = f"NVIDIA GPU detected ({gpu_name}), but required CUDA 12 runtime libraries are missing: {missing_str}."

    return CUDADependencyStatus(
        hardware_detected=hardware_detected,
        gpu_name=gpu_name,
        cuda_driver_version=None,
        runtime_dir=str(target_dir),
        manifest_exists=manifest_exists,
        manifest_version=manifest_version,
        components=components_status,
        missing_components=missing_required,
        corrupted_components=corrupted_comps,
        is_complete=is_complete,
        dlls_loadable=dlls_loadable,
        inference_ready=inference_ready,
        cudnn_existing_location=cudnn_loc_str,
        message=msg,
    )


def install_cuda_components(
    cuda_dir: Optional[Path] = None,
    download_func: Optional[Callable[[str, Path, Optional[Callable[[int, int], None]]], None]] = None,
    progress_callback: Optional[Callable[..., None]] = None,
    cancel_event: Optional[threading.Event] = None,
    force: bool = False,
    include_optional: bool = False,
) -> Dict[str, Any]:
    """
    Safely download and install missing or corrupted CUDA 12 runtime libraries from official NVIDIA sources.

    - Verifies current state before downloading anything.
    - Zero downloads if components already pass validation.
    - Selective repair: downloads only the archives containing missing required components.
    - Atomic file replacement: downloaded to temporary staging, verified via SHA256 before installation.
    - Checks cancel_event cooperatively to allow safe cancellation.
    - Rejects path traversal and zip slip attacks during extraction.
    - Preserves working files on any error.
    """
    target_dir = Path(cuda_dir or settings.CUDA_BIN_DIR).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    if cancel_event and cancel_event.is_set():
        raise InstallationCancelledError("CUDA installation was cancelled by user request.")

    # 1. Audit current files
    status = check_cuda_dependencies(target_dir, verify_load=False)
    if status.is_complete and not force:
        logger.info("All required CUDA components are already valid in %s; zero downloads required.", target_dir)
        return {
            "success": True,
            "downloaded_count": 0,
            "repaired_components": [],
            "message": "All required CUDA components are already present and verified. Zero downloads required.",
            "status": status.to_dict(),
        }

    # Determine which components need repair
    components_to_repair: List[ComponentSpec] = []
    for comp_key, spec in OFFICIAL_CUDA_COMPONENTS.items():
        if not include_optional and not spec.required:
            continue
        comp_stat = status.components.get(comp_key)
        if force or not comp_stat or not comp_stat.is_valid:
            components_to_repair.append(spec)

    if not components_to_repair:
        return {
            "success": True,
            "downloaded_count": 0,
            "repaired_components": [],
            "message": "All components verified.",
            "status": status.to_dict(),
        }

    # 2. Check disk space before downloading (require at least 1 GB free)
    try:
        drive_stat = shutil.disk_usage(target_dir)
        free_bytes = drive_stat.free
        if free_bytes < 1024 * 1024 * 1024:
            raise RuntimeError(
                f"Insufficient disk space on {target_dir.drive or target_dir}: "
                f"{free_bytes / (1024*1024):.1f} MB free, requires at least 1000 MB."
            )
    except Exception as exc:
        if "Insufficient disk space" in str(exc):
            raise
        logger.debug("Disk usage check note: %s", exc)

    # Group required components by source archive so we never download the same archive twice
    archives_needed: Dict[str, List[ComponentSpec]] = {}
    for comp in components_to_repair:
        archives_needed.setdefault(comp.source_archive_name, []).append(comp)

    staging_parent = target_dir / ".staging"
    staging_parent.mkdir(parents=True, exist_ok=True)
    temp_staging_dir = Path(tempfile.mkdtemp(prefix="ezy_clipper_cuda_staging_", dir=str(staging_parent)))
    repaired_names: List[str] = []

    try:
        for archive_name, comp_list in archives_needed.items():
            if cancel_event and cancel_event.is_set():
                raise InstallationCancelledError("CUDA installation was cancelled by user request.")

            rep_spec = comp_list[0]
            archive_url = rep_spec.source_archive_url
            expected_sha = rep_spec.source_archive_sha256

            temp_download_file = temp_staging_dir / archive_name

            _emit_progress(
                progress_callback,
                step="downloading",
                component=archive_name,
                downloaded=0,
                total=0,
                pct=None,
                message=f"Downloading official NVIDIA package: {archive_name}",
            )

            # Download archive safely
            if download_func:
                download_func(archive_url, temp_download_file, None)
            else:
                _download_file_with_retry(
                    archive_url,
                    temp_download_file,
                    progress_cb=progress_callback,
                    cancel_event=cancel_event,
                    archive_name=archive_name,
                )

            if cancel_event and cancel_event.is_set():
                raise InstallationCancelledError("CUDA installation was cancelled by user request.")

            # Verify archive SHA256 integrity
            _emit_progress(
                progress_callback,
                step="verifying",
                component=archive_name,
                downloaded=temp_download_file.stat().st_size if temp_download_file.is_file() else 0,
                total=temp_download_file.stat().st_size if temp_download_file.is_file() else 0,
                pct=None,
                message=f"Verifying SHA-256 integrity of {archive_name}",
            )

            actual_sha = compute_file_sha256(temp_download_file)
            if actual_sha != expected_sha:
                raise ValueError(
                    f"Integrity verification failed for {archive_name}: "
                    f"expected SHA256 {expected_sha}, got {actual_sha}."
                )

            if cancel_event and cancel_event.is_set():
                raise InstallationCancelledError("CUDA installation was cancelled by user request.")

            # Extract specific required components only
            _emit_progress(
                progress_callback,
                step="installing",
                component=archive_name,
                downloaded=0,
                total=len(comp_list),
                pct=None,
                message=f"Extracting components from {archive_name}",
            )

            import zipfile

            with zipfile.ZipFile(temp_download_file, "r") as zf:
                archive_members = {p.replace("\\", "/"): p for p in zf.namelist()}

                for comp in comp_list:
                    if cancel_event and cancel_event.is_set():
                        raise InstallationCancelledError("CUDA installation was cancelled by user request.")

                    # Ensure target component filename is strictly a clean basename
                    if Path(comp.filename).name != comp.filename:
                        raise ValueError(f"Security error: Invalid component filename '{comp.filename}'.")

                    # Match internal archive path (e.g. "bin/cublas64_12.dll" or "*/bin/cublas64_12.dll")
                    match_member = None
                    for member_norm, orig_name in archive_members.items():
                        if member_norm.endswith(comp.archive_internal_path) or member_norm.endswith("/" + comp.filename) or member_norm == comp.filename:
                            # Verify against path traversal attacks (Zip Slip)
                            if (
                                ".." in member_norm.split("/")
                                or member_norm.startswith("/")
                                or member_norm.startswith("\\")
                                or ":" in member_norm
                            ):
                                raise ValueError(f"Security error: Archive member '{orig_name}' contains illegal path traversal.")
                            match_member = orig_name
                            break

                    if not match_member:
                        raise FileNotFoundError(
                            f"Required binary {comp.filename} not found in official NVIDIA archive {archive_name}."
                        )

                    # Extract to temporary staging file first
                    target_final_path = target_dir / comp.filename
                    target_temp_path = temp_staging_dir / f"extracted_{comp.filename}"

                    _emit_progress(
                        progress_callback,
                        step="installing",
                        component=comp.name,
                        downloaded=0,
                        total=1,
                        pct=None,
                        message=f"Extracting {comp.filename} to local runtime staging",
                    )

                    with zf.open(match_member) as source_f, open(target_temp_path, "wb") as dest_f:
                        shutil.copyfileobj(source_f, dest_f)

                    # Validate extracted size
                    extracted_size = target_temp_path.stat().st_size
                    if extracted_size < comp.min_size_bytes:
                        raise ValueError(
                            f"Extracted binary {comp.filename} is suspiciously small ({extracted_size} bytes)."
                        )

                    # Validate component-level SHA-256 if specified (enforced on official source archives)
                    if comp.component_sha256 and expected_sha == comp.source_archive_sha256:
                        actual_comp_sha = compute_file_sha256(target_temp_path)
                        if actual_comp_sha.lower() != comp.component_sha256.lower():
                            raise ValueError(
                                f"Integrity verification failed for extracted binary {comp.filename}: "
                                f"expected SHA256 {comp.component_sha256}, got {actual_comp_sha}."
                            )

                    # Atomically move into target directory
                    try:
                        os.replace(target_temp_path, target_final_path)
                    except OSError:
                        shutil.move(str(target_temp_path), str(target_final_path))
                    repaired_names.append(comp.name)
                    logger.info("Successfully installed %s to %s (%d bytes)", comp.filename, target_final_path, extracted_size)

        # 3. Write / update manifest
        manifest_data = load_cuda_manifest(target_dir) or {"components": {}}
        existing_comps = manifest_data.get("components", {})

        for name in repaired_names:
            spec = OFFICIAL_CUDA_COMPONENTS[name]
            fpath = target_dir / spec.filename
            existing_comps[spec.filename] = {
                "name": spec.name,
                "version": spec.version,
                "sha256": compute_file_sha256(fpath),
                "size_bytes": fpath.stat().st_size,
                "installed_at": datetime.now(timezone.utc).isoformat(),
                "verified": True,
            }

        write_cuda_manifest(target_dir, existing_comps)

        # Register DLL directory in running process
        register_cuda_dll_directory(target_dir)

        # Final audit after installation
        final_status = check_cuda_dependencies(target_dir, verify_load=True)
        return {
            "success": True,
            "downloaded_count": len(archives_needed),
            "repaired_components": repaired_names,
            "message": f"Successfully installed {len(repaired_names)} CUDA component(s) into {target_dir}.",
            "status": final_status.to_dict(),
        }

    finally:
        # Safe cleanup of temporary download and extraction artifacts
        shutil.rmtree(temp_staging_dir, ignore_errors=True)
        try:
            if staging_parent.exists() and not any(staging_parent.iterdir()):
                staging_parent.rmdir()
        except Exception:
            pass


def _download_file_with_retry(
    url: str,
    destination: Path,
    progress_cb: Optional[Callable[..., None]] = None,
    cancel_event: Optional[threading.Event] = None,
    archive_name: str = "",
    max_retries: int = 3,
):
    """Download file from official URL with retry, timeout, cancellation support, and temporary file buffer."""
    temp_dst = destination.with_suffix(".download.tmp")
    headers = {"User-Agent": "Ezy-Clipper-CUDAManager/1.0 (Windows x64)"}

    last_err = None
    for attempt in range(1, max_retries + 1):
        if cancel_event and cancel_event.is_set():
            if temp_dst.exists():
                try:
                    temp_dst.unlink()
                except Exception:
                    pass
            raise InstallationCancelledError("CUDA download was cancelled by user request.")

        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as resp, open(temp_dst, "wb") as out_f:
                total_len = resp.headers.get("Content-Length")
                total_bytes = int(total_len) if total_len and total_len.isdigit() else 0
                downloaded = 0
                chunk_size = 512 * 1024  # 512 KB chunks

                while chunk := resp.read(chunk_size):
                    if cancel_event and cancel_event.is_set():
                        raise InstallationCancelledError("CUDA download was cancelled by user request.")

                    out_f.write(chunk)
                    downloaded += len(chunk)
                    pct = round((downloaded / total_bytes) * 100, 1) if total_bytes > 0 else None

                    _emit_progress(
                        progress_cb,
                        step="downloading",
                        component=archive_name or destination.name,
                        downloaded=downloaded,
                        total=total_bytes,
                        pct=pct,
                        message=(
                            f"Downloading {archive_name or destination.name} "
                            f"({downloaded // (1024*1024)}MB / {total_bytes // (1024*1024)}MB)"
                            if total_bytes > 0
                            else f"Downloading {archive_name or destination.name} ({downloaded // (1024*1024)}MB)"
                        ),
                    )

            # Atomically move finished download
            os.replace(temp_dst, destination)
            return
        except InstallationCancelledError:
            if temp_dst.exists():
                try:
                    temp_dst.unlink()
                except Exception:
                    pass
            raise
        except Exception as exc:
            last_err = exc
            logger.warning("Download attempt %d failed for %s: %s", attempt, url, exc)
            if temp_dst.exists():
                try:
                    temp_dst.unlink()
                except Exception:
                    pass

    raise RuntimeError(f"Failed downloading {url} after {max_retries} attempts: {last_err}")


class CUDAInstallationCoordinator:
    """
    Coordinates process-wide CUDA dependency setup.
    Guarantees single-flight execution, structured status reporting,
    graceful cancellation, and test isolation.
    """

    def __init__(self, cuda_dir: Optional[Path] = None):
        self.cuda_dir = cuda_dir
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._cancel_event = threading.Event()
        self._status: str = "not_installed"  # not_installed, checking, downloading, verifying, installing, completed, failed, cancelled
        self._current_step: str = "idle"
        self._current_component: Optional[str] = None
        self._bytes_downloaded: int = 0
        self._total_bytes: int = 0
        self._progress_percent: Optional[float] = None
        self._error: Optional[str] = None
        self._started_at: Optional[str] = None
        self._completed_at: Optional[str] = None
        self._repaired_components: List[str] = []
        self._message: str = "CUDA acceleration is not installed."

    def reset_for_test(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                self._cancel_event.set()
                self._thread.join(timeout=2.0)
            self._cancel_event.clear()
            self._status = "not_installed"
            self._current_step = "idle"
            self._current_component = None
            self._bytes_downloaded = 0
            self._total_bytes = 0
            self._progress_percent = None
            self._error = None
            self._started_at = None
            self._completed_at = None
            self._repaired_components = []
            self._message = "CUDA acceleration is not installed."

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            # If idle or not running, sync status with actual filesystem state
            if self._status in ("not_installed", "idle"):
                dep_stat = check_cuda_dependencies(self.cuda_dir)
                if dep_stat.is_complete:
                    self._status = "completed"
                    self._message = "CUDA 12 runtime components are verified and installed."
                else:
                    self._status = "not_installed"
                    self._message = dep_stat.message

            is_running = self._status in ("checking", "downloading", "verifying", "installing")
            return {
                "status": self._status,
                "is_running": is_running,
                "progress": {
                    "current_step": self._current_step,
                    "current_component": self._current_component,
                    "bytes_downloaded": self._bytes_downloaded,
                    "total_bytes": self._total_bytes,
                    "progress_percent": self._progress_percent,
                    "message": self._message,
                },
                "error": self._error,
                "started_at": self._started_at,
                "completed_at": self._completed_at,
                "repaired_components": list(self._repaired_components),
                "message": self._message,
            }

    def start_installation(
        self,
        force: bool = False,
        download_func: Optional[Callable[[str, Path, Optional[Callable[[int, int], None]]], None]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            if self._status in ("checking", "downloading", "verifying", "installing"):
                return {
                    "started": False,
                    "already_running": True,
                    "status": self._status,
                    "message": f"Installation is already running ({self._status}).",
                }

            self._cancel_event.clear()
            self._status = "checking"
            self._current_step = "checking"
            self._current_component = None
            self._bytes_downloaded = 0
            self._total_bytes = 0
            self._progress_percent = None
            self._error = None
            self._started_at = datetime.now(timezone.utc).isoformat()
            self._completed_at = None
            self._repaired_components = []
            self._message = "Checking existing CUDA dependencies..."

            self._thread = threading.Thread(
                target=self._worker,
                args=(force, download_func),
                daemon=True,
                name="EzyClipperCUDAInstallWorker",
            )
            self._thread.start()

            return {
                "started": True,
                "already_running": False,
                "status": self._status,
                "message": "CUDA dependency installation started.",
            }

    def cancel_installation(self) -> Dict[str, Any]:
        with self._lock:
            if self._status not in ("checking", "downloading", "verifying", "installing"):
                return {
                    "success": False,
                    "status": self._status,
                    "message": f"No active installation to cancel (current status: {self._status}).",
                }
            self._cancel_event.set()
            self._message = "Cancelling installation and safely cleaning temporary files..."
            return {
                "success": True,
                "status": "cancelling",
                "message": "Cancellation requested.",
            }

    def _worker(self, force: bool, download_func: Optional[Callable] = None):
        try:
            def _cb(step: str, component: Optional[str], downloaded: int, total: int, pct: Optional[float], message: str):
                with self._lock:
                    if step in ("checking", "downloading", "verifying", "installing"):
                        self._status = step
                    self._current_step = step
                    self._current_component = component
                    self._bytes_downloaded = downloaded
                    self._total_bytes = total
                    self._progress_percent = pct
                    self._message = message

            res = install_cuda_components(
                cuda_dir=self.cuda_dir,
                download_func=download_func,
                progress_callback=_cb,
                cancel_event=self._cancel_event,
                force=force,
            )

            with self._lock:
                self._status = "completed"
                self._current_step = "done"
                self._completed_at = datetime.now(timezone.utc).isoformat()
                self._repaired_components = res.get("repaired_components", [])
                self._progress_percent = 100.0 if res.get("downloaded_count", 0) > 0 else None
                self._message = res.get("message", "CUDA dependencies successfully verified and installed.")

        except InstallationCancelledError:
            with self._lock:
                self._status = "cancelled"
                self._current_step = "cancelled"
                self._completed_at = datetime.now(timezone.utc).isoformat()
                self._message = "Installation was cancelled by user request. Temporary files were cleaned up."

        except Exception as exc:
            logger.error("CUDA installation failed: %s", exc, exc_info=True)
            with self._lock:
                self._status = "failed"
                self._current_step = "failed"
                self._completed_at = datetime.now(timezone.utc).isoformat()
                self._error = sanitize_error_message(str(exc))
                self._message = f"CUDA installation failed: {self._error}"


cuda_installer = CUDAInstallationCoordinator()


def get_gpu_vram_free_mb() -> Optional[int]:
    """Query available free VRAM on discrete NVIDIA GPU using nvidia-smi."""
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return None
    try:
        cmd = [nvidia_smi, "--query-gpu=memory.free", "--format=csv,noheader,nounits"]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=3, check=False)
        if res.returncode == 0 and res.stdout.strip():
            val = res.stdout.strip().splitlines()[0].strip()
            return int(float(val))
    except Exception:
        pass
    return None


def verify_cuda_inference(
    cuda_dir: Optional[Path] = None,
    fixture_path: Optional[Path] = None,
    timeout_seconds: float = 60.0,
) -> Dict[str, Any]:
    """
    Run an explicit, honest, multi-stage verification proving actual CUDA execution.
    - Check active transcription jobs to prevent interference.
    - Register CUDA DLL directory and verify dynamic loading.
    - Run genuine CTranslate2 CUDA allocation and kernel execution.
    - Run genuine faster-whisper transcription on a sample fixture using cached model on CUDA (float16).
    - Sets _INFERENCE_READY = True ONLY when both pass.
    """
    global _INFERENCE_READY, _LAST_VERIFICATION_RESULT

    # 1. Concurrency: serialize verification
    acquired = _VERIFY_LOCK.acquire(blocking=False)
    if not acquired:
        return {
            "success": False,
            "inference_ready": is_cuda_inference_ready(),
            "device": "cuda",
            "compute_type": None,
            "elapsed_seconds": None,
            "transcribed_sample": None,
            "synthetic_compute_passed": False,
            "whisper_gpu_transcription_passed": False,
            "vram_free_mb": None,
            "error": "A CUDA verification task is already in progress. Please wait for it to complete.",
            "message": "Verification is already in progress.",
        }

    try:
        target_dir = Path(cuda_dir or settings.CUDA_BIN_DIR).resolve()

        # 2. Prevent interference with active transcription jobs
        try:
            from app.storage import count_active_jobs
            if count_active_jobs() > 0:
                return {
                    "success": False,
                    "inference_ready": False,
                    "device": "cuda",
                    "compute_type": None,
                    "elapsed_seconds": None,
                    "transcribed_sample": None,
                    "synthetic_compute_passed": False,
                    "whisper_gpu_transcription_passed": False,
                    "vram_free_mb": None,
                    "error": "Cannot perform GPU verification while video transcription jobs are active. Please wait for current jobs to complete.",
                    "message": "Active jobs are currently running.",
                }
        except Exception as exc:
            logger.debug("Active job check note: %s", exc)

        # 3. Check runtime files and register DLL directory
        dep_status = check_cuda_dependencies(target_dir, verify_load=True)
        if not dep_status.is_complete or not dep_status.dlls_loadable:
            _INFERENCE_READY = False
            missing_names = ", ".join(dep_status.missing_components + dep_status.corrupted_components)
            return {
                "success": False,
                "inference_ready": False,
                "device": "cuda",
                "compute_type": None,
                "elapsed_seconds": None,
                "transcribed_sample": None,
                "synthetic_compute_passed": False,
                "whisper_gpu_transcription_passed": False,
                "vram_free_mb": None,
                "error": f"Required CUDA runtime libraries are missing or not loadable ({missing_names}). Please install dependencies first.",
                "message": "CUDA dependencies not installed.",
            }

        register_cuda_dll_directory(target_dir)

        # Check VRAM
        vram_free = get_gpu_vram_free_mb()
        if vram_free is not None and vram_free < 500:
            return {
                "success": False,
                "inference_ready": False,
                "device": "cuda",
                "compute_type": None,
                "elapsed_seconds": None,
                "transcribed_sample": None,
                "synthetic_compute_passed": False,
                "whisper_gpu_transcription_passed": False,
                "vram_free_mb": vram_free,
                "error": f"Insufficient GPU VRAM available ({vram_free} MB free). Whisper requires at least 500 MB free VRAM.",
                "message": "Insufficient VRAM.",
            }

        # 4. Stage 1: Synthetic CTranslate2 CUDA allocation and transfer
        synthetic_passed = False
        try:
            import ctranslate2
            import numpy as np

            test_arr = np.array([[1.0, 2.0], [3.0, 4.0]], dtype=np.float32)
            storage_cpu = ctranslate2.StorageView.from_array(test_arr)
            storage_cuda = storage_cpu.to_device(ctranslate2.Device.cuda)
            if str(storage_cuda.device).lower() != "cuda":
                raise RuntimeError(f"StorageView reported device '{storage_cuda.device}', expected 'cuda'.")
            synthetic_passed = True
        except Exception as exc:
            _INFERENCE_READY = False
            err_msg = sanitize_error_message(str(exc))
            return {
                "success": False,
                "inference_ready": False,
                "device": "cuda",
                "compute_type": None,
                "elapsed_seconds": None,
                "transcribed_sample": None,
                "synthetic_compute_passed": False,
                "whisper_gpu_transcription_passed": False,
                "vram_free_mb": vram_free,
                "error": f"CTranslate2 CUDA kernel test failed: {err_msg}",
                "message": "Synthetic GPU test failed.",
            }

        # 5. Stage 2: Genuine faster-whisper GPU transcription
        whisper_passed = False
        t_elapsed = 0.0
        sample_text = ""
        temp_dir_to_clean: Optional[Path] = None

        try:
            # Ensure model weights exist locally
            if not settings.WHISPER_MODELS_DIR.exists():
                raise FileNotFoundError("Whisper model directory not found in local storage.")
            cached_models = list(settings.WHISPER_MODELS_DIR.glob(f"*{settings.WHISPER_MODEL}*"))
            if not cached_models:
                raise FileNotFoundError(f"Whisper model '{settings.WHISPER_MODEL}' is not cached locally. Run an initial CPU transcription first.")

            # Resolve test fixture
            from app.config import PROJECT_ROOT
            resolved_fixture: Optional[Path] = None
            if fixture_path and Path(fixture_path).is_file():
                resolved_fixture = Path(fixture_path).resolve()
            elif (PROJECT_ROOT / "speech_15s.wav").is_file():
                resolved_fixture = (PROJECT_ROOT / "speech_15s.wav").resolve()
            elif (PROJECT_ROOT / "speech_15s.mp4").is_file():
                resolved_fixture = (PROJECT_ROOT / "speech_15s.mp4").resolve()
            elif Path("speech_15s.wav").is_file():
                resolved_fixture = Path("speech_15s.wav").resolve()

            if not resolved_fixture:
                # Generate a temporary 1-second 16kHz sine wave WAV fixture
                import math, struct, wave
                temp_dir_to_clean = Path(tempfile.mkdtemp(prefix="ezy_clipper_cuda_verify_"))
                resolved_fixture = temp_dir_to_clean / "verify_sample.wav"
                with wave.open(str(resolved_fixture), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(16000)
                    for i in range(16000):
                        sample = int(math.sin(2 * math.pi * 440 * (i / 16000)) * 16384)
                        wf.writeframes(struct.pack("<h", sample))

            # Initialize WhisperModel strictly on CUDA with float16
            from faster_whisper import WhisperModel
            import app.transcription  # ensures av.open compatibility shim is active

            # Select compute type
            supported = ctranslate2.get_supported_compute_types("cuda")
            selected_compute = "float16" if "float16" in supported else "int8_float16"

            t0 = time.monotonic()
            gpu_model = WhisperModel(
                model_size_or_path=settings.WHISPER_MODEL,
                device="cuda",
                compute_type=selected_compute,
                download_root=str(settings.WHISPER_MODELS_DIR),
                local_files_only=True,
            )

            # Strictly verify underlying CTranslate2 model device
            actual_device = str(getattr(gpu_model.model, "device", "")).lower()
            if actual_device != "cuda":
                raise RuntimeError(f"WhisperModel allocated on unexpected device '{actual_device}', not cuda.")

            segments_gen, info = gpu_model.transcribe(
                str(resolved_fixture),
                beam_size=1,
                word_timestamps=False,
            )
            segs = list(segments_gen)
            t_elapsed = time.monotonic() - t0
            sample_text = " ".join(s.text.strip() for s in segs if s.text.strip()) or "(Audio processed without spoken text)"
            whisper_passed = True

        except Exception as exc:
            _INFERENCE_READY = False
            err_msg = sanitize_error_message(str(exc))
            logger.error("GPU transcription verification failed: %s", exc, exc_info=True)
            return {
                "success": False,
                "inference_ready": False,
                "device": "cuda",
                "compute_type": None,
                "elapsed_seconds": None,
                "transcribed_sample": None,
                "synthetic_compute_passed": synthetic_passed,
                "whisper_gpu_transcription_passed": False,
                "vram_free_mb": vram_free,
                "error": f"GPU transcription failed: {err_msg}",
                "message": "Whisper GPU inference verification failed.",
            }
        finally:
            if temp_dir_to_clean and temp_dir_to_clean.exists():
                shutil.rmtree(temp_dir_to_clean, ignore_errors=True)

        # 6. Both passed! Mark inference ready
        _INFERENCE_READY = True
        try:
            from app.hardware import probe_hardware_capabilities
            probe_hardware_capabilities(force_refresh=True)
        except Exception:
            pass

        result = {
            "success": True,
            "inference_ready": True,
            "device": "cuda",
            "compute_type": selected_compute,
            "elapsed_seconds": round(t_elapsed, 2),
            "transcribed_sample": sample_text[:120],
            "synthetic_compute_passed": True,
            "whisper_gpu_transcription_passed": True,
            "vram_free_mb": vram_free,
            "error": None,
            "message": f"Verified genuine CUDA execution in {t_elapsed:.2f}s ({selected_compute}). GPU acceleration is ready.",
        }
        _LAST_VERIFICATION_RESULT = result
        return result

    finally:
        _VERIFY_LOCK.release()
