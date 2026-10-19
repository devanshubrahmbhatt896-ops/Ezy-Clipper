import json
import logging
import os
import re
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.config import settings
from app.render import resolve_candidate_clip_path
from app.storage import get_job, get_project

logger = logging.getLogger("ezy_clipper.export_package")


class ExportPackageError(Exception):
    def __init__(self, code: str, message: str, action: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.action = action


def sanitize_arcname(name: str) -> str:
    """Sanitize relative archive entry name, preventing traversal attacks."""
    # Replace backslashes with slashes
    clean = name.replace("\\", "/").strip()
    # Remove leading slashes
    clean = re.sub(r"^/+", "", clean)
    # Remove path traversal sequences
    parts = [p for p in clean.split("/") if p and p != "." and p != ".."]
    return "/".join(parts)


def is_path_safe_for_packaging(path: Path) -> bool:
    """Validate that path resolves strictly inside approved workspace/storage roots."""
    try:
        resolved = path.resolve()
        # Reject UNC paths
        str_p = str(resolved)
        if str_p.startswith("\\\\") or str_p.startswith("//"):
            return False

        allowed_roots = [
            settings.DATA_DIR.resolve(),
            settings.JOBS_DIR.resolve(),
            settings.PROJECTS_DIR.resolve(),
            settings.DOWNLOADS_DIR.resolve(),
        ]
        return any(root in resolved.parents or resolved == root for root in allowed_roots)
    except Exception:
        return False


def srt_to_vtt(srt_text: str) -> str:
    """Convert SRT subtitle text to WebVTT format."""
    lines = srt_text.strip().splitlines()
    vtt_lines = ["WEBVTT\n"]
    for line in lines:
        if re.match(r"^\d{2}:\d{2}:\d{2},\d{3}\s+-->\s+\d{2}:\d{2}:\d{2},\d{3}", line):
            vtt_lines.append(line.replace(",", "."))
        else:
            vtt_lines.append(line)
    return "\n".join(vtt_lines).strip() + "\n"


def build_export_manifest(
    job_id: str,
    job_record: Dict[str, Any],
    clips_meta: List[Dict[str, Any]],
    packaged_files: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Construct structured export manifest metadata."""
    now_iso = datetime.now(timezone.utc).isoformat()
    return {
        "manifest_version": "1.0",
        "job_id": job_id,
        "exported_at": now_iso,
        "source_filename": job_record.get("original_filename", "video.mp4"),
        "aspect_ratio": job_record.get("aspect_ratio", "9:16"),
        "caption_style": job_record.get("caption_style", "clean"),
        "smart_framing": bool(job_record.get("smart_framing", True)),
        "total_clips_packaged": sum(1 for f in packaged_files if f.get("category") == "video"),
        "clips": clips_meta,
        "files": packaged_files,
    }


def generate_export_manifest(
    job_id: str,
    clip_ids: Optional[List[str]] = None,
    include_transcript: bool = True,
    include_subtitles: bool = True,
    include_thumbnails: bool = True,
) -> Dict[str, Any]:
    """
    Generate the structured export manifest directly from disk metadata without
    creating a ZIP archive or compressing any media files.
    """
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    if not clean_job_id:
        raise ExportPackageError(
            "INVALID_JOB_ID",
            "Job ID contains invalid characters.",
            "Provide a valid alphanumeric job ID.",
        )

    job_record = get_job(clean_job_id)
    if not job_record:
        raise ExportPackageError(
            "JOB_NOT_FOUND",
            f"Job '{job_id}' does not exist.",
            "Verify the job ID or submit a new upload.",
        )

    job_dir = settings.JOBS_DIR / clean_job_id
    if not job_dir.exists():
        raise ExportPackageError(
            "JOB_DIR_NOT_FOUND",
            f"Job workspace for '{job_id}' does not exist on disk.",
            "The job workspace may have been removed.",
        )

    # Load candidates if available
    cand_file = job_dir / "candidates.json"
    candidates_list: List[Dict[str, Any]] = []
    if cand_file.exists():
        try:
            with open(cand_file, "r", encoding="utf-8") as f:
                cdata = json.load(f)
                candidates_list = cdata.get("candidates", [])
        except Exception as exc:
            logger.warning(f"Could not load candidates for job {clean_job_id}: {exc}")

    filter_set = set(clip_ids) if clip_ids else None
    packaged_files: List[Dict[str, Any]] = []
    clips_manifest: List[Dict[str, Any]] = []
    seen_arcnames: set[str] = set()

    def record_file(source_file: Path, target_arcname: str, category: str, explicit_size: Optional[int] = None):
        if not source_file.exists() or not source_file.is_file():
            return
        if source_file.is_symlink():
            return
        if not is_path_safe_for_packaging(source_file):
            return

        arcname = sanitize_arcname(target_arcname)
        if arcname in seen_arcnames:
            base, ext = os.path.splitext(arcname)
            counter = 1
            while f"{base}_{counter}{ext}" in seen_arcnames:
                counter += 1
            arcname = f"{base}_{counter}{ext}"
        seen_arcnames.add(arcname)
        packaged_files.append(
            {
                "arcname": arcname,
                "size_bytes": explicit_size if explicit_size is not None else source_file.stat().st_size,
                "category": category,
            }
        )

    # 1. Transcript
    if include_transcript:
        transcript_file = job_dir / "transcript.json"
        if transcript_file.exists():
            record_file(transcript_file, "transcript.json", "transcript")

    # 2. Clips
    for cand in candidates_list:
        cid = cand.get("candidate_id")
        if not cid:
            continue
        clean_cid = "".join(c for c in cid if c.isalnum() or c in ("_", "-"))

        if filter_set is not None and clean_cid not in filter_set:
            continue

        clip_dir = job_dir / "clips" / clean_cid
        clip_mp4 = resolve_candidate_clip_path(clip_dir)
        clip_meta_file = clip_dir / "clip.json"
        thumb_file = clip_dir / "thumbnail.jpg"
        srt_file = clip_dir / "captions.srt"
        vtt_file = clip_dir / "captions.vtt"

        clip_meta = dict(cand)
        if clip_meta_file.exists():
            try:
                with open(clip_meta_file, "r", encoding="utf-8") as f:
                    saved_meta = json.load(f)
                    clip_meta.update(saved_meta)
            except Exception:
                pass

        is_rendered = clip_mp4.exists() and clip_mp4.stat().st_size > 0
        clip_entry = {
            "clip_id": clean_cid,
            "is_rendered": is_rendered,
            "title": clip_meta.get("custom_title") or clip_meta.get("suggested_title"),
            "description": clip_meta.get("custom_description") or clip_meta.get("suggested_description"),
            "hashtags": clip_meta.get("custom_hashtags") or clip_meta.get("suggested_hashtags", []),
            "target_platform": clip_meta.get("custom_target_platform") or clip_meta.get("target_platform"),
            "start_seconds": clip_meta.get("start_seconds", 0.0),
            "end_seconds": clip_meta.get("end_seconds", 0.0),
            "duration_seconds": clip_meta.get("duration_seconds", 0.0),
            "aspect_ratio": clip_meta.get("aspect_ratio", job_record.get("aspect_ratio", "9:16")),
            "caption_style": clip_meta.get("caption_style", job_record.get("caption_style", "clean")),
            "transcript_excerpt": clip_meta.get("transcript_excerpt", ""),
            "score": clip_meta.get("score", 0.0),
            "score_breakdown": clip_meta.get("score_breakdown"),
            "context_warnings": clip_meta.get("context_warnings", []),
            "smart_framing": clip_meta.get("smart_framing", True),
            "speech_boundary_quality": clip_meta.get("speech_boundary_quality", "safe"),
        }
        clips_manifest.append(clip_entry)

        if is_rendered:
            record_file(clip_mp4, f"clips/{clean_cid}.mp4", "video")

        if include_subtitles:
            if srt_file.exists():
                record_file(srt_file, f"subtitles/{clean_cid}.srt", "subtitles")
            if vtt_file.exists():
                record_file(vtt_file, f"subtitles/{clean_cid}.vtt", "subtitles")
            elif srt_file.exists():
                try:
                    srt_text = srt_file.read_text(encoding="utf-8")
                    vtt_text = srt_to_vtt(srt_text)
                    vtt_arcname = sanitize_arcname(f"subtitles/{clean_cid}.vtt")
                    if vtt_arcname not in seen_arcnames:
                        seen_arcnames.add(vtt_arcname)
                        packaged_files.append(
                            {
                                "arcname": vtt_arcname,
                                "size_bytes": len(vtt_text.encode("utf-8")),
                                "category": "subtitles",
                            }
                        )
                except Exception as exc:
                    logger.debug(f"Could not calculate VTT size for {clean_cid}: {exc}")

        if include_thumbnails and thumb_file.exists():
            record_file(thumb_file, f"thumbnails/{clean_cid}.jpg", "thumbnail")

    # 3. Build manifest
    manifest = build_export_manifest(
        job_id=clean_job_id,
        job_record=job_record,
        clips_meta=clips_manifest,
        packaged_files=packaged_files,
    )
    manifest_json_str = json.dumps(manifest, indent=2)
    packaged_files.append(
        {
            "arcname": "manifest.json",
            "size_bytes": len(manifest_json_str.encode("utf-8")),
            "category": "manifest",
        }
    )
    return manifest


def create_export_package(
    job_id: str,
    clip_ids: Optional[List[str]] = None,
    include_transcript: bool = True,
    include_subtitles: bool = True,
    include_thumbnails: bool = True,
) -> Tuple[Path, Dict[str, Any]]:
    """
    Generate a secure ZIP export package for a completed job.
    Includes rendered MP4s, subtitles (SRT/VTT), thumbnails, transcript, and manifest.
    Uses bounded temporary storage and strict path validation.
    """
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    if not clean_job_id:
        raise ExportPackageError(
            "INVALID_JOB_ID",
            "Job ID contains invalid characters.",
            "Provide a valid alphanumeric job ID.",
        )

    job_record = get_job(clean_job_id)
    if not job_record:
        raise ExportPackageError(
            "JOB_NOT_FOUND",
            f"Job '{job_id}' does not exist.",
            "Verify the job ID or submit a new upload.",
        )

    job_dir = settings.JOBS_DIR / clean_job_id
    if not job_dir.exists():
        raise ExportPackageError(
            "JOB_DIR_NOT_FOUND",
            f"Job workspace for '{job_id}' does not exist on disk.",
            "The job workspace may have been removed.",
        )

    # Load candidates if available
    cand_file = job_dir / "candidates.json"
    candidates_list: List[Dict[str, Any]] = []
    if cand_file.exists():
        try:
            with open(cand_file, "r", encoding="utf-8") as f:
                cdata = json.load(f)
                candidates_list = cdata.get("candidates", [])
        except Exception as exc:
            logger.warning(f"Could not load candidates for job {clean_job_id}: {exc}")

    # Determine which clips to include
    filter_set = set(clip_ids) if clip_ids else None

    # Target temp zip in system temp or job exports directory
    temp_zip = Path(tempfile.gettempdir()) / f"ezy_clipper_export_{clean_job_id}_{uuid.uuid4().hex[:8]}.zip"

    packaged_files: List[Dict[str, Any]] = []
    clips_manifest: List[Dict[str, Any]] = []
    seen_arcnames: set[str] = set()

    try:
        with zipfile.ZipFile(temp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:

            def add_file_safe(source_file: Path, target_arcname: str, category: str):
                """Safely write an existing file to the zip archive without path escape."""
                if not source_file.exists() or not source_file.is_file():
                    return
                if source_file.is_symlink():
                    logger.warning(f"Skipping symlink file: {source_file}")
                    return
                if not is_path_safe_for_packaging(source_file):
                    logger.warning(f"Skipping path outside approved roots: {source_file}")
                    return

                arcname = sanitize_arcname(target_arcname)
                # Handle duplicate filenames predictably
                if arcname in seen_arcnames:
                    base, ext = os.path.splitext(arcname)
                    counter = 1
                    while f"{base}_{counter}{ext}" in seen_arcnames:
                        counter += 1
                    arcname = f"{base}_{counter}{ext}"

                seen_arcnames.add(arcname)
                zf.write(str(source_file.resolve()), arcname)
                packaged_files.append(
                    {
                        "arcname": arcname,
                        "size_bytes": source_file.stat().st_size,
                        "category": category,
                    }
                )

            # 1. Include Transcript if requested
            if include_transcript:
                transcript_file = job_dir / "transcript.json"
                if transcript_file.exists():
                    add_file_safe(transcript_file, "transcript.json", "transcript")

            # 2. Package Selected or All Rendered Clips
            for cand in candidates_list:
                cid = cand.get("candidate_id")
                if not cid:
                    continue
                clean_cid = "".join(c for c in cid if c.isalnum() or c in ("_", "-"))

                if filter_set is not None and clean_cid not in filter_set:
                    continue

                clip_dir = job_dir / "clips" / clean_cid
                clip_mp4 = resolve_candidate_clip_path(clip_dir)
                clip_meta_file = clip_dir / "clip.json"
                thumb_file = clip_dir / "thumbnail.jpg"
                srt_file = clip_dir / "captions.srt"
                vtt_file = clip_dir / "captions.vtt"

                # Read clip metadata if available
                clip_meta = dict(cand)
                if clip_meta_file.exists():
                    try:
                        with open(clip_meta_file, "r", encoding="utf-8") as f:
                            saved_meta = json.load(f)
                            clip_meta.update(saved_meta)
                    except Exception:
                        pass

                is_rendered = clip_mp4.exists() and clip_mp4.stat().st_size > 0
                clip_entry = {
                    "clip_id": clean_cid,
                    "is_rendered": is_rendered,
                    "title": clip_meta.get("custom_title") or clip_meta.get("suggested_title"),
                    "description": clip_meta.get("custom_description") or clip_meta.get("suggested_description"),
                    "hashtags": clip_meta.get("custom_hashtags") or clip_meta.get("suggested_hashtags", []),
                    "target_platform": clip_meta.get("custom_target_platform") or clip_meta.get("target_platform"),
                    "start_seconds": clip_meta.get("start_seconds", 0.0),
                    "end_seconds": clip_meta.get("end_seconds", 0.0),
                    "duration_seconds": clip_meta.get("duration_seconds", 0.0),
                    "aspect_ratio": clip_meta.get("aspect_ratio", job_record.get("aspect_ratio", "9:16")),
                    "caption_style": clip_meta.get("caption_style", job_record.get("caption_style", "clean")),
                    "transcript_excerpt": clip_meta.get("transcript_excerpt", ""),
                    "score": clip_meta.get("score", 0.0),
                    "score_breakdown": clip_meta.get("score_breakdown"),
                    "context_warnings": clip_meta.get("context_warnings", []),
                    "smart_framing": clip_meta.get("smart_framing", True),
                    "speech_boundary_quality": clip_meta.get("speech_boundary_quality", "safe"),
                }
                clips_manifest.append(clip_entry)

                # Add rendered MP4
                if is_rendered:
                    add_file_safe(clip_mp4, f"clips/{clean_cid}.mp4", "video")

                # Add Subtitles
                if include_subtitles:
                    if srt_file.exists():
                        add_file_safe(srt_file, f"subtitles/{clean_cid}.srt", "subtitles")
                    if vtt_file.exists():
                        add_file_safe(vtt_file, f"subtitles/{clean_cid}.vtt", "subtitles")
                    elif srt_file.exists():
                        # Synthesize VTT from SRT if VTT doesn't exist yet
                        try:
                            srt_text = srt_file.read_text(encoding="utf-8")
                            vtt_text = srt_to_vtt(srt_text)
                            vtt_arcname = sanitize_arcname(f"subtitles/{clean_cid}.vtt")
                            if vtt_arcname not in seen_arcnames:
                                seen_arcnames.add(vtt_arcname)
                                zf.writestr(vtt_arcname, vtt_text)
                                packaged_files.append(
                                    {
                                        "arcname": vtt_arcname,
                                        "size_bytes": len(vtt_text.encode("utf-8")),
                                        "category": "subtitles",
                                    }
                                )
                        except Exception as exc:
                            logger.debug(f"Could not convert SRT to VTT for {clean_cid}: {exc}")

                # Add Thumbnail
                if include_thumbnails and thumb_file.exists():
                    add_file_safe(thumb_file, f"thumbnails/{clean_cid}.jpg", "thumbnail")

            # 3. Write Manifest
            manifest = build_export_manifest(
                job_id=clean_job_id,
                job_record=job_record,
                clips_meta=clips_manifest,
                packaged_files=packaged_files,
            )
            manifest_json_str = json.dumps(manifest, indent=2)
            zf.writestr("manifest.json", manifest_json_str)
            packaged_files.append(
                {
                    "arcname": "manifest.json",
                    "size_bytes": len(manifest_json_str.encode("utf-8")),
                    "category": "manifest",
                }
            )

        return temp_zip, manifest

    except Exception:
        if temp_zip.exists():
            try:
                temp_zip.unlink()
            except OSError:
                pass
        raise
