import logging
import math
import os
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from app.config import settings
from app.media import probe_video
from app.storage import get_db, get_job

logger = logging.getLogger("ezy_clipper.editor")

MIN_CLIP_DURATION: float = 0.05  # minimum 50ms clip duration


class EditorError(Exception):
    """Base exception for editor operations."""
    def __init__(self, code: str, message: str, action: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.action = action


def validate_editor_media_path(path: Union[str, Path]) -> Path:
    """
    Validate that media path is strictly within approved system roots.
    Rejects path traversal, unauthorized drives, or outside locations.
    """
    try:
        resolved = Path(path).resolve()
    except Exception as exc:
        raise EditorError(
            code="INVALID_PATH",
            message=f"Path could not be resolved: {exc}",
            action="Provide a valid storage path.",
        )

    allowed_roots = [
        settings.DATA_DIR.resolve(),
        settings.PROJECTS_DIR.resolve(),
        settings.DOWNLOADS_DIR.resolve(),
        Path(os.environ.get("TEMP", "/tmp")).resolve(),
    ]

    is_allowed = any(root in resolved.parents or root == resolved for root in allowed_roots)
    if not is_allowed:
        raise EditorError(
            code="UNAUTHORIZED_PATH",
            message="Media path is outside authorized Ezy-Clipper storage roots.",
            action="Only access media located inside Ezy-Clipper data or projects folders.",
        )

    return resolved


def probe_and_register_media_asset(
    file_path: Path,
    display_name: Optional[str] = None,
    is_ai_generated: bool = False,
    origin_job_id: Optional[str] = None,
    origin_clip_id: Optional[str] = None,
    source_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Inspect a media file with FFprobe and construct an EditorMediaAsset record.
    Does not copy the media file into memory.
    """
    validated_path = validate_editor_media_path(file_path)
    if not validated_path.exists():
        raise EditorError(
            code="FILE_NOT_FOUND",
            message=f"Media file does not exist: {validated_path.name}",
            action="Ensure file has not been deleted or moved.",
        )

    from app.storage import get_iso_now
    meta = probe_video(validated_path)

    file_size = validated_path.stat().st_size
    assigned_source_id = source_id or f"src_{uuid.uuid4().hex[:12]}"
    clean_name = display_name or validated_path.name

    stream_url = f"/api/editor/media/{assigned_source_id}/stream"

    return {
        "source_id": assigned_source_id,
        "name": clean_name,
        "file_path": str(validated_path.resolve()),
        "file_size_bytes": file_size,
        "duration_seconds": round(float(meta.get("duration_seconds", 0.0)), 4),
        "width": int(meta.get("width", 1080)),
        "height": int(meta.get("height", 1920)),
        "fps": round(float(meta.get("fps", 30.0)), 2) if meta.get("fps", 0) > 0 else 30.0,
        "has_audio": bool(meta.get("has_audio", False)),
        "audio_codec": meta.get("audio_codec"),
        "video_codec": meta.get("video_codec"),
        "stream_url": stream_url,
        "is_ai_generated": is_ai_generated,
        "origin_job_id": origin_job_id,
        "origin_clip_id": origin_clip_id,
        "exists": True,
        "created_at": get_iso_now(),
    }



def register_ai_clip_media_asset(job_id: str, clip_id: str) -> Dict[str, Any]:
    """
    Reference an existing AI candidate clip directly from its job directory
    without making a duplicate copy. Renders the clip if needed.
    """
    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    clean_clip_id = "".join(c for c in clip_id if c.isalnum() or c in ("_", "-"))

    job = get_job(clean_job_id)
    if not job:
        raise EditorError(
            code="JOB_NOT_FOUND",
            message=f"AI Job '{clean_job_id}' does not exist.",
            action="Check job ID or regenerate clip.",
        )

    # Check if candidate clip is already rendered and valid
    clip_dir = settings.JOBS_DIR / clean_job_id / "clips" / clean_clip_id
    from app.render import resolve_candidate_clip_path
    final_mp4 = resolve_candidate_clip_path(clip_dir)
    meta_json = clip_dir / "clip.json"

    if final_mp4.exists() and final_mp4.stat().st_size > 0 and meta_json.exists():
        try:
            probe_video(final_mp4)
            asset = probe_and_register_media_asset(
                file_path=final_mp4,
                display_name=f"Clip {clean_clip_id} ({job.get('original_filename', 'AI')})",
                is_ai_generated=True,
                origin_job_id=clean_job_id,
                origin_clip_id=clean_clip_id,
            )
            asset["stream_url"] = f"/api/jobs/{clean_job_id}/clips/{clean_clip_id}/stream"
            return asset
        except Exception as probe_exc:
            logger.warning("Existing clip %s failed probe verification, will re-render: %s", final_mp4, probe_exc)

    # Check or render clip
    from app.render import render_candidate_clip
    try:
        render_res = render_candidate_clip(
            job_id=clean_job_id,
            candidate_id=clean_clip_id,
        )
    except Exception as exc:
        raise EditorError(
            code="RENDER_FAILED",
            message=f"Could not render AI clip: {exc}",
            action="Verify job source file status.",
        )

    clip_file = Path(render_res["file_path"])
    if not clip_file.exists():
        raise EditorError(
            code="CLIP_FILE_MISSING",
            message=f"Rendered clip file not found at {clip_file.name}",
            action="Re-render the clip in Ezy-Clipper.",
        )

    asset = probe_and_register_media_asset(
        file_path=clip_file,
        display_name=f"Clip {clean_clip_id} ({job.get('original_filename', 'AI')})",
        is_ai_generated=True,
        origin_job_id=clean_job_id,
        origin_clip_id=clean_clip_id,
    )
    # Use direct streaming route for rendered clip if desired or editor stream route
    asset["stream_url"] = f"/api/jobs/{clean_job_id}/clips/{clean_clip_id}/stream"
    return asset


def split_clip(
    clip: Dict[str, Any],
    playhead_seconds: float,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Non-destructively split a timeline clip instance at playhead_seconds.

    Mathematical Invariant:
    `source_time = source_start + (playhead_time - timeline_start)`
    Preserves exact timing relationship:
    `clip_a.source_end == clip_b.source_start`
    `clip_a.duration + clip_b.duration == original_duration`
    """
    t_start = float(clip["timeline_start"])
    dur = float(clip["duration"])
    t_end = t_start + dur
    s_start = float(clip["source_start"])
    s_end = float(clip["source_end"])

    if playhead_seconds <= t_start + MIN_CLIP_DURATION:
        raise EditorError(
            code="SPLIT_BOUNDARY_TOO_CLOSE",
            message=f"Playhead is too close to clip start (minimum {MIN_CLIP_DURATION}s).",
            action="Position playhead farther inside the clip.",
        )

    if playhead_seconds >= t_end - MIN_CLIP_DURATION:
        raise EditorError(
            code="SPLIT_BOUNDARY_TOO_CLOSE",
            message=f"Playhead is too close to clip end (minimum {MIN_CLIP_DURATION}s).",
            action="Position playhead farther inside the clip.",
        )

    # Offset from clip start
    delta = playhead_seconds - t_start
    split_source_point = s_start + delta

    # Clip A (left portion)
    clip_a = dict(clip)
    clip_a["duration"] = round(delta, 4)
    clip_a["source_end"] = round(split_source_point, 4)

    # Clip B (right portion)
    clip_b = dict(clip)
    clip_b["clip_id"] = f"clip_{uuid.uuid4().hex[:12]}"
    clip_b["timeline_start"] = round(playhead_seconds, 4)
    clip_b["duration"] = round(t_end - playhead_seconds, 4)
    clip_b["source_start"] = round(split_source_point, 4)
    clip_b["source_end"] = round(s_end, 4)

    # Keyframe redistribution across the split point
    old_keyframes = clip.get("keyframes", [])
    if old_keyframes:
        kfs_a = []
        kfs_b = []
        props_in_kfs = set(k.get("property") for k in old_keyframes)

        for k in old_keyframes:
            k_dict = dict(k)
            t_off = float(k_dict.get("time_offset", 0.0))
            if t_off <= delta:
                kfs_a.append(k_dict)
            if t_off >= delta:
                k_b = dict(k_dict)
                k_b["keyframe_id"] = f"kf_{uuid.uuid4().hex[:12]}"
                k_b["time_offset"] = round(t_off - delta, 4)
                kfs_b.append(k_b)

        # Ensure exact continuity keyframes at the cut boundary
        for prop in props_in_kfs:
            val_at_cut = interpolate_keyframes(old_keyframes, prop, delta, default_value=0.0)
            if not any(abs(float(k.get("time_offset", 0.0)) - delta) < 0.005 for k in kfs_a if k.get("property") == prop):
                kfs_a.append({
                    "keyframe_id": f"kf_{uuid.uuid4().hex[:12]}",
                    "property": prop,
                    "time_offset": round(delta, 4),
                    "value": round(val_at_cut, 4),
                    "interpolation": "linear",
                })
            if not any(abs(float(k.get("time_offset", 0.0))) < 0.005 for k in kfs_b if k.get("property") == prop):
                kfs_b.insert(0, {
                    "keyframe_id": f"kf_{uuid.uuid4().hex[:12]}",
                    "property": prop,
                    "time_offset": 0.0,
                    "value": round(val_at_cut, 4),
                    "interpolation": "linear",
                })

        clip_a["keyframes"] = sorted(kfs_a, key=lambda k: float(k.get("time_offset", 0.0)))
        clip_b["keyframes"] = sorted(kfs_b, key=lambda k: float(k.get("time_offset", 0.0)))

    if "color_adjustments" in clip:
        clip_a["color_adjustments"] = dict(clip["color_adjustments"])
        clip_b["color_adjustments"] = dict(clip["color_adjustments"])
    if "effects" in clip:
        clip_a["effects"] = dict(clip["effects"])
        clip_b["effects"] = dict(clip["effects"])

    return clip_a, clip_b


def trim_clip(
    clip: Dict[str, Any],
    new_source_start: Optional[float] = None,
    new_source_end: Optional[float] = None,
    asset_duration: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Non-destructively adjust the in/out points of a clip while updating
    timeline_start and duration according to source time invariants.
    Shifts animatable keyframes when source_start changes.
    """
    old_s_start = float(clip["source_start"])
    old_s_end = float(clip["source_end"])
    old_t_start = float(clip["timeline_start"])

    target_s_start = float(new_source_start) if new_source_start is not None else old_s_start
    target_s_end = float(new_source_end) if new_source_end is not None else old_s_end

    if target_s_start < 0.0:
        raise EditorError(
            code="INVALID_TRIM_BOUNDS",
            message="Source start cannot be negative.",
        )

    if asset_duration is not None and target_s_end > asset_duration + 0.001:
        raise EditorError(
            code="INVALID_TRIM_BOUNDS",
            message=f"Source end ({target_s_end:.2f}s) exceeds asset duration ({asset_duration:.2f}s).",
        )

    new_duration = target_s_end - target_s_start
    if new_duration < MIN_CLIP_DURATION:
        raise EditorError(
            code="INVALID_TRIM_DURATION",
            message=f"Trimmed clip duration ({new_duration:.3f}s) is below minimum allowed ({MIN_CLIP_DURATION}s).",
        )

    # Moving source_start shifts timeline_start by the difference
    shift = target_s_start - old_s_start
    new_t_start = max(0.0, old_t_start + shift)

    updated = dict(clip)
    updated["source_start"] = round(target_s_start, 4)
    updated["source_end"] = round(target_s_end, 4)
    updated["duration"] = round(new_duration, 4)
    updated["timeline_start"] = round(new_t_start, 4)

    # Shift keyframes proportionally and discard ones trimmed out of bounds
    old_keyframes = clip.get("keyframes", [])
    if old_keyframes:
        trimmed_kfs = []
        for k in old_keyframes:
            k_dict = dict(k)
            t_off = float(k_dict.get("time_offset", 0.0)) - shift
            if 0.0 <= t_off <= new_duration:
                k_dict["time_offset"] = round(t_off, 4)
                trimmed_kfs.append(k_dict)
        updated["keyframes"] = sorted(trimmed_kfs, key=lambda k: float(k.get("time_offset", 0.0)))

    return updated


# ---------------------------------------------------------------------------
# Phase 14 Keyframing, Color Grading & Visual Effects Engine
# ---------------------------------------------------------------------------

def interpolate_keyframes(
    keyframes: List[Dict[str, Any]],
    property_name: str,
    time_offset: float,
    default_value: float = 0.0,
) -> float:
    """
    Interpolate the value of an animatable property at clip-relative time_offset.
    Supports 'linear', 'hold', and 'smooth' (cosine ease-in-out) interpolation.
    """
    matching = [
        k for k in keyframes
        if k.get("property") == property_name
    ]
    if not matching:
        return default_value

    matching.sort(key=lambda x: float(x.get("time_offset", 0.0)))

    # Out-of-bounds clamping
    first_time = float(matching[0].get("time_offset", 0.0))
    first_val = float(matching[0].get("value", default_value))
    if time_offset <= first_time:
        return first_val

    last_time = float(matching[-1].get("time_offset", 0.0))
    last_val = float(matching[-1].get("value", default_value))
    if time_offset >= last_time:
        return last_val

    # Find bounding keyframes (k0 <= time_offset <= k1)
    k_prev = matching[0]
    k_next = matching[-1]
    for i in range(len(matching) - 1):
        t0 = float(matching[i].get("time_offset", 0.0))
        t1 = float(matching[i + 1].get("time_offset", 0.0))
        if t0 <= time_offset <= t1:
            k_prev = matching[i]
            k_next = matching[i + 1]
            break

    t0 = float(k_prev.get("time_offset", 0.0))
    t1 = float(k_next.get("time_offset", 0.0))
    v0 = float(k_prev.get("value", default_value))
    v1 = float(k_next.get("value", default_value))
    interp = str(k_prev.get("interpolation", "linear")).lower()

    if abs(t1 - t0) < 0.0001:
        return v1

    t_norm = (time_offset - t0) / (t1 - t0)
    t_norm = max(0.0, min(1.0, t_norm))

    if interp == "hold":
        return v0
    elif interp == "smooth":
        factor = (1.0 - math.cos(t_norm * math.pi)) / 2.0
        return v0 + (v1 - v0) * factor
    else:  # linear default
        return v0 + (v1 - v0) * t_norm


def add_or_update_keyframe(
    keyframes: List[Dict[str, Any]],
    property_name: str,
    time_offset: float,
    value: float,
    interpolation: str = "linear",
) -> List[Dict[str, Any]]:
    """
    Add or update a keyframe for a property, preventing duplicate timestamps (within 10ms).
    Returns clean sorted keyframe list.
    """
    updated_list = []
    found = False
    clean_time = max(0.0, round(float(time_offset), 4))
    clean_val = round(float(value), 4)

    for k in keyframes:
        k_dict = dict(k)
        if k_dict.get("property") == property_name and abs(float(k_dict.get("time_offset", 0.0)) - clean_time) < 0.01:
            k_dict["value"] = clean_val
            k_dict["interpolation"] = interpolation
            found = True
        updated_list.append(k_dict)

    if not found:
        updated_list.append({
            "keyframe_id": f"kf_{uuid.uuid4().hex[:12]}",
            "property": property_name,
            "time_offset": clean_time,
            "value": clean_val,
            "interpolation": interpolation,
        })

    return sorted(updated_list, key=lambda x: float(x.get("time_offset", 0.0)))


def remove_keyframe(
    keyframes: List[Dict[str, Any]],
    keyframe_id: str,
) -> List[Dict[str, Any]]:
    """Remove a keyframe by its unique keyframe_id."""
    return [k for k in keyframes if k.get("keyframe_id") != keyframe_id]


def build_color_filter_string(color_adjustments: Optional[Dict[str, Any]]) -> Optional[str]:
    """
    Construct FFmpeg filter string for brightness, contrast, saturation, temperature, tint, highlights, and shadows.
    Returns None if color adjustments are disabled or all values are neutral.
    """
    if not color_adjustments or not color_adjustments.get("enabled", True):
        return None

    b = float(color_adjustments.get("brightness", 0.0))
    c = float(color_adjustments.get("contrast", 1.0))
    s = float(color_adjustments.get("saturation", 1.0))
    temp = float(color_adjustments.get("temperature", 0.0))
    tint = float(color_adjustments.get("tint", 0.0))
    hl = float(color_adjustments.get("highlights", 0.0))
    sh = float(color_adjustments.get("shadows", 0.0))

    filters = []

    # eq filter: brightness (-1.0 to 1.0), contrast (0.0 to 3.0), saturation (0.0 to 3.0)
    if abs(b) > 0.001 or abs(c - 1.0) > 0.001 or abs(s - 1.0) > 0.001:
        filters.append(f"eq=brightness={b:.3f}:contrast={c:.3f}:saturation={s:.3f}")

    # colorbalance filter for temperature and tint
    if abs(temp) > 0.5 or abs(tint) > 0.5:
        warmth = max(-0.5, min(0.5, temp / 200.0))
        t_shift = max(-0.5, min(0.5, tint / 200.0))
        rs = warmth + (t_shift / 2.0)
        gs = -t_shift
        bs = -warmth + (t_shift / 2.0)
        filters.append(
            f"colorbalance=rs={rs:.3f}:gs={gs:.3f}:bs={bs:.3f}:"
            f"rm={rs:.3f}:gm={gs:.3f}:bm={bs:.3f}:"
            f"rh={rs:.3f}:gh={gs:.3f}:bh={bs:.3f}"
        )

    # colorlevels filter for highlights and shadows
    if abs(hl) > 0.001 or abs(sh) > 0.001:
        rimin = max(0.0, min(0.5, -sh * 0.3)) if sh < 0 else 0.0
        romin = max(0.0, min(0.5, sh * 0.3)) if sh > 0 else 0.0
        rimax = max(0.5, min(1.0, 1.0 - (hl * 0.3))) if hl > 0 else 1.0
        romax = max(0.5, min(1.0, 1.0 + (hl * 0.3))) if hl < 0 else 1.0
        filters.append(
            f"colorlevels=rimin={rimin:.3f}:gimin={rimin:.3f}:bimin={rimin:.3f}:"
            f"rimax={rimax:.3f}:gimax={rimax:.3f}:bimax={rimax:.3f}:"
            f"romin={romin:.3f}:gomin={romin:.3f}:bomin={romin:.3f}:"
            f"romax={romax:.3f}:gomax={romax:.3f}:bomax={romax:.3f}"
        )

    return ",".join(filters) if filters else None


def build_effects_filter_string(effects: Optional[Dict[str, Any]], duration: float = 1.0) -> Optional[str]:
    """
    Construct FFmpeg filter string for blur, sharpen, vignette, grayscale, sepia, and fades.
    Returns None if all effects are disabled/neutral.
    """
    if not effects:
        return None

    filters = []

    # 1. Blur
    blur = float(effects.get("blur", 0.0))
    if blur >= 0.5:
        rad = max(1, min(50, int(round(blur))))
        filters.append(f"boxblur=luma_radius={rad}:luma_power=1")

    # 2. Sharpen
    sharpen = float(effects.get("sharpen", 0.0))
    if sharpen >= 0.5:
        amt = round(max(0.1, min(5.0, sharpen / 10.0)), 2)
        filters.append(f"unsharp=luma_msize_x=5:luma_msize_y=5:luma_amount={amt}")

    # 3. Vignette
    vignette = float(effects.get("vignette", 0.0))
    if vignette >= 0.5:
        angle = round(max(0.2, min(math.pi / 2, (vignette / 100.0) * (math.pi / 2))), 3)
        filters.append(f"vignette=angle={angle}")

    # 4. Grayscale
    if effects.get("grayscale", False):
        filters.append("hue=s=0")

    # 5. Sepia
    if effects.get("sepia", False):
        filters.append("colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131")

    # 6. Fade In
    fade_in = float(effects.get("fade_in", 0.0))
    if fade_in >= 0.05:
        f_dur = min(duration, fade_in)
        filters.append(f"fade=t=in:st=0:d={f_dur:.3f}")

    # 7. Fade Out
    fade_out = float(effects.get("fade_out", 0.0))
    if fade_out >= 0.05:
        f_dur = min(duration, fade_out)
        f_start = max(0.0, duration - f_dur)
        filters.append(f"fade=t=out:st={f_start:.3f}:d={f_dur:.3f}")

    return ",".join(filters) if filters else None


def build_keyframe_ffmpeg_expr(
    keyframes: List[Dict[str, Any]],
    property_name: str,
    timeline_start: float = 0.0,
    default_value: float = 0.0,
) -> str:
    """
    Construct a validated FFmpeg eval expression for animated keyframes.
    Supports 'linear', 'hold', and 'smooth' (cosine) interpolation.
    Returns static string if no or single keyframe.
    """
    kfs = [k for k in keyframes if k.get("property") == property_name]
    if not kfs:
        return f"{default_value:.3f}"

    kfs.sort(key=lambda x: float(x.get("time_offset", 0.0)))
    if len(kfs) == 1:
        return f"{float(kfs[0]['value']):.3f}"

    m = len(kfs) - 1
    v_last = float(kfs[-1]["value"])
    expr = f"{v_last:.3f}"

    for i in range(m - 1, -1, -1):
        ta = timeline_start + float(kfs[i]["time_offset"])
        tb = timeline_start + float(kfs[i + 1]["time_offset"])
        vi = float(kfs[i]["value"])
        vnext = float(kfs[i + 1]["value"])
        dt = max(0.0001, tb - ta)
        interp = str(kfs[i].get("interpolation", "linear")).lower()

        if interp == "hold":
            seg = f"{vi:.3f}"
        elif interp == "smooth":
            seg = f"({vi:.3f}+({vnext - vi:.3f})*(1-cos((t-{ta:.3f})/{dt:.3f}*3.14159265))/2)"
        else:  # linear
            seg = f"({vi:.3f}+({vnext - vi:.3f})*(t-{ta:.3f})/{dt:.3f})"

        expr = f"if(lte(t,{tb:.3f}),{seg},{expr})"

    t0 = timeline_start + float(kfs[0]["time_offset"])
    v0 = float(kfs[0]["value"])
    return f"if(lte(t,{t0:.3f}),{v0:.3f},{expr})"


def move_clip(
    clip: Dict[str, Any],
    new_timeline_start: float,
    new_track_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Move a clip along the timeline or between tracks.
    """
    if new_timeline_start < 0.0:
        raise EditorError(
            code="INVALID_TIMELINE_POSITION",
            message="Timeline start position cannot be negative.",
        )

    updated = dict(clip)
    updated["timeline_start"] = round(float(new_timeline_start), 4)
    if new_track_id:
        updated["track_id"] = str(new_track_id).strip()
    return updated


def duplicate_clip(
    clip: Dict[str, Any],
    offset_seconds: float = 1.0,
) -> Dict[str, Any]:
    """
    Create a non-destructive duplicate of a clip placed on the timeline.
    """
    dup = dict(clip)
    dup["clip_id"] = f"clip_{uuid.uuid4().hex[:12]}"
    dup["timeline_start"] = round(float(clip["timeline_start"]) + float(clip["duration"]) + offset_seconds, 4)
    return dup


def calculate_source_time(
    clip: Dict[str, Any],
    playhead_seconds: float,
) -> Optional[float]:
    """
    Compute source footage seek time corresponding to timeline playhead.
    Formula: `source_time = source_start + (playhead_time - timeline_start)`
    Returns None if playhead is outside the clip's active timeline interval.
    """
    t_start = float(clip["timeline_start"])
    t_end = t_start + float(clip["duration"])
    if t_start <= playhead_seconds < t_end:
        source_time = float(clip["source_start"]) + (playhead_seconds - t_start)
        return round(source_time, 4)
    return None


# ---------------------------------------------------------------------------
# Phase 12 Campaign Styling Profiles & Text Element Operations
# ---------------------------------------------------------------------------

CAMPAIGN_PRESETS: Dict[str, Dict[str, Any]] = {
    "social_bold": {
        "name": "High-Energy Social",
        "description": "Vibrant cyan with bold stroke outline for TikTok, Reels, and Shorts",
        "font_family": "Arial Black, Impact, sans-serif",
        "font_size": 42,
        "font_weight": "bold",
        "italic": False,
        "color": "#00F0FF",
        "opacity": 1.0,
        "background_color": "#000000",
        "background_opacity": 0.0,
        "outline_color": "#000000",
        "outline_width": 4,
        "shadow_color": "#000000",
        "shadow_blur": 6,
        "shadow_x": 3,
        "shadow_y": 3,
        "alignment": "center",
        "vertical_alignment": "center",
        "position_x": 0.0,
        "position_y": 0.0,
        "scale": 1.0,
        "rotation": 0.0,
        "wrap": True,
        "animation_in": "pop",
        "animation_out": "none",
    },
    "gaming_highlight": {
        "name": "Gaming Highlight",
        "description": "Aggressive yellow text with dark pill background for gameplay clips",
        "font_family": "Impact, Arial Black, sans-serif",
        "font_size": 40,
        "font_weight": "bold",
        "italic": False,
        "color": "#FFE600",
        "opacity": 1.0,
        "background_color": "#000000",
        "background_opacity": 0.75,
        "outline_color": "#000000",
        "outline_width": 3,
        "shadow_color": "#000000",
        "shadow_blur": 5,
        "shadow_x": 2,
        "shadow_y": 2,
        "alignment": "center",
        "vertical_alignment": "bottom",
        "position_x": 0.0,
        "position_y": -50.0,
        "scale": 1.0,
        "rotation": 0.0,
        "wrap": True,
        "animation_in": "pop",
        "animation_out": "none",
    },
    "podcast_clips": {
        "name": "Podcast Clips",
        "description": "Clean, highly readable studio caption card for speech-heavy videos",
        "font_family": "Inter, Arial, sans-serif",
        "font_size": 32,
        "font_weight": "600",
        "italic": False,
        "color": "#FFFFFF",
        "opacity": 1.0,
        "background_color": "#18181B",
        "background_opacity": 0.85,
        "outline_color": "#000000",
        "outline_width": 1,
        "shadow_color": "#000000",
        "shadow_blur": 3,
        "shadow_x": 0,
        "shadow_y": 2,
        "alignment": "center",
        "vertical_alignment": "bottom",
        "position_x": 0.0,
        "position_y": -60.0,
        "scale": 1.0,
        "rotation": 0.0,
        "wrap": True,
        "animation_in": "fade",
        "animation_out": "none",
    },
    "minimal_cinematic": {
        "name": "Minimal Cinematic",
        "description": "Understated serif subtitle with subtle dark shadow for documentary style",
        "font_family": "Georgia, Times New Roman, serif",
        "font_size": 28,
        "font_weight": "normal",
        "italic": True,
        "color": "#F0F0F0",
        "opacity": 0.95,
        "background_color": "#000000",
        "background_opacity": 0.0,
        "outline_color": "#101010",
        "outline_width": 1,
        "shadow_color": "#000000",
        "shadow_blur": 4,
        "shadow_x": 1,
        "shadow_y": 2,
        "alignment": "center",
        "vertical_alignment": "bottom",
        "position_x": 0.0,
        "position_y": -75.0,
        "scale": 1.0,
        "rotation": 0.0,
        "wrap": True,
        "animation_in": "none",
        "animation_out": "none",
    },
    "custom": {
        "name": "Custom Style",
        "description": "Neutral starting template customizable to any aesthetic",
        "font_family": "Arial, sans-serif",
        "font_size": 36,
        "font_weight": "bold",
        "italic": False,
        "color": "#FFFFFF",
        "opacity": 1.0,
        "background_color": "#000000",
        "background_opacity": 0.4,
        "outline_color": "#000000",
        "outline_width": 2,
        "shadow_color": "#000000",
        "shadow_blur": 4,
        "shadow_x": 2,
        "shadow_y": 2,
        "alignment": "center",
        "vertical_alignment": "bottom",
        "position_x": 0.0,
        "position_y": -40.0,
        "scale": 1.0,
        "rotation": 0.0,
        "wrap": True,
        "animation_in": "none",
        "animation_out": "none",
    },
}


def get_campaign_presets() -> Dict[str, Dict[str, Any]]:
    """Return all campaign styling profiles."""
    return CAMPAIGN_PRESETS


def parse_srt_timestamp(ts: str) -> Optional[float]:
    """
    Parse an SRT timestamp (HH:MM:SS,mmm or HH:MM:SS.mmm or MM:SS,mmm) into seconds.
    Returns None if malformed.
    """
    if not ts:
        return None
    clean = ts.strip().replace(".", ",")
    # Match standard HH:MM:SS,mmm
    m = re.match(r"^(\d{1,2}):(\d{2}):(\d{2}),(\d{1,3})$", clean)
    if m:
        h, mn, s, ms = m.groups()
        ms_padded = ms.ljust(3, "0")[:3]
        return int(h) * 3600 + int(mn) * 60 + int(s) + int(ms_padded) / 1000.0

    # Match MM:SS,mmm
    m2 = re.match(r"^(\d{1,2}):(\d{2}),(\d{1,3})$", clean)
    if m2:
        mn, s, ms = m2.groups()
        ms_padded = ms.ljust(3, "0")[:3]
        return int(mn) * 60 + int(s) + int(ms_padded) / 1000.0

    return None


def format_srt_timestamp(seconds: float) -> str:
    """Format seconds into standard SRT timestamp HH:MM:SS,mmm."""
    if seconds < 0:
        seconds = 0.0
    total_ms = int(round(seconds * 1000))
    hours = total_ms // 3600000
    rem = total_ms % 3600000
    minutes = rem // 60000
    rem = rem % 60000
    secs = rem // 1000
    ms = rem % 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def parse_srt_to_text_elements(
    srt_content: str,
    track_id: str = "track_txt_1",
    offset_seconds: float = 0.0,
    style_preset: str = "social_bold",
) -> List[Dict[str, Any]]:
    """
    Parse SRT subtitle content into non-destructive EditorTextElement instances.
    Safely skips empty, unparseable, or malformed entries.
    """
    if not srt_content or not srt_content.strip():
        return []

    # Get styling template
    preset_cfg = CAMPAIGN_PRESETS.get(style_preset, CAMPAIGN_PRESETS["social_bold"])

    # Normalize line endings
    normalized = re.sub(r"\r\n|\r", "\n", srt_content.strip())
    # Split blocks separated by double (or more) newlines
    blocks = re.split(r"\n\s*\n", normalized)

    elements: List[Dict[str, Any]] = []

    for block in blocks:
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        if not lines:
            continue

        # Look for time arrow line
        time_line_idx = -1
        for i, line in enumerate(lines):
            if "-->" in line:
                time_line_idx = i
                break

        if time_line_idx == -1:
            continue

        time_line = lines[time_line_idx]
        parts = time_line.split("-->")
        if len(parts) != 2:
            continue

        t_start = parse_srt_timestamp(parts[0].strip())
        t_end = parse_srt_timestamp(parts[1].strip())
        if t_start is None or t_end is None or t_end <= t_start:
            continue

        # Text lines are everything following the timestamp line
        text_lines = lines[time_line_idx + 1:]
        raw_text = "\n".join(text_lines).strip()
        if not raw_text:
            continue

        # Clean HTML/XML tags from text for safe rendering
        clean_text = re.sub(r"<[^>]+>", "", raw_text).strip()
        if not clean_text:
            continue

        # Cap text length to prevent memory abuse
        clean_text = clean_text[:1200]

        start_time = round(t_start + max(0.0, offset_seconds), 3)
        duration = round(max(0.1, t_end - t_start), 3)

        elem_id = f"txt_{uuid.uuid4().hex[:12]}"
        element = {
            "element_id": elem_id,
            "element_type": "caption",
            "text": clean_text,
            "timeline_start": start_time,
            "duration": duration,
            "track_id": track_id,
            "font_family": preset_cfg.get("font_family", "Arial, sans-serif"),
            "font_size": preset_cfg.get("font_size", 36),
            "font_weight": preset_cfg.get("font_weight", "bold"),
            "italic": preset_cfg.get("italic", False),
            "color": preset_cfg.get("color", "#FFFFFF"),
            "opacity": preset_cfg.get("opacity", 1.0),
            "background_color": preset_cfg.get("background_color", "#000000"),
            "background_opacity": preset_cfg.get("background_opacity", 0.0),
            "outline_color": preset_cfg.get("outline_color", "#000000"),
            "outline_width": preset_cfg.get("outline_width", 3),
            "shadow_color": preset_cfg.get("shadow_color", "#000000"),
            "shadow_blur": preset_cfg.get("shadow_blur", 4),
            "shadow_x": preset_cfg.get("shadow_x", 2),
            "shadow_y": preset_cfg.get("shadow_y", 2),
            "alignment": preset_cfg.get("alignment", "center"),
            "vertical_alignment": preset_cfg.get("vertical_alignment", "bottom"),
            "position_x": preset_cfg.get("position_x", 0.0),
            "position_y": preset_cfg.get("position_y", 0.0),
            "scale": preset_cfg.get("scale", 1.0),
            "rotation": preset_cfg.get("rotation", 0.0),
            "max_width": None,
            "wrap": preset_cfg.get("wrap", True),
            "animation_in": preset_cfg.get("animation_in", "none"),
            "animation_out": preset_cfg.get("animation_out", "none"),
            "style_preset": style_preset,
        }
        elements.append(element)

    return elements


def export_text_elements_to_srt(text_elements: List[Dict[str, Any]]) -> str:
    """
    Format timeline text elements into standard SRT subtitle content.
    Sorts elements by timeline_start and numbers them sequentially.
    """
    if not text_elements:
        return ""

    # Sort elements chronologically
    sorted_elems = sorted(
        [e for e in text_elements if (e.get("text") or "").strip()],
        key=lambda x: (float(x.get("timeline_start", 0.0)), float(x.get("duration", 0.0))),
    )

    lines: List[str] = []
    for idx, elem in enumerate(sorted_elems, start=1):
        t_start = float(elem.get("timeline_start", 0.0))
        dur = float(elem.get("duration", 1.0))
        t_end = t_start + dur

        start_str = format_srt_timestamp(t_start)
        end_str = format_srt_timestamp(t_end)
        text_content = str(elem.get("text", "")).strip()

        lines.append(f"{idx}\n{start_str} --> {end_str}\n{text_content}\n")

    return "\n".join(lines).strip() + "\n" if lines else ""


def split_text_element(
    element: Dict[str, Any],
    playhead_seconds: float,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Split a timed text/caption element at playhead_seconds.
    Distributes text words proportionally across the split boundaries.
    """
    t_start = float(element["timeline_start"])
    dur = float(element["duration"])
    t_end = t_start + dur

    min_step = 0.05
    if playhead_seconds <= t_start + min_step or playhead_seconds >= t_end - min_step:
        raise EditorError(
            code="SPLIT_BOUNDARY_TOO_CLOSE",
            message=f"Playhead is too close to caption boundary (minimum {min_step}s).",
            action="Position playhead farther inside the caption interval.",
        )

    delta = playhead_seconds - t_start
    dur_b = t_end - playhead_seconds

    # Divide text across the two parts based on time ratio
    raw_text = str(element.get("text", "")).strip()
    words = raw_text.split()
    if len(words) > 1:
        ratio = delta / dur
        split_idx = max(1, min(len(words) - 1, int(round(len(words) * ratio))))
        text_a = " ".join(words[:split_idx])
        text_b = " ".join(words[split_idx:])
    else:
        text_a = raw_text
        text_b = raw_text

    elem_a = dict(element)
    elem_a["duration"] = round(delta, 3)
    elem_a["text"] = text_a

    elem_b = dict(element)
    elem_b["element_id"] = f"txt_{uuid.uuid4().hex[:12]}"
    elem_b["timeline_start"] = round(playhead_seconds, 3)
    elem_b["duration"] = round(dur_b, 3)
    elem_b["text"] = text_b

    return elem_a, elem_b


def merge_text_elements(
    element_a: Dict[str, Any],
    element_b: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Merge two text/caption elements into a single element spanning their combined interval.
    Concatenates text and preserves primary styling.
    """
    start_a = float(element_a.get("timeline_start", 0.0))
    end_a = start_a + float(element_a.get("duration", 0.0))

    start_b = float(element_b.get("timeline_start", 0.0))
    end_b = start_b + float(element_b.get("duration", 0.0))

    new_start = min(start_a, start_b)
    new_end = max(end_a, end_b)
    new_dur = round(max(0.1, new_end - new_start), 3)

    # Order text by start time
    if start_a <= start_b:
        text_1 = str(element_a.get("text", "")).strip()
        text_2 = str(element_b.get("text", "")).strip()
    else:
        text_1 = str(element_b.get("text", "")).strip()
        text_2 = str(element_a.get("text", "")).strip()

    merged_text = f"{text_1} {text_2}".strip()

    merged = dict(element_a)
    merged["timeline_start"] = round(new_start, 3)
    merged["duration"] = new_dur
    merged["text"] = merged_text
    return merged


def generate_captions_from_job_transcript(
    job_id: str,
    track_id: str = "track_txt_1",
    style_preset: str = "social_bold",
) -> List[Dict[str, Any]]:
    """
    Generate non-destructive EditorTextElement captions directly from an AI job's
    existing Whisper transcript segments without re-running transcription.
    """
    import json
    from app.storage import get_job
    from app.jobs import get_job_dir

    clean_job_id = "".join(c for c in job_id if c.isalnum() or c in ("_", "-"))
    job_record = get_job(clean_job_id)
    if not job_record:
        raise EditorError(
            code="JOB_NOT_FOUND",
            message=f"Source AI Job '{clean_job_id}' not found.",
            action="Check job ID and verify the project was created from an existing AI job.",
        )

    # Check transcript.json on disk
    job_dir = get_job_dir(clean_job_id)
    transcript_file = job_dir / "transcript.json"

    segments = []
    if transcript_file.exists():
        try:
            with open(transcript_file, "r", encoding="utf-8") as f:
                tdata = json.load(f)
            segments = tdata.get("segments", [])
        except Exception as exc:
            logger.warning(f"Could not read transcript.json: {exc}")

    # Fallback: check transcript_summary_json in database
    if not segments and job_record.get("transcript_summary_json"):
        try:
            sdata = json.loads(job_record["transcript_summary_json"])
            segments = sdata.get("segments", [])
        except Exception:
            segments = []

    if not segments:
        raise EditorError(
            code="TRANSCRIPT_NOT_AVAILABLE",
            message=f"No AI transcript segments are available for job '{clean_job_id}'.",
            action="Run AI transcription on this video before generating captions.",
        )

    preset_cfg = CAMPAIGN_PRESETS.get(style_preset, CAMPAIGN_PRESETS["social_bold"])
    elements: List[Dict[str, Any]] = []

    for seg in segments:
        t_start = float(seg.get("start", 0.0))
        t_end = float(seg.get("end", 0.0))
        text = str(seg.get("text", "")).strip()

        if not text or t_end <= t_start:
            continue

        clean_text = text[:1200]
        duration = round(max(0.1, t_end - t_start), 3)

        elem_id = f"txt_{uuid.uuid4().hex[:12]}"
        element = {
            "element_id": elem_id,
            "element_type": "caption",
            "text": clean_text,
            "timeline_start": round(t_start, 3),
            "duration": duration,
            "track_id": track_id,
            "font_family": preset_cfg.get("font_family", "Arial, sans-serif"),
            "font_size": preset_cfg.get("font_size", 36),
            "font_weight": preset_cfg.get("font_weight", "bold"),
            "italic": preset_cfg.get("italic", False),
            "color": preset_cfg.get("color", "#FFFFFF"),
            "opacity": preset_cfg.get("opacity", 1.0),
            "background_color": preset_cfg.get("background_color", "#000000"),
            "background_opacity": preset_cfg.get("background_opacity", 0.0),
            "outline_color": preset_cfg.get("outline_color", "#000000"),
            "outline_width": preset_cfg.get("outline_width", 3),
            "shadow_color": preset_cfg.get("shadow_color", "#000000"),
            "shadow_blur": preset_cfg.get("shadow_blur", 4),
            "shadow_x": preset_cfg.get("shadow_x", 2),
            "shadow_y": preset_cfg.get("shadow_y", 2),
            "alignment": preset_cfg.get("alignment", "center"),
            "vertical_alignment": preset_cfg.get("vertical_alignment", "bottom"),
            "position_x": preset_cfg.get("position_x", 0.0),
            "position_y": preset_cfg.get("position_y", 0.0),
            "scale": preset_cfg.get("scale", 1.0),
            "rotation": preset_cfg.get("rotation", 0.0),
            "max_width": None,
            "wrap": preset_cfg.get("wrap", True),
            "animation_in": preset_cfg.get("animation_in", "none"),
            "animation_out": preset_cfg.get("animation_out", "none"),
            "style_preset": style_preset,
        }
        elements.append(element)

    return elements
