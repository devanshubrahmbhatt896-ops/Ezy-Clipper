import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.config import settings


def format_srt_timestamp(seconds: float) -> str:
    """
    Format seconds into SRT timestamp format: HH:MM:SS,mmm
    Example: 83.456 -> 00:01:23,456
    """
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


def format_ass_timestamp(seconds: float) -> str:
    """
    Format seconds into ASS timestamp format: H:MM:SS.cc
    Example: 83.456 -> 0:01:23.46 (centiseconds)
    """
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


def escape_ass_text(text: str) -> str:
    """
    Escape special ASS formatting characters in subtitle text.
    ASS uses { } for override tags and \\N for linebreaks.
    """
    if not text:
        return ""
    # Strip unnecessary leading/trailing whitespace
    cleaned = text.strip()
    # Replace backslashes first
    cleaned = cleaned.replace("\\", r"\\")
    # Escape curly braces which denote override tags
    cleaned = cleaned.replace("{", r"\{").replace("}", r"\}")
    # Replace newlines with ASS newline tag \N
    cleaned = re.sub(r"\r?\n", r"\\N", cleaned)
    return cleaned


def escape_srt_text(text: str) -> str:
    """
    Clean and escape subtitle text for SRT output.
    """
    if not text:
        return ""
    cleaned = text.strip()
    # Normalize internal line endings
    cleaned = re.sub(r"\r?\n", "\n", cleaned)
    return cleaned


def filter_and_rebase_segments(
    segments: List[Dict[str, Any]],
    clip_start: float,
    clip_end: float,
) -> List[Dict[str, Any]]:
    """
    Extract segments overlapping [clip_start, clip_end], convert to relative timestamps
    starting at 0.0, and clamp to the clip duration.
    Discards invalid or empty segments.
    """
    clip_duration = clip_end - clip_start
    if clip_duration <= 0:
        return []

    rebased: List[Dict[str, Any]] = []
    for seg in segments:
        seg_start = float(seg.get("start", 0.0))
        seg_end = float(seg.get("end", 0.0))
        raw_text = str(seg.get("text", "")).strip()

        # Must have text and overlap with the clip window
        if not raw_text or seg_end <= clip_start or seg_start >= clip_end:
            continue

        rel_start = max(0.0, seg_start - clip_start)
        rel_end = min(clip_duration, seg_end - clip_start)

        # Discard segments with zero or inverted duration
        if rel_end <= rel_start:
            continue

        rebased.append(
            {
                "id": len(rebased) + 1,
                "start": round(rel_start, 3),
                "end": round(rel_end, 3),
                "text": raw_text,
            }
        )

    return rebased


def generate_srt_content(rebased_segments: List[Dict[str, Any]]) -> str:
    """
    Generate valid SRT subtitle file content from rebased segments.
    """
    lines: List[str] = []
    for idx, seg in enumerate(rebased_segments, start=1):
        start_ts = format_srt_timestamp(seg["start"])
        end_ts = format_srt_timestamp(seg["end"])
        text = escape_srt_text(seg["text"])
        lines.append(f"{idx}\n{start_ts} --> {end_ts}\n{text}\n")
    return "\n".join(lines).strip() + "\n" if lines else ""


def get_ass_style_config(
    style: str,
    aspect_ratio: str = "9:16",
) -> Dict[str, Any]:
    """
    Retrieve typography, colors, and margins for the specified caption preset and aspect ratio.
    """
    style_key = style.lower().strip()
    if style_key not in settings.ALLOWED_CAPTION_STYLES:
        style_key = "clean"

    # Screen resolution coordinate space for ASS PlayRes
    if aspect_ratio == "1:1":
        play_res_x = 720
        play_res_y = 720
        default_margin_v = 48
    elif aspect_ratio == "16:9":
        play_res_x = 1280
        play_res_y = 720
        default_margin_v = 40
    else:  # 9:16 default
        play_res_x = 720
        play_res_y = 1280
        default_margin_v = 120  # Safe above bottom UI bars in vertical videos

    if style_key == "bold":
        return {
            "play_res_x": play_res_x,
            "play_res_y": play_res_y,
            "font_name": "Arial",
            "font_size": 34 if aspect_ratio == "9:16" else 28,
            "primary_color": "&H0000FFFF",  # Bright yellow in BGR hex
            "outline_color": "&H00000000",  # Opaque black
            "back_color": "&H80000000",     # Semi-transparent shadow
            "bold": 1,
            "italic": 0,
            "outline": 3,
            "shadow": 2,
            "alignment": 2,  # Bottom Center (standard numpad 2)
            "margin_l": 24,
            "margin_r": 24,
            "margin_v": default_margin_v + 10,
        }
    elif style_key == "minimal":
        return {
            "play_res_x": play_res_x,
            "play_res_y": play_res_y,
            "font_name": "Arial",
            "font_size": 24 if aspect_ratio == "9:16" else 20,
            "primary_color": "&H00F5F5F5",  # Soft white
            "outline_color": "&H001A1A1A",  # Dark grey outline
            "back_color": "&H60000000",
            "bold": 0,
            "italic": 0,
            "outline": 1,
            "shadow": 0,
            "alignment": 2,
            "margin_l": 20,
            "margin_r": 20,
            "margin_v": default_margin_v - 10,
        }
    else:  # clean
        return {
            "play_res_x": play_res_x,
            "play_res_y": play_res_y,
            "font_name": "Arial",
            "font_size": 28 if aspect_ratio == "9:16" else 24,
            "primary_color": "&H00FFFFFF",  # Pure white
            "outline_color": "&H00000000",  # Black outline
            "back_color": "&H80000000",     # Shadow
            "bold": 1,
            "italic": 0,
            "outline": 2,
            "shadow": 1,
            "alignment": 2,
            "margin_l": 20,
            "margin_r": 20,
            "margin_v": default_margin_v,
        }


def generate_ass_content(
    rebased_segments: List[Dict[str, Any]],
    style: str = "clean",
    aspect_ratio: str = "9:16",
) -> str:
    """
    Generate Advanced SubStation Alpha (.ass) content with stylized headings and events.
    """
    cfg = get_ass_style_config(style=style, aspect_ratio=aspect_ratio)

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {cfg['play_res_x']}
PlayResY: {cfg['play_res_y']}
ScaledBorderAndShadow: yes
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{cfg['font_name']},{cfg['font_size']},{cfg['primary_color']},&H000000FF,{cfg['outline_color']},{cfg['back_color']},{cfg['bold']},{cfg['italic']},0,0,100,100,0,0,1,{cfg['outline']},{cfg['shadow']},{cfg['alignment']},{cfg['margin_l']},{cfg['margin_r']},{cfg['margin_v']},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    dialogues: List[str] = []
    for seg in rebased_segments:
        start_ts = format_ass_timestamp(seg["start"])
        end_ts = format_ass_timestamp(seg["end"])
        text = escape_ass_text(seg["text"])
        dialogues.append(
            f"Dialogue: 0,{start_ts},{end_ts},Default,,0,0,0,,{text}"
        )

    return header + "\n".join(dialogues) + ("\n" if dialogues else "")


def atomic_write_file(target_path: Path, content: str, encoding: str = "utf-8"):
    """
    Write content atomically using a temporary file in the same directory,
    ensuring readers never observe partial or corrupt files.
    """
    target_path.parent.mkdir(parents=True, exist_ok=True)
    temp_file = target_path.with_name(f"{target_path.name}.tmp_{os.getpid()}")
    try:
        with open(temp_file, "w", encoding=encoding, newline="\n") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_file, target_path)
    finally:
        if temp_file.exists():
            try:
                temp_file.unlink()
            except OSError:
                pass


def generate_clip_captions(
    segments: List[Dict[str, Any]],
    clip_start: float,
    clip_end: float,
    output_dir: Path,
    aspect_ratio: str = "9:16",
    style: str = "clean",
) -> Dict[str, Any]:
    """
    Generate SRT and ASS subtitle files for a clip range from transcript segments.
    Writes files atomically into output_dir.
    Returns dictionary with file paths and metadata.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    srt_path = output_dir / "captions.srt"
    ass_path = output_dir / "captions.ass"

    if style.lower().strip() == "none":
        return {
            "has_captions": False,
            "srt_path": None,
            "ass_path": None,
            "segment_count": 0,
            "style": "none",
        }

    rebased = filter_and_rebase_segments(segments, clip_start, clip_end)

    if not rebased:
        return {
            "has_captions": False,
            "srt_path": None,
            "ass_path": None,
            "segment_count": 0,
            "style": style,
        }

    srt_content = generate_srt_content(rebased)
    ass_content = generate_ass_content(rebased, style=style, aspect_ratio=aspect_ratio)

    atomic_write_file(srt_path, srt_content)
    atomic_write_file(ass_path, ass_content)

    return {
        "has_captions": True,
        "srt_path": srt_path,
        "ass_path": ass_path,
        "segment_count": len(rebased),
        "style": style,
    }
