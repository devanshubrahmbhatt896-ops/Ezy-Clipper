"""
Phase 13: Multitrack Video Composition and Final Video Rendering Service.

Provides:
- Comprehensive timeline composition validation.
- Multiple video track layering (z-order compositing and sequential cuts).
- Timeline gaps handled via black canvas generator.
- Multiple audio track mixing with per-track and per-clip mute/volume controls.
- Font resolution and styled ASS caption burn-in with campaign presets.
- NVENC hardware encoding with safe CPU fallback.
- Bounded memory execution with cancellable FFmpeg subprocesses.
- Atomic output finalization and SQLite state synchronization.
"""

import json
import logging
import math
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from app.cancellation import JobCancelledError, cancellation_registry, run_cancellable_subprocess
from app.config import settings
from app.editor import (
    build_color_filter_string,
    build_effects_filter_string,
    build_keyframe_ffmpeg_expr,
)
from app.hardware import check_nvenc_usable
from app.media import probe_video
from app.render import is_nvenc_specific_error, build_encoder_video_args
from app.storage import (
    get_db,
    get_editor_project,
    get_editor_render_job,
    update_editor_render_job,
)

logger = logging.getLogger("ezy_clipper.composition")

# Active render worker mutexes to prevent duplicate execution of the same render ID
_render_locks: Dict[str, threading.Lock] = {}
_render_locks_guard = threading.Lock()


def get_render_lock(render_id: str) -> threading.Lock:
    clean_id = re.sub(r"[^a-zA-Z0-9_\-]", "", render_id)
    with _render_locks_guard:
        if clean_id not in _render_locks:
            _render_locks[clean_id] = threading.Lock()
        return _render_locks[clean_id]


class CompositionError(Exception):
    """Specific error during multitrack timeline composition or final rendering."""
    def __init__(self, code: str, message: str, action: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.action = action


def to_ass_color_with_alpha(color_hex: Optional[str], opacity: float = 1.0, default: str = "&H00FFFFFF&") -> str:
    """
    Convert CSS hex color string (#RRGGBB) and opacity fraction (0.0-1.0)
    to ASS &HAABBGGRR& format.
    Notice in ASS: alpha 00 = completely opaque, FF = completely transparent.
    """
    if not color_hex:
        return default
    s = str(color_hex).strip()
    if s.startswith("&H"):
        return s.rstrip("&") + "&"
    if s.startswith("#"):
        hex_val = s[1:]
        if len(hex_val) == 6:
            r, g, b = hex_val[0:2], hex_val[2:4], hex_val[4:6]
            # Convert opacity 0.0-1.0 to ASS alpha (0 = opaque, 255 = transparent)
            clamped_opacity = max(0.0, min(1.0, float(opacity)))
            ass_alpha = int(round((1.0 - clamped_opacity) * 255))
            return f"&H{ass_alpha:02X}{b.upper()}{g.upper()}{r.upper()}&"
        elif len(hex_val) == 8:
            r, g, b, a_hex = hex_val[0:2], hex_val[2:4], hex_val[4:6], hex_val[6:8]
            # Original hex alpha 00=transparent, FF=opaque -> invert for ASS
            orig_alpha_frac = int(a_hex, 16) / 255.0
            combined_opacity = max(0.0, min(1.0, orig_alpha_frac * float(opacity)))
            ass_alpha = int(round((1.0 - combined_opacity) * 255))
            return f"&H{ass_alpha:02X}{b.upper()}{g.upper()}{r.upper()}&"
    return default


def format_ass_time(seconds: float) -> str:
    """Format seconds into ASS timestamp H:MM:SS.cc"""
    if seconds < 0:
        seconds = 0.0
    total_cs = int(round(seconds * 100))
    hours = total_cs // 360000
    rem = total_cs % 360000
    minutes = rem // 6000
    rem = rem % 6000
    secs = rem // 100
    cs = rem % 100
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def clean_ass_font_name(font_family: Optional[str]) -> str:
    """Extract primary font family name suitable for ASS Fontname parameter."""
    if not font_family:
        return "Arial"
    # Take first item before comma
    first = font_family.split(",")[0].strip().strip('"').strip("'")
    # Strip generic CSS fallbacks
    if first.lower() in ("sans-serif", "serif", "monospace", "cursive", "fantasy"):
        return "Arial" if "sans" in first.lower() else "Georgia"
    return first or "Arial"


def validate_composition_request(
    project_id: str,
    expected_version: int,
    settings_dict: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Validate that project exists, version matches, media assets exist on disk,
    clips have valid boundaries, and sufficient disk space exists.
    Returns validated project model.
    """
    clean_proj_id = re.sub(r"[^a-zA-Z0-9_\-]", "", project_id)
    project = get_editor_project(clean_proj_id)
    if not project:
        raise CompositionError(
            code="PROJECT_NOT_FOUND",
            message=f"Editor project '{clean_proj_id}' does not exist.",
            action="Verify project ID and select a valid project.",
        )

    current_version = int(project.get("version", 1))
    if current_version != int(expected_version):
        raise CompositionError(
            code="VERSION_CONFLICT",
            message=f"Project version mismatch (expected {expected_version}, current {current_version}).",
            action="Save or refresh the project before rendering.",
        )

    clips = project.get("clips", [])
    text_elements = project.get("text_elements", [])

    if not clips and not text_elements:
        raise CompositionError(
            code="EMPTY_TIMELINE",
            message="Timeline contains no video, audio, or text elements to render.",
            action="Add media clips to the timeline before rendering.",
        )

    # Validate media assets in pool
    media_pool = {m["source_id"]: m for m in project.get("media_pool", [])}

    for clip in clips:
        source_id = clip.get("source_id")
        if not source_id or source_id not in media_pool:
            raise CompositionError(
                code="MISSING_MEDIA_ASSET",
                message=f"Clip '{clip.get('name', 'unnamed')}' references missing source asset '{source_id}'.",
                action="Import or restore the missing media file to the project pool.",
            )

        asset = media_pool[source_id]
        f_path = Path(asset.get("file_path", ""))
        if not f_path.exists() or not f_path.is_file() or f_path.stat().st_size == 0:
            raise CompositionError(
                code="SOURCE_FILE_NOT_FOUND",
                message=f"Source media file '{f_path.name}' is missing from storage.",
                action="Re-upload or restore the media file and try again.",
            )

        # Validate clip boundaries
        t_start = float(clip.get("timeline_start", 0.0))
        t_dur = float(clip.get("duration", 0.0))
        s_start = float(clip.get("source_start", 0.0))
        s_end = float(clip.get("source_end", 0.0))

        if t_start < 0.0 or t_dur <= 0.0:
            raise CompositionError(
                code="INVALID_TIMELINE_COORDINATES",
                message=f"Clip '{clip.get('name')}' has invalid timeline coordinates (start: {t_start}, duration: {t_dur}).",
                action="Adjust clip placement on the timeline.",
            )

        if s_start < 0.0 or s_end <= s_start:
            raise CompositionError(
                code="INVALID_SOURCE_BOUNDS",
                message=f"Clip '{clip.get('name')}' has invalid source bounds (in: {s_start}, out: {s_end}).",
                action="Adjust clip trim boundaries.",
            )

    # Validate storage volume has enough space
    settings.EDITOR_EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        usage = shutil.disk_usage(settings.EDITOR_EXPORTS_DIR)
        # Require at least 50 MB free space
        if usage.free < 50 * 1024 * 1024:
            raise CompositionError(
                code="INSUFFICIENT_DISK_SPACE",
                message=f"Insufficient free disk space for rendering ({usage.free // (1024*1024)} MB available).",
                action="Free up disk space on the storage volume before exporting.",
            )
    except CompositionError:
        raise
    except Exception as exc:
        logger.warning(f"Could not check disk usage: {exc}")

    return project


def calculate_composition_duration(project: Dict[str, Any]) -> float:
    """Calculate overall timeline duration based on clips and text overlays."""
    max_time = 0.0
    for clip in project.get("clips", []):
        end = float(clip.get("timeline_start", 0.0)) + float(clip.get("duration", 0.0))
        if end > max_time:
            max_time = end

    for txt in project.get("text_elements", []):
        end = float(txt.get("timeline_start", 0.0)) + float(txt.get("duration", 0.0))
        if end > max_time:
            max_time = end

    return round(max(0.5, max_time), 3)


def generate_composition_ass_script(
    text_elements: List[Dict[str, Any]],
    width: int,
    height: int,
    output_path: Path,
) -> bool:
    """
    Generate a full-featured ASS subtitle script for burning styled captions and text overlays.
    Preserves campaign presets, typography, colors, pill backgrounds, outlines, and positions.
    """
    valid_elements = [t for t in text_elements if str(t.get("text", "")).strip() and float(t.get("duration", 0)) > 0]
    if not valid_elements:
        return False

    valid_elements.sort(key=lambda x: float(x.get("timeline_start", 0.0)))

    # Compute ASS header
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "ScaledBorderAndShadow: yes",
        "WrapStyle: 0",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
    ]

    # Generate distinct styles per element to faithfully reproduce custom typography
    styles_added = set()
    events = []

    for idx, elem in enumerate(valid_elements):
        style_name = f"Style_{idx}"
        font_name = clean_ass_font_name(elem.get("font_family"))
        # Scale font size proportionally to 1080p canvas baseline
        raw_size = int(elem.get("font_size", 36))
        scaled_size = max(12, int(round(raw_size * (height / 1920.0) if height >= width else raw_size * (height / 1080.0))))

        primary_col = to_ass_color_with_alpha(elem.get("color", "#FFFFFF"), elem.get("opacity", 1.0))
        outline_col = to_ass_color_with_alpha(elem.get("outline_color", "#000000"), 1.0)

        # Background pill support
        bg_opacity = float(elem.get("background_opacity", 0.0))
        bg_color = elem.get("background_color", "#000000")
        border_style = 3 if bg_opacity > 0.05 else 1
        back_col = to_ass_color_with_alpha(bg_color, bg_opacity) if bg_opacity > 0.05 else to_ass_color_with_alpha(elem.get("shadow_color", "#000000"), 0.8)

        bold = -1 if str(elem.get("font_weight", "bold")).lower() in ("bold", "700", "800", "900") else 0
        italic = -1 if elem.get("italic") else 0
        outline = max(0, int(elem.get("outline_width", 2)))
        shadow = max(0, int(elem.get("shadow_blur", 2)))

        # Alignment
        h_align = str(elem.get("alignment", "center")).lower()
        v_align = str(elem.get("vertical_alignment", "bottom")).lower()

        # ASS alignment mapping (1-9 numeric keypad)
        if v_align == "top":
            align_num = 7 if h_align == "left" else (9 if h_align == "right" else 8)
        elif v_align == "center" or v_align == "middle":
            align_num = 4 if h_align == "left" else (6 if h_align == "right" else 5)
        else:  # bottom
            align_num = 1 if h_align == "left" else (3 if h_align == "right" else 2)

        margin_l = max(20, int(width * 0.05))
        margin_r = max(20, int(width * 0.05))
        margin_v = max(30, int(height * 0.06))

        lines.append(
            f"Style: {style_name},{font_name},{scaled_size},{primary_col},&H000000FF&,{outline_col},{back_col},{bold},{italic},0,0,100,100,0,0,{border_style},{outline},{shadow},{align_num},{margin_l},{margin_r},{margin_v},1"
        )

        # Event dialogue line
        t_start = format_ass_time(float(elem.get("timeline_start", 0.0)))
        t_end = format_ass_time(float(elem.get("timeline_start", 0.0)) + float(elem.get("duration", 3.0)))

        raw_text = str(elem.get("text", "")).strip()
        # Clean and escape ASS characters
        escaped_text = raw_text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")
        escaped_text = re.sub(r"\r?\n", r"\\N", escaped_text)

        # Baseline center anchor in ASS pixels (matches frontend center-relative coordinate space)
        center_x = width // 2
        center_y = height // 2
        pos_x = float(elem.get("position_x", 0.0))
        pos_y = float(elem.get("position_y", 0.0))

        kfs = elem.get("keyframes", [])
        kfs_pos = [k for k in kfs if k.get("property") in ("position_x", "position_y")]
        kfs_op = [k for k in kfs if k.get("property") == "opacity"]

        anim_tags = []
        if len(kfs_pos) >= 2:
            kfs_x = sorted([k for k in kfs if k.get("property") == "position_x"], key=lambda k: float(k.get("time_offset", 0.0)))
            kfs_y = sorted([k for k in kfs if k.get("property") == "position_y"], key=lambda k: float(k.get("time_offset", 0.0)))
            k0_x = kfs_x[0] if kfs_x else {"time_offset": 0.0, "value": pos_x}
            k1_x = kfs_x[-1] if kfs_x else {"time_offset": float(elem.get("duration", 3.0)), "value": pos_x}
            k0_y = kfs_y[0] if kfs_y else {"time_offset": 0.0, "value": pos_y}
            k1_y = kfs_y[-1] if kfs_y else {"time_offset": float(elem.get("duration", 3.0)), "value": pos_y}

            t1_ms = int(round(min(float(k0_x.get("time_offset", 0.0)), float(k0_y.get("time_offset", 0.0))) * 1000))
            t2_ms = int(round(max(float(k1_x.get("time_offset", 1.0)), float(k1_y.get("time_offset", 1.0))) * 1000))
            x1 = int(round(center_x + float(k0_x.get("value", pos_x))))
            y1 = int(round(center_y + float(k0_y.get("value", pos_y))))
            x2 = int(round(center_x + float(k1_x.get("value", pos_x))))
            y2 = int(round(center_y + float(k1_y.get("value", pos_y))))
            anim_tags.append(f"\\an5\\move({x1},{y1},{x2},{y2},{t1_ms},{t2_ms})")
        else:
            final_x = int(round(center_x + pos_x))
            final_y = int(round(center_y + pos_y))
            anim_tags.append(f"\\an5\\pos({final_x},{final_y})")

        if len(kfs_op) >= 2:
            sorted_op = sorted(kfs_op, key=lambda k: float(k.get("time_offset", 0.0)))
            k0 = sorted_op[0]
            k1 = sorted_op[-1]
            t1_ms = int(round(float(k0.get("time_offset", 0.0)) * 1000))
            t2_ms = int(round(float(k1.get("time_offset", 1.0)) * 1000))
            a0 = int(round((1.0 - max(0.0, min(1.0, float(k0.get("value", 1.0))))) * 255))
            a1 = int(round((1.0 - max(0.0, min(1.0, float(k1.get("value", 1.0))))) * 255))
            anim_tags.append(f"\\alpha&H{a0:02X}&\\t({t1_ms},{t2_ms},\\alpha&H{a1:02X}&)")

        pos_tag = f"{{{''.join(anim_tags)}}}" if anim_tags else ""

        events.append(f"Dialogue: 0,{t_start},{t_end},{style_name},,0,0,0,,{pos_tag}{escaped_text}")

    lines.append("")
    lines.append("[Events]")
    lines.append("Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text")
    lines.extend(events)

    content = "\n".join(lines) + "\n"
    output_path.write_text(content, encoding="utf-8-sig")
    return True


def execute_multitrack_render(
    render_id: str,
    project_id: str,
    expected_version: int,
    settings_dict: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Main background rendering worker.
    Constructs multitrack video/audio filter graph, executes FFmpeg cancellably,
    and atomically finalizes output MP4 file.
    """
    clean_render_id = re.sub(r"[^a-zA-Z0-9_\-]", "", render_id)
    clean_proj_id = re.sub(r"[^a-zA-Z0-9_\-]", "", project_id)

    lock = get_render_lock(clean_render_id)
    if not lock.acquire(blocking=False):
        logger.warning(f"Render lock already held for {clean_render_id}; preventing duplicate execution.")
        return get_editor_render_job(clean_render_id)  # type: ignore[return-value]

    cancellation_registry.get_or_create_cancel_event(clean_render_id)
    workspace_dir = settings.DATA_DIR / "render_workspaces" / clean_render_id
    workspace_dir.mkdir(parents=True, exist_ok=True)

    temp_mp4 = workspace_dir / f"render_{clean_render_id}_temp.mp4"
    final_output_path = settings.EDITOR_EXPORTS_DIR / f"{clean_proj_id}_{clean_render_id}.mp4"

    try:
        # Check cancellation
        cancellation_registry.check_cancelled(clean_render_id)

        update_editor_render_job(
            render_id=clean_render_id,
            status="validating",
            stage="Validating timeline, tracks, and media assets",
            progress=0.05,
            last_checkpoint="validation_started",
        )

        project = validate_composition_request(clean_proj_id, expected_version, settings_dict)
        cancellation_registry.check_cancelled(clean_render_id)

        # Resolve output dimensions and fps
        target_w = int(settings_dict.get("width") or project.get("width", 1080))
        target_h = int(settings_dict.get("height") or project.get("height", 1920))
        target_fps = float(settings_dict.get("fps") or project.get("fps", 30.0))
        total_duration = calculate_composition_duration(project)
        audio_bitrate = str(settings_dict.get("audio_bitrate") or "192k")
        burn_captions = bool(settings_dict.get("burn_captions", True))

        # Check track and clip categorization
        tracks_by_id = {t["track_id"]: t for t in project.get("tracks", [])}
        clips = project.get("clips", [])
        media_pool = {m["source_id"]: m for m in project.get("media_pool", [])}

        video_clips: List[Dict[str, Any]] = []
        audio_clips: List[Dict[str, Any]] = []

        for clip in clips:
            track = tracks_by_id.get(clip.get("track_id", ""), {})
            track_type = track.get("track_type", "video")
            if track_type == "audio":
                audio_clips.append(clip)
            else:
                video_clips.append(clip)

        # Sort video clips by track z_order ascending, then timeline_start
        def _video_clip_sort_key(c: Dict[str, Any]) -> Tuple[int, float]:
            t = tracks_by_id.get(c.get("track_id", ""), {})
            return (int(t.get("z_order", 0)), float(c.get("timeline_start", 0.0)))

        video_clips.sort(key=_video_clip_sort_key)

        # Prepare ASS subtitles if text elements exist and burn_captions is True
        ass_path = workspace_dir / "captions.ass"
        has_captions = False
        if burn_captions:
            text_elements = project.get("text_elements", [])
            has_captions = generate_composition_ass_script(text_elements, target_w, target_h, ass_path)

        # Build FFmpeg command inputs and filter graph
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            raise CompositionError("DEPENDENCY_MISSING", "FFmpeg executable not found in PATH.", "Install FFmpeg.")

        inputs_args: List[str] = []
        filter_complex_nodes: List[str] = []

        # 1. Base video canvas node
        filter_complex_nodes.append(
            f"color=c=black:s={target_w}x{target_h}:d={total_duration:.3f}:r={target_fps:.2f}[base_canvas]"
        )

        input_idx = 0
        last_video_node = "[base_canvas]"

        # Process video clips
        for c_idx, v_clip in enumerate(video_clips):
            source_id = v_clip["source_id"]
            asset = media_pool[source_id]
            file_path = str(Path(asset["file_path"]).resolve())
            s_start = float(v_clip.get("source_start", 0.0))
            duration = float(v_clip.get("duration", 0.0))
            t_start = float(v_clip.get("timeline_start", 0.0))
            t_end = t_start + duration

            # Add input with seek for efficiency
            inputs_args.extend(["-ss", f"{s_start:.3f}", "-t", f"{duration:.3f}", "-i", file_path])
            current_input_idx = input_idx
            input_idx += 1

            # Clip transform scaling and fitting to project canvas
            clip_node = f"[clip_{c_idx}_scaled]"
            next_video_node = f"[v_mix_{c_idx}]"

            # Color adjustments, effects, transform crop, fitting mode
            color_filter = build_color_filter_string(v_clip.get("color_adjustments"))
            effects_filter = build_effects_filter_string(v_clip.get("effects"), duration=duration)
            fitting_mode = (v_clip.get("effects") or {}).get("fitting_mode", "fit")

            clip_filters: List[str] = []
            if color_filter:
                clip_filters.append(color_filter)
            if effects_filter:
                clip_filters.append(effects_filter)

            # Crop transform (clip-relative crop percentages)
            trans = v_clip.get("transform") or {}
            crop = trans.get("crop") or {}
            c_top = float(crop.get("top", 0.0))
            c_bot = float(crop.get("bottom", 0.0))
            c_left = float(crop.get("left", 0.0))
            c_right = float(crop.get("right", 0.0))
            if any(c > 0.001 for c in (c_top, c_bot, c_left, c_right)):
                w_factor = max(0.02, 1.0 - c_left - c_right)
                h_factor = max(0.02, 1.0 - c_top - c_bot)
                clip_filters.append(f"crop=w=in_w*{w_factor:.4f}:h=in_h*{h_factor:.4f}:x=in_w*{c_left:.4f}:y=in_h*{c_top:.4f}")

            if fitting_mode == "fill":
                clip_filters.append(f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,crop={target_w}:{target_h}")
            elif fitting_mode == "stretch":
                clip_filters.append(f"scale={target_w}:{target_h}")
            else:  # fit default
                clip_filters.append(f"scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2")

            # Dynamic or static scale transform animation
            kfs = v_clip.get("keyframes", [])
            scale_kfs = [k for k in kfs if k.get("property") == "scale"]
            def_scale = float(trans.get("scale", 1.0))
            if scale_kfs:
                expr_scale = build_keyframe_ffmpeg_expr(scale_kfs, "scale", timeline_start=0.0, default_value=def_scale)
                clip_filters.append(f"scale=w='trunc(iw*({expr_scale})/2)*2':h='trunc(ih*({expr_scale})/2)*2':eval=frame")
            elif abs(def_scale - 1.0) > 0.001:
                clip_filters.append(f"scale=w='trunc(iw*{def_scale:.4f}/2)*2':h='trunc(ih*{def_scale:.4f}/2)*2'")

            # Dynamic or static rotation transform animation
            rot_kfs = [k for k in kfs if k.get("property") == "rotation"]
            def_rot = float(trans.get("rotation", 0.0))
            if rot_kfs:
                expr_rot = build_keyframe_ffmpeg_expr(rot_kfs, "rotation", timeline_start=0.0, default_value=def_rot)
                clip_filters.append("format=yuva420p")
                clip_filters.append(f"rotate=a='({expr_rot})*0.0174532925':c=none:ow='hypot(iw,ih)':oh='hypot(iw,ih)'")
            elif abs(def_rot) > 0.001:
                clip_filters.append("format=yuva420p")
                rot_rad = def_rot * 0.0174532925
                clip_filters.append(f"rotate=a={rot_rad:.4f}:c=none:ow='hypot(iw,ih)':oh='hypot(iw,ih)'")

            # Dynamic or static opacity transform animation
            opac_kfs = [k for k in kfs if k.get("property") == "opacity"]
            def_opacity = float(trans.get("opacity", 1.0))
            if opac_kfs:
                expr_opac = build_keyframe_ffmpeg_expr(opac_kfs, "opacity", timeline_start=0.0, default_value=def_opacity)
                expr_opac_T = re.sub(r"\bt\b", "T", expr_opac)
                clip_filters.append("format=yuva420p")
                clip_filters.append(f"geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':a='alpha(X,Y)*({expr_opac_T})'")
            elif def_opacity < 0.999:
                clip_filters.append("format=yuva420p")
                clip_filters.append(f"colorchannelmixer=aa={def_opacity:.3f}")

            clip_filters.append("setsar=1")
            clip_filters.append(f"fps={target_fps:.2f}")

            filter_complex_nodes.append(
                f"[{current_input_idx}:v]{','.join(clip_filters)}{clip_node}"
            )

            # Keyframed or static transform positioning
            def_x = float(trans.get("position_x", 0.0))
            def_y = float(trans.get("position_y", 0.0))
            expr_x = build_keyframe_ffmpeg_expr(kfs, "position_x", t_start, default_value=def_x)
            expr_y = build_keyframe_ffmpeg_expr(kfs, "position_y", t_start, default_value=def_y)

            # Center on canvas plus animated/static offset
            if expr_x == "0.000":
                x_arg = "'(W-w)/2'"
            else:
                x_arg = f"'(W-w)/2+({expr_x})'"

            if expr_y == "0.000":
                y_arg = "'(H-h)/2'"
            else:
                y_arg = f"'(H-h)/2+({expr_y})'"

            # Overlay clip onto running canvas during [t_start, t_end]
            filter_complex_nodes.append(
                f"{last_video_node}{clip_node}overlay=x={x_arg}:y={y_arg}:enable='between(t,{t_start:.3f},{t_end:.3f})':eof_action=pass{next_video_node}"
            )
            last_video_node = next_video_node

        # Burn-in captions if present
        if has_captions:
            # Subtitles filter in ffmpeg: using relative path inside workspace avoids Windows drive colon escaping issues
            ass_filename = ass_path.name
            filter_complex_nodes.append(f"{last_video_node}subtitles={ass_filename}[v_final]")
            last_video_node = "[v_final]"

        # Process audio mixing
        audio_sources_nodes: List[str] = []

        # Audio from video clips (if track not muted and clip not muted)
        for c_idx, v_clip in enumerate(video_clips):
            t_id = v_clip.get("track_id", "")
            track = tracks_by_id.get(t_id, {})
            if track.get("muted", False) or v_clip.get("muted", False):
                continue

            asset = media_pool[v_clip["source_id"]]
            if not asset.get("has_audio", True):
                continue

            duration = float(v_clip.get("duration", 0.0))
            t_start = float(v_clip.get("timeline_start", 0.0))
            delay_ms = max(0, int(round(t_start * 1000)))
            vol = float(v_clip.get("volume", 1.0))
            if vol <= 0.0:
                continue

            v_input_idx = c_idx  # Video inputs were added in sequential order 0..len(video_clips)-1
            a_node = f"[a_v_{c_idx}]"
            a_kfs = [k for k in v_clip.get("keyframes", []) if k.get("property") == "volume"]
            if a_kfs:
                vol_expr = build_keyframe_ffmpeg_expr(a_kfs, "volume", 0.0, default_value=vol)
                vol_param = f"volume='eval=frame:volume={vol_expr}'"
            else:
                vol_param = f"volume={vol:.2f}"

            filter_complex_nodes.append(
                f"[{v_input_idx}:a]atrim=start=0:duration={duration:.3f},asetpts=PTS-STARTPTS,{vol_param},"
                f"adelay={delay_ms}|{delay_ms}{a_node}"
            )
            audio_sources_nodes.append(a_node)

        # Dedicated audio clips
        for a_idx, a_clip in enumerate(audio_clips):
            t_id = a_clip.get("track_id", "")
            track = tracks_by_id.get(t_id, {})
            if track.get("muted", False) or a_clip.get("muted", False):
                continue

            source_id = a_clip["source_id"]
            asset = media_pool[source_id]
            file_path = str(Path(asset["file_path"]).resolve())
            s_start = float(a_clip.get("source_start", 0.0))
            duration = float(a_clip.get("duration", 0.0))
            t_start = float(a_clip.get("timeline_start", 0.0))
            delay_ms = max(0, int(round(t_start * 1000)))
            vol = float(a_clip.get("volume", 1.0))
            if vol <= 0.0:
                continue

            inputs_args.extend(["-ss", f"{s_start:.3f}", "-t", f"{duration:.3f}", "-i", file_path])
            curr_a_input = input_idx
            input_idx += 1

            a_node = f"[a_track_{a_idx}]"
            a_kfs = [k for k in a_clip.get("keyframes", []) if k.get("property") == "volume"]
            if a_kfs:
                vol_expr = build_keyframe_ffmpeg_expr(a_kfs, "volume", 0.0, default_value=vol)
                vol_param = f"volume='eval=frame:volume={vol_expr}'"
            else:
                vol_param = f"volume={vol:.2f}"

            filter_complex_nodes.append(
                f"[{curr_a_input}:a]atrim=start=0:duration={duration:.3f},asetpts=PTS-STARTPTS,{vol_param},"
                f"adelay={delay_ms}|{delay_ms}{a_node}"
            )
            audio_sources_nodes.append(a_node)

        # Audio mixing or silent audio synthesis
        has_any_audio = len(audio_sources_nodes) > 0
        if has_any_audio:
            if len(audio_sources_nodes) == 1:
                filter_complex_nodes.append(f"{audio_sources_nodes[0]}aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[a_final]")
            else:
                all_a = "".join(audio_sources_nodes)
                filter_complex_nodes.append(
                    f"{all_a}amix=inputs={len(audio_sources_nodes)}:duration=longest:dropout_transition=0:normalize=0,"
                    f"aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[a_final]"
                )
        else:
            filter_complex_nodes.append(
                f"anullsrc=channel_layout=stereo:sample_rate=44100:d={total_duration:.3f}[a_final]"
            )

        filter_complex_str = ";\n".join(filter_complex_nodes)

        # Determine video encoder: NVENC vs CPU libx264
        encoder_pref = str(settings_dict.get("encoder") or "auto").strip().lower()
        use_nvenc = False
        if encoder_pref != "cpu" and getattr(settings, "ENABLE_NVENC", True):
            use_nvenc = check_nvenc_usable()

        selected_encoder = "h264_nvenc" if use_nvenc else "libx264"
        actual_encoder = selected_encoder

        def _build_cmd(enc: str) -> List[str]:
            c = [ffmpeg_bin, "-y"]
            c.extend(inputs_args)
            c.extend(["-filter_complex", filter_complex_str])
            c.extend(["-map", last_video_node, "-map", "[a_final]"])
            c.extend(build_encoder_video_args(enc))
            c.extend(["-c:a", "aac", "-b:a", audio_bitrate, "-ar", "44100"])
            c.extend(["-t", f"{total_duration:.3f}"])
            c.extend(["-movflags", "+faststart", str(temp_mp4.resolve())])
            return c

        render_timeout = max(120, int(total_duration * 10) + 60)

        update_editor_render_job(
            render_id=clean_render_id,
            status="rendering",
            stage=f"Compositing multitrack video & audio ({actual_encoder})",
            progress=0.15,
            encoder_used=actual_encoder,
            last_checkpoint="render_started",
        )

        cancellation_registry.check_cancelled(clean_render_id)

        # Execute render with fallback
        try:
            cmd = _build_cmd(selected_encoder)
            logger.info(f"Starting composition render for {clean_render_id} using {selected_encoder}")
            result = run_cancellable_subprocess(
                cmd,
                job_id=clean_render_id,
                cwd=str(workspace_dir),
                timeout=render_timeout,
                check=False,
            )

            # Check if NVENC failure happened and fallback to CPU is appropriate
            if result.returncode != 0:
                stderr_text = result.stderr or ""
                if selected_encoder == "h264_nvenc" and is_nvenc_specific_error(stderr_text):
                    logger.warning(f"NVENC render failed for {clean_render_id}. Falling back to CPU libx264. Stderr snippet: {stderr_text[:300]}")
                    if temp_mp4.exists():
                        try:
                            temp_mp4.unlink()
                        except OSError:
                            pass

                    cancellation_registry.check_cancelled(clean_render_id)
                    actual_encoder = "libx264"
                    update_editor_render_job(
                        render_id=clean_render_id,
                        status="rendering",
                        stage="NVENC failed; retrying with CPU libx264 fallback",
                        progress=0.20,
                        encoder_used="libx264",
                        last_checkpoint="cpu_fallback",
                        attempt_increment=True,
                    )

                    cpu_cmd = _build_cmd("libx264")
                    result = run_cancellable_subprocess(
                        cpu_cmd,
                        job_id=clean_render_id,
                        cwd=str(workspace_dir),
                        timeout=render_timeout,
                        check=False,
                    )

                if result.returncode != 0:
                    err_msg = (result.stderr or "FFmpeg exited with non-zero status.")[-500:]
                    raise CompositionError(
                        code="RENDER_EXECUTION_FAILED",
                        message=f"FFmpeg render failed: {err_msg}",
                        action="Check source media format, timeline gaps, or disk space.",
                    )

        except JobCancelledError:
            if temp_mp4.exists():
                try:
                    temp_mp4.unlink()
                except OSError:
                    pass
            update_editor_render_job(
                render_id=clean_render_id,
                status="cancelled",
                stage="Render cancelled by user",
                progress=0.0,
                last_checkpoint="cancelled",
            )
            raise CompositionError("JOB_CANCELLED", "Render was cancelled by user request.")

        # Finalizing stage
        update_editor_render_job(
            render_id=clean_render_id,
            status="finalizing",
            stage="Validating and finalizing output MP4 container",
            progress=0.90,
            last_checkpoint="finalizing",
        )

        if not temp_mp4.exists() or temp_mp4.stat().st_size < 1024:
            raise CompositionError(
                code="EMPTY_RENDER_OUTPUT",
                message="Render completed but output file is missing or empty.",
                action="Retry render or verify timeline clips.",
            )

        # Validate with probe_video
        probed = probe_video(temp_mp4)
        rendered_dur = float(probed.get("duration_seconds", total_duration))
        file_size = temp_mp4.stat().st_size

        # Atomic move to final exports directory
        settings.EDITOR_EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        if final_output_path.exists():
            try:
                final_output_path.unlink()
            except OSError:
                pass

        shutil.move(str(temp_mp4), str(final_output_path))

        # Mark completed in SQLite
        completed_job = update_editor_render_job(
            render_id=clean_render_id,
            status="completed",
            stage="Render completed successfully",
            progress=1.0,
            encoder_used=actual_encoder,
            output_path=str(final_output_path.resolve()),
            file_size_bytes=file_size,
            duration_seconds=rendered_dur,
            last_checkpoint="finalized",
        )

        # Clean workspace
        try:
            shutil.rmtree(workspace_dir, ignore_errors=True)
        except Exception:
            pass

        return completed_job  # type: ignore[return-value]

    except JobCancelledError:
        if temp_mp4.exists():
            try:
                temp_mp4.unlink()
            except OSError:
                pass
        update_editor_render_job(
            render_id=clean_render_id,
            status="cancelled",
            stage="Render cancelled by user",
            progress=0.0,
            last_checkpoint="cancelled",
        )
        raise CompositionError("JOB_CANCELLED", "Render was cancelled by user request.")

    except CompositionError as comp_err:
        logger.error(f"Composition error in {clean_render_id}: {comp_err.message}")
        if comp_err.code != "JOB_CANCELLED":
            update_editor_render_job(
                render_id=clean_render_id,
                status="failed",
                stage="Render failed",
                error_code=comp_err.code,
                error_message=comp_err.message,
                error_action=comp_err.action or "Review timeline and retry.",
                last_checkpoint="failed",
            )
        raise

    except Exception as exc:
        logger.exception(f"Unexpected error rendering project {clean_proj_id}: {exc}")
        update_editor_render_job(
            render_id=clean_render_id,
            status="failed",
            stage="Unexpected render failure",
            error_code="UNEXPECTED_RENDER_ERROR",
            error_message=str(exc),
            error_action="Check system logs and retry.",
            last_checkpoint="failed",
        )
        raise CompositionError(
            code="UNEXPECTED_RENDER_ERROR",
            message=f"Render encountered an unexpected error: {exc}",
            action="Retry the render.",
        )

    finally:
        try:
            if workspace_dir.exists():
                shutil.rmtree(workspace_dir, ignore_errors=True)
        except Exception:
            pass
        cancellation_registry.clear_job(clean_render_id, force=True)
        lock.release()
