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


def to_ass_color(color_str: Optional[str], default: str = "&H00FFFFFF") -> str:
    """
    Convert CSS hex or ASS color string to ASS &HAABBGGRR format.
    Accepts #RRGGBB, #RRGGBBAA, or &H...
    """
    if not color_str:
        return default
    s = str(color_str).strip()
    if s.startswith("&H"):
        return s.rstrip("&") + "&"
    if s.startswith("#"):
        hex_val = s[1:]
        if len(hex_val) == 6:
            r, g, b = hex_val[0:2], hex_val[2:4], hex_val[4:6]
            return f"&H00{b.upper()}{g.upper()}{r.upper()}&"
        elif len(hex_val) == 8:
            r, g, b, a = hex_val[0:2], hex_val[2:4], hex_val[4:6], hex_val[6:8]
            return f"&H{a.upper()}{b.upper()}{g.upper()}{r.upper()}&"
    return default


def filter_and_rebase_segments(
    segments: List[Dict[str, Any]],
    clip_start: float,
    clip_end: float,
) -> List[Dict[str, Any]]:
    """
    Extract segments overlapping [clip_start, clip_end], convert to relative timestamps
    starting at 0.0, and clamp to the clip duration.
    Rebases both segment timestamps and word-level timestamps when present.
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

        rebased_seg: Dict[str, Any] = {
            "id": len(rebased) + 1,
            "start": round(rel_start, 3),
            "end": round(rel_end, 3),
            "text": raw_text,
        }

        # Rebase word-level timestamps if available
        raw_words = seg.get("words")
        if isinstance(raw_words, list) and raw_words:
            rebased_words = []
            for w in raw_words:
                w_start = float(w.get("start", 0.0))
                w_end = float(w.get("end", 0.0))
                w_text = str(w.get("word") or w.get("text") or "").strip()
                if not w_text:
                    continue
                # Skip words outside clip window
                if w_end <= clip_start or w_start >= clip_end:
                    continue
                rel_w_start = max(0.0, w_start - clip_start)
                rel_w_end = min(clip_duration, w_end - clip_start)
                if rel_w_end <= rel_w_start:
                    rel_w_end = rel_w_start + 0.05
                rebased_words.append(
                    {
                        "word": w_text,
                        "start": round(rel_w_start, 3),
                        "end": round(rel_w_end, 3),
                        "probability": w.get("probability"),
                    }
                )
            if rebased_words:
                rebased_seg["words"] = rebased_words

        rebased.append(rebased_seg)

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


def format_vtt_timestamp(seconds: float) -> str:
    """
    Format seconds into WebVTT timestamp format: HH:MM:SS.mmm
    Example: 83.456 -> 00:01:23.456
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
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"


def generate_vtt_content(rebased_segments: List[Dict[str, Any]]) -> str:
    """
    Generate valid WebVTT subtitle file content from rebased segments.
    """
    if not rebased_segments:
        return "WEBVTT\n"
    lines: List[str] = ["WEBVTT\n"]
    for idx, seg in enumerate(rebased_segments, start=1):
        start_ts = format_vtt_timestamp(seg["start"])
        end_ts = format_vtt_timestamp(seg["end"])
        text = escape_srt_text(seg["text"])
        lines.append(f"{idx}\n{start_ts} --> {end_ts}\n{text}\n")
    return "\n".join(lines).strip() + "\n"


def get_ass_style_config(
    style: str,
    aspect_ratio: str = "9:16",
    options: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Retrieve typography, colors, and margins for the specified caption preset and aspect ratio.
    Supported presets: clean, bold creator, cinematic, gaming, minimal.
    Supports customization overrides: font_size, text_position, highlight_color, primary_color, background.
    """
    opts = options or {}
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

    # Base configuration per preset
    if style_key in ("bold creator", "bold", "bold_creator"):
        cfg = {
            "play_res_x": play_res_x,
            "play_res_y": play_res_y,
            "font_name": "Arial Black",
            "font_size": 34 if aspect_ratio == "9:16" else 28,
            "primary_color": "&H00FFFFFF&",  # Pure white
            "highlight_color": "&H0000E6FF&",  # Vibrant yellow/gold
            "outline_color": "&H00000000&",  # Opaque black
            "back_color": "&HA0000000&",  # Strong dark shadow
            "bold": 1,
            "italic": 0,
            "outline": 3,
            "shadow": 2,
            "alignment": 2,
            "margin_l": 24,
            "margin_r": 24,
            "margin_v": default_margin_v + 10,
        }
    elif style_key == "cinematic":
        cfg = {
            "play_res_x": play_res_x,
            "play_res_y": play_res_y,
            "font_name": "Georgia",
            "font_size": 24 if aspect_ratio == "9:16" else 20,
            "primary_color": "&H00E0E0E0&",  # Soft white
            "highlight_color": "&H0040D0FF&",  # Warm amber gold
            "outline_color": "&H00111111&",  # Subtle dark outline
            "back_color": "&H60000000&",  # Soft shadow
            "bold": 0,
            "italic": 0,
            "outline": 1,
            "shadow": 1,
            "alignment": 2,
            "margin_l": 20,
            "margin_r": 20,
            "margin_v": default_margin_v,
        }
    elif style_key == "gaming":
        cfg = {
            "play_res_x": play_res_x,
            "play_res_y": play_res_y,
            "font_name": "Arial",
            "font_size": 32 if aspect_ratio == "9:16" else 26,
            "primary_color": "&H00FFFFFF&",  # Pure white
            "highlight_color": "&H00FFF000&",  # Electric cyan
            "outline_color": "&H00000000&",  # Black border
            "back_color": "&H90000000&",  # Dark drop shadow
            "bold": 1,
            "italic": 0,
            "outline": 3,
            "shadow": 2,
            "alignment": 2,
            "margin_l": 20,
            "margin_r": 20,
            "margin_v": default_margin_v + 10,
        }
    elif style_key == "minimal":
        cfg = {
            "play_res_x": play_res_x,
            "play_res_y": play_res_y,
            "font_name": "Arial",
            "font_size": 24 if aspect_ratio == "9:16" else 20,
            "primary_color": "&H00F5F5F5&",  # Soft white
            "highlight_color": "&H00FFFFFF&",  # Crisp white
            "outline_color": "&H001A1A1A&",  # Dark grey outline
            "back_color": "&H60000000&",
            "bold": 0,
            "italic": 0,
            "outline": 1,
            "shadow": 0,
            "alignment": 2,
            "margin_l": 20,
            "margin_r": 20,
            "margin_v": default_margin_v - 10,
        }
    else:  # clean (default)
        cfg = {
            "play_res_x": play_res_x,
            "play_res_y": play_res_y,
            "font_name": "Arial",
            "font_size": 28 if aspect_ratio == "9:16" else 24,
            "primary_color": "&H00FFFFFF&",  # Pure white
            "highlight_color": "&H0000FFFF&",  # Bright yellow
            "outline_color": "&H00000000&",  # Black outline
            "back_color": "&H80000000&",  # Shadow
            "bold": 1,
            "italic": 0,
            "outline": 2,
            "shadow": 1,
            "alignment": 2,
            "margin_l": 20,
            "margin_r": 20,
            "margin_v": default_margin_v,
        }

    # Apply customizable overrides if provided
    if opts.get("font_size"):
        try:
            cfg["font_size"] = int(opts["font_size"])
        except (ValueError, TypeError):
            pass

    if opts.get("primary_color"):
        cfg["primary_color"] = to_ass_color(opts["primary_color"], cfg["primary_color"])

    if opts.get("highlight_color"):
        cfg["highlight_color"] = to_ass_color(opts["highlight_color"], cfg["highlight_color"])

    if opts.get("outline_color"):
        cfg["outline_color"] = to_ass_color(opts["outline_color"], cfg["outline_color"])

    if opts.get("text_position"):
        pos = str(opts["text_position"]).lower().strip()
        if pos == "top":
            cfg["alignment"] = 8  # Top Center
            cfg["margin_v"] = default_margin_v
        elif pos in ("center", "middle"):
            cfg["alignment"] = 5  # Middle Center
            cfg["margin_v"] = 0
        elif pos == "bottom":
            cfg["alignment"] = 2  # Bottom Center
            cfg["margin_v"] = default_margin_v

    if opts.get("background") == "none":
        cfg["outline"] = 0
        cfg["shadow"] = 0
    elif opts.get("background") == "box":
        cfg["back_color"] = "&HA0000000&"
        cfg["shadow"] = 3

    return cfg


def generate_ass_content(
    rebased_segments: List[Dict[str, Any]],
    style: str = "clean",
    aspect_ratio: str = "9:16",
    options: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Generate Advanced SubStation Alpha (.ass) content.
    When word-level timestamps are present, renders synchronized word-by-word
    highlighting. When word timestamps are absent, falls back to segment-level subtitles.
    """
    cfg = get_ass_style_config(style=style, aspect_ratio=aspect_ratio, options=options)

    # Clean stripped color values without trailing '&' for ASS Style line
    style_primary = cfg["primary_color"].rstrip("&")
    style_outline = cfg["outline_color"].rstrip("&")
    style_back = cfg["back_color"].rstrip("&")

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {cfg['play_res_x']}
PlayResY: {cfg['play_res_y']}
ScaledBorderAndShadow: yes
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{cfg['font_name']},{cfg['font_size']},{style_primary},&H000000FF,{style_outline},{style_back},{cfg['bold']},{cfg['italic']},0,0,100,100,0,0,1,{cfg['outline']},{cfg['shadow']},{cfg['alignment']},{cfg['margin_l']},{cfg['margin_r']},{cfg['margin_v']},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    dialogues: List[str] = []

    # Target words per line chunk based on aspect ratio
    chunk_size = 4 if aspect_ratio == "9:16" else (5 if aspect_ratio == "1:1" else 6)
    highlight_color_tag = cfg["highlight_color"]
    primary_color_tag = cfg["primary_color"]

    for seg in rebased_segments:
        words = seg.get("words")
        if isinstance(words, list) and len(words) > 0:
            # Word-level synchronized highlighting
            # Split words into readable phrase chunks
            for i in range(0, len(words), chunk_size):
                chunk = words[i : i + chunk_size]
                if not chunk:
                    continue

                for target_idx, active_word in enumerate(chunk):
                    w_start = active_word.get("start", 0.0)
                    w_end = active_word.get("end", w_start + 0.1)

                    # Seamless gap closure: extend end slightly if next word starts shortly after
                    if target_idx + 1 < len(chunk):
                        next_start = chunk[target_idx + 1].get("start", w_end)
                        if 0.0 < next_start - w_end < 0.25:
                            w_end = next_start
                    elif i + chunk_size < len(words):
                        next_chunk_start = words[i + chunk_size].get("start", w_end)
                        if 0.0 < next_chunk_start - w_end < 0.25:
                            w_end = next_chunk_start

                    if w_end <= w_start:
                        w_end = w_start + 0.08

                    start_ts = format_ass_timestamp(w_start)
                    end_ts = format_ass_timestamp(w_end)

                    # Build phrase with the active word wrapped in highlight tags
                    phrase_parts = []
                    for c_idx, w_item in enumerate(chunk):
                        raw_w = escape_ass_text(str(w_item.get("word", "")).strip())
                        if not raw_w:
                            continue
                        if c_idx == target_idx:
                            phrase_parts.append(f"{{\\c{highlight_color_tag}}}{raw_w}{{\\c{primary_color_tag}}}")
                        else:
                            phrase_parts.append(raw_w)

                    phrase_str = " ".join(phrase_parts).strip()
                    if phrase_str:
                        dialogues.append(
                            f"Dialogue: 0,{start_ts},{end_ts},Default,,0,0,0,,{phrase_str}"
                        )
        else:
            # Segment-level fallback when word timestamps are not present
            start_ts = format_ass_timestamp(seg["start"])
            end_ts = format_ass_timestamp(seg["end"])
            text = escape_ass_text(seg["text"])
            dialogues.append(
                f"Dialogue: 0,{start_ts},{end_ts},Default,,0,0,0,,{text}"
            )

    return header + "\n".join(dialogues) + ("\n" if dialogues else "")


def atomic_write_file(target_path: Path, content: str, encoding: str = "utf-8"):
    """
    Write content atomically using a unique temporary file in the same directory,
    ensuring readers never observe partial or corrupt files.
    """
    import uuid
    target_path.parent.mkdir(parents=True, exist_ok=True)
    temp_file = target_path.with_name(f"{target_path.name}.tmp_{os.getpid()}_{uuid.uuid4().hex}")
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
    options: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Generate SRT and ASS subtitle files for a clip range from transcript segments.
    Writes files atomically into output_dir.
    Returns dictionary with file paths and metadata.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    srt_path = output_dir / "captions.srt"
    vtt_path = output_dir / "captions.vtt"
    ass_path = output_dir / "captions.ass"

    if style.lower().strip() == "none":
        return {
            "has_captions": False,
            "srt_path": None,
            "vtt_path": None,
            "ass_path": None,
            "segment_count": 0,
            "style": "none",
        }

    rebased = filter_and_rebase_segments(segments, clip_start, clip_end)

    if not rebased:
        return {
            "has_captions": False,
            "srt_path": None,
            "vtt_path": None,
            "ass_path": None,
            "segment_count": 0,
            "style": style,
        }

    srt_content = generate_srt_content(rebased)
    vtt_content = generate_vtt_content(rebased)
    ass_content = generate_ass_content(
        rebased, style=style, aspect_ratio=aspect_ratio, options=options
    )

    atomic_write_file(srt_path, srt_content)
    atomic_write_file(vtt_path, vtt_content)
    atomic_write_file(ass_path, ass_content)

    return {
        "has_captions": True,
        "srt_path": srt_path,
        "vtt_path": vtt_path,
        "ass_path": ass_path,
        "segment_count": len(rebased),
        "style": style,
    }
