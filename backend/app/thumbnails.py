import json
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

from app.cancellation import run_cancellable_subprocess
from app.config import settings

logger = logging.getLogger("ezy_clipper.thumbnails")


def is_frame_black(image_path: Path) -> bool:
    """
    Check whether an extracted image frame is mostly black/blank using FFmpeg's blackdetect filter.
    Returns True if black, False otherwise.
    """
    if not image_path.exists() or image_path.stat().st_size == 0:
        return True

    # A very tiny JPEG (< 4KB) for a 720p/360p frame is almost certainly solid black or empty
    if image_path.stat().st_size < 3500:
        return True

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return False

    cmd = [
        ffmpeg_bin,
        "-y",
        "-i", str(image_path.resolve()),
        "-vf", "blackdetect=d=0:pix_th=0.15",
        "-f", "null",
        "-",
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5, check=False)
        if "black_start:0" in res.stderr:
            return True
    except Exception as exc:
        logger.debug("blackdetect check error: %s", exc)

    return False


def extract_clip_thumbnail(
    clip_path: Path,
    thumbnail_path: Path,
    clip_duration: Optional[float] = None,
    job_id: Optional[str] = None,
    exact_timestamp: Optional[float] = None,
) -> bool:
    """
    Extract a clean JPEG thumbnail frame from the actual rendered clip using FFmpeg.
    If exact_timestamp is provided, seeks to that exact second.
    Otherwise, evaluates candidate timestamps and rejects black or flat frames.
    """
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        logger.warning("FFmpeg not available for thumbnail extraction")
        return False

    if not clip_path.exists() or clip_path.stat().st_size == 0:
        logger.warning("Clip path %s does not exist or is empty", clip_path)
        return False

    thumbnail_path.parent.mkdir(parents=True, exist_ok=True)
    temp_thumb = thumbnail_path.with_suffix(".tmp.jpg")

    # If exact timestamp requested (from custom thumbnail editor):
    if exact_timestamp is not None:
        cmd = [
            ffmpeg_bin,
            "-y",
            "-ss", f"{max(0.0, exact_timestamp):.2f}",
            "-i", str(clip_path.resolve()),
            "-vframes", "1",
            "-q:v", "3",
            "-vf", "scale='min(720,iw)':-2",
            str(temp_thumb.resolve()),
        ]
        try:
            res = run_cancellable_subprocess(cmd, job_id=job_id, timeout=12.0, check=False)
            if res.returncode == 0 and temp_thumb.exists() and temp_thumb.stat().st_size > 0:
                if thumbnail_path.exists():
                    try:
                        thumbnail_path.unlink()
                    except Exception:
                        pass
                temp_thumb.replace(thumbnail_path)
                return True
        except Exception as exc:
            logger.warning("Exact timestamp thumbnail extraction failed: %s", exc)
        finally:
            if temp_thumb.exists():
                try:
                    temp_thumb.unlink()
                except Exception:
                    pass
        return False

    # Automatic representative frame selection with black-frame avoidance
    dur = float(clip_duration) if clip_duration and clip_duration > 0.5 else 10.0
    seek_candidates: List[float] = [
        min(max(1.0, dur * 0.40), max(0.5, dur - 0.5)),
        min(max(0.8, dur * 0.25), max(0.5, dur - 0.5)),
        min(max(1.5, dur * 0.60), max(0.5, dur - 0.5)),
        min(max(0.5, dur * 0.15), max(0.5, dur - 0.5)),
        min(max(2.0, dur * 0.75), max(0.5, dur - 0.5)),
        0.5,
    ]

    last_usable = None
    for seek_time in seek_candidates:
        cmd = [
            ffmpeg_bin,
            "-y",
            "-ss", f"{seek_time:.2f}",
            "-i", str(clip_path.resolve()),
            "-vframes", "1",
            "-q:v", "3",
            "-vf", "scale='min(720,iw)':-2",
            str(temp_thumb.resolve()),
        ]
        try:
            res = run_cancellable_subprocess(cmd, job_id=job_id, timeout=10.0, check=False)
            if res.returncode == 0 and temp_thumb.exists() and temp_thumb.stat().st_size > 0:
                if not is_frame_black(temp_thumb):
                    # Found a high quality, non-black representative frame
                    if thumbnail_path.exists():
                        try:
                            thumbnail_path.unlink()
                        except Exception:
                            pass
                    temp_thumb.replace(thumbnail_path)
                    # Keep auto backup
                    try:
                        shutil.copy2(thumbnail_path, thumbnail_path.with_name("auto_thumbnail.jpg"))
                    except Exception:
                        pass
                    return True
                else:
                    last_usable = temp_thumb.read_bytes()
        except Exception as exc:
            logger.debug("Extraction failed at seek %.2f: %s", seek_time, exc)

    # If all candidate timestamps were detected as black, fall back to the best available candidate
    if last_usable and len(last_usable) > 0:
        try:
            thumbnail_path.write_bytes(last_usable)
            try:
                shutil.copy2(thumbnail_path, thumbnail_path.with_name("auto_thumbnail.jpg"))
            except Exception:
                pass
            return True
        except Exception:
            pass
    elif temp_thumb.exists() and temp_thumb.stat().st_size > 0:
        if thumbnail_path.exists():
            try:
                thumbnail_path.unlink()
            except Exception:
                pass
        temp_thumb.replace(thumbnail_path)
        try:
            shutil.copy2(thumbnail_path, thumbnail_path.with_name("auto_thumbnail.jpg"))
        except Exception:
            pass
        return True

    if temp_thumb.exists():
        try:
            temp_thumb.unlink()
        except Exception:
            pass

    return False


def extract_source_candidate_thumbnail(
    source_path: Path,
    start_seconds: float,
    end_seconds: float,
    aspect_ratio: str,
    thumbnail_path: Path,
    job_id: Optional[str] = None,
    exact_offset: Optional[float] = None,
) -> bool:
    """
    Extract a representative thumbnail frame from the original source video for a candidate window
    when the final vertical clip MP4 has not yet been rendered.
    Applies aspect ratio cropping (e.g. 9:16) to ensure the thumbnail matches vertical format.
    Checks candidate timestamps to avoid black/flat frames.
    """
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin or not source_path.exists() or source_path.stat().st_size == 0:
        return False

    thumbnail_path.parent.mkdir(parents=True, exist_ok=True)
    temp_thumb = thumbnail_path.with_suffix(".tmp.jpg")

    duration = max(0.5, end_seconds - start_seconds)

    # Determine filter
    vf_filter = "scale='min(720,iw)':-2"
    if aspect_ratio == "9:16":
        vf_filter = "crop=min(iw\\,ih*9/16):ih,scale=405:720"
    elif aspect_ratio == "1:1":
        vf_filter = "crop=min(iw\\,ih):min(iw\\,ih),scale=600:600"

    # If exact offset requested:
    if exact_offset is not None:
        seek_time = start_seconds + max(0.0, min(exact_offset, duration))
        cmd = [
            ffmpeg_bin,
            "-y",
            "-ss", f"{seek_time:.2f}",
            "-i", str(source_path.resolve()),
            "-vframes", "1",
            "-q:v", "3",
            "-vf", vf_filter,
            str(temp_thumb.resolve()),
        ]
        try:
            res = run_cancellable_subprocess(cmd, job_id=job_id, timeout=12.0, check=False)
            if res.returncode == 0 and temp_thumb.exists() and temp_thumb.stat().st_size > 0:
                if thumbnail_path.exists():
                    try:
                        thumbnail_path.unlink()
                    except Exception:
                        pass
                temp_thumb.replace(thumbnail_path)
                return True
        except Exception as exc:
            logger.warning("Exact offset source thumbnail extraction failed: %s", exc)
        finally:
            if temp_thumb.exists():
                try:
                    temp_thumb.unlink()
                except Exception:
                    pass
        return False

    # Multi-timestamp search for best non-black frame
    seek_offsets = [
        min(max(1.0, duration * 0.35), max(0.5, duration - 0.5)),
        min(max(0.8, duration * 0.20), max(0.5, duration - 0.5)),
        min(max(1.5, duration * 0.55), max(0.5, duration - 0.5)),
        min(max(2.0, duration * 0.75), max(0.5, duration - 0.5)),
        0.5,
    ]

    last_usable = None
    for offset in seek_offsets:
        seek_time = start_seconds + max(0.0, min(offset, duration))
        cmd = [
            ffmpeg_bin,
            "-y",
            "-ss", f"{seek_time:.2f}",
            "-i", str(source_path.resolve()),
            "-vframes", "1",
            "-q:v", "3",
            "-vf", vf_filter,
            str(temp_thumb.resolve()),
        ]
        try:
            res = run_cancellable_subprocess(cmd, job_id=job_id, timeout=12.0, check=False)
            if res.returncode == 0 and temp_thumb.exists() and temp_thumb.stat().st_size > 0:
                if not is_frame_black(temp_thumb):
                    if thumbnail_path.exists():
                        try:
                            thumbnail_path.unlink()
                        except Exception:
                            pass
                    temp_thumb.replace(thumbnail_path)
                    try:
                        shutil.copy2(thumbnail_path, thumbnail_path.with_name("auto_thumbnail.jpg"))
                    except Exception:
                        pass
                    return True
                else:
                    last_usable = temp_thumb.read_bytes()
        except Exception as exc:
            logger.debug("Source extraction failed at offset %.2f: %s", offset, exc)

    if last_usable and len(last_usable) > 0:
        try:
            thumbnail_path.write_bytes(last_usable)
            try:
                shutil.copy2(thumbnail_path, thumbnail_path.with_name("auto_thumbnail.jpg"))
            except Exception:
                pass
            return True
        except Exception:
            pass
    elif temp_thumb.exists() and temp_thumb.stat().st_size > 0:
        if thumbnail_path.exists():
            try:
                thumbnail_path.unlink()
            except Exception:
                pass
        temp_thumb.replace(thumbnail_path)
        try:
            shutil.copy2(thumbnail_path, thumbnail_path.with_name("auto_thumbnail.jpg"))
        except Exception:
            pass
        return True

    if temp_thumb.exists():
        try:
            temp_thumb.unlink()
        except Exception:
            pass

    return False


def convert_uploaded_image_to_thumbnail(
    uploaded_image_path: Path,
    dest_thumbnail_path: Path,
) -> bool:
    """
    Safely validate and convert an uploaded JPEG or PNG image into a standardized thumbnail JPEG.
    Uses FFmpeg to decode and re-encode, safely neutralizing any malicious payload.
    """
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin or not uploaded_image_path.exists() or uploaded_image_path.stat().st_size == 0:
        return False

    dest_thumbnail_path.parent.mkdir(parents=True, exist_ok=True)
    temp_thumb = dest_thumbnail_path.with_suffix(".tmp.jpg")

    cmd = [
        ffmpeg_bin,
        "-y",
        "-i", str(uploaded_image_path.resolve()),
        "-vframes", "1",
        "-q:v", "2",
        "-vf", "scale='min(720,iw)':-2",
        str(temp_thumb.resolve()),
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10, check=False)
        if res.returncode == 0 and temp_thumb.exists() and temp_thumb.stat().st_size > 0:
            if dest_thumbnail_path.exists():
                try:
                    dest_thumbnail_path.unlink()
                except Exception:
                    pass
            temp_thumb.replace(dest_thumbnail_path)
            return True
    except Exception as exc:
        logger.warning("Image conversion failed: %s", exc)
    finally:
        if temp_thumb.exists():
            try:
                temp_thumb.unlink()
            except Exception:
                pass

    return False
