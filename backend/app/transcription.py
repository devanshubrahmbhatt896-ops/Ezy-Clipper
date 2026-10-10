import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import av

    # PyAV 14.0+ compatibility shim: faster-whisper passes metadata_errors="ignore"
    # which was removed in PyAV 14+. Pop it if present before delegating to C open.
    _orig_av_open = av.open

    def _compat_av_open(*args, **kwargs):
        kwargs.pop("metadata_errors", None)
        return _orig_av_open(*args, **kwargs)

    av.open = _compat_av_open
except ImportError:
    pass

from app.config import settings

logger = logging.getLogger("clipper.transcription")

_model_lock = threading.Lock()
_cached_model = None
_cached_model_key = None


class TranscriptionError(Exception):
    def __init__(self, code: str, message: str, action: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.action = action


def get_whisper_model():
    """Lazily load and cache the faster-whisper model instance."""
    global _cached_model, _cached_model_key

    model_key = (
        settings.WHISPER_MODEL,
        settings.WHISPER_DEVICE,
        settings.WHISPER_COMPUTE_TYPE,
    )

    with _model_lock:
        if _cached_model is not None and _cached_model_key == model_key:
            return _cached_model

        settings.WHISPER_MODELS_DIR.mkdir(parents=True, exist_ok=True)

        try:
            from faster_whisper import WhisperModel
        except ImportError as err:
            raise TranscriptionError(
                "DEPENDENCY_MISSING",
                f"faster-whisper is not installed: {err}",
                "Ensure faster-whisper is installed in the virtual environment.",
            )

        try:
            logger.info(
                f"Loading faster-whisper model '{settings.WHISPER_MODEL}' on {settings.WHISPER_DEVICE} ({settings.WHISPER_COMPUTE_TYPE})..."
            )
            model = WhisperModel(
                model_size_or_path=settings.WHISPER_MODEL,
                device=settings.WHISPER_DEVICE,
                compute_type=settings.WHISPER_COMPUTE_TYPE,
                download_root=str(settings.WHISPER_MODELS_DIR),
            )
            _cached_model = model
            _cached_model_key = model_key
            return _cached_model
        except Exception as exc:
            err_str = str(exc)
            if "download" in err_str.lower() or "connection" in err_str.lower():
                raise TranscriptionError(
                    "MODEL_DOWNLOAD_FAILED",
                    f"Failed to download Whisper model '{settings.WHISPER_MODEL}': {exc}",
                    "Check your internet connection for the initial model download.",
                )
            raise TranscriptionError(
                "MODEL_INIT_FAILED",
                f"Failed to initialize Whisper model: {exc}",
                "Verify system memory and model configuration.",
            )


def extract_audio_wav(video_path: Path, output_wav_path: Path):
    """Extract a 16kHz mono PCM WAV file from video using FFmpeg."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise TranscriptionError(
            "DEPENDENCY_MISSING",
            "FFmpeg executable not found in system PATH.",
            "Install FFmpeg and add it to system PATH.",
        )

    cmd = [
        ffmpeg_bin,
        "-y",
        "-i", str(video_path.resolve()),
        "-vn",
        "-acodec", "pcm_s16le",
        "-ar", "16000",
        "-ac", "1",
        str(output_wav_path.resolve()),
    ]

    try:
        res = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=60,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise TranscriptionError(
            "AUDIO_EXTRACTION_TIMEOUT",
            "Audio extraction timed out.",
            "The source video may be too large or complex.",
        )
    except Exception as exc:
        raise TranscriptionError(
            "AUDIO_EXTRACTION_FAILED",
            f"Failed to run audio extraction: {exc}",
            "Verify video file integrity.",
        )

    if res.returncode != 0 or not output_wav_path.exists() or output_wav_path.stat().st_size == 0:
        raise TranscriptionError(
            "NO_AUDIO_TRACK",
            "Video file does not contain a valid or readable audio stream.",
            "Upload a video file with an active spoken audio track.",
        )


def validate_and_normalize_segments(
    raw_segments: list, video_duration: Optional[float] = None
) -> List[Dict[str, Any]]:
    """Normalize and validate segment timestamps."""
    normalized: List[Dict[str, Any]] = []

    for idx, seg in enumerate(raw_segments):
        start = float(getattr(seg, "start", 0.0) or 0.0)
        end = float(getattr(seg, "end", 0.0) or 0.0)
        text = str(getattr(seg, "text", "") or "").strip()

        # Discard empty text
        if not text:
            continue

        # Timestamps must be non-negative and ordered
        start = max(0.0, start)
        if end < start:
            end = start + 0.1

        # Clamp to video duration if provided
        if video_duration and video_duration > 0:
            if start > video_duration:
                continue
            end = min(end, video_duration)

        avg_logprob = getattr(seg, "avg_logprob", None)
        no_speech_prob = getattr(seg, "no_speech_prob", None)

        normalized.append({
            "id": idx,
            "start": round(start, 2),
            "end": round(end, 2),
            "text": text,
            "avg_logprob": round(float(avg_logprob), 3) if avg_logprob is not None else None,
            "no_speech_prob": round(float(no_speech_prob), 3) if no_speech_prob is not None else None,
        })

    return normalized


def save_transcript_atomic(transcript_data: Dict[str, Any], output_path: Path):
    """Save transcript data to JSON file atomically."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(".tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(transcript_data, f, indent=2, ensure_ascii=False)
        tmp_path.replace(output_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except Exception:
                pass


def transcribe_video_job(
    job_id: str,
    video_path: Path,
    job_dir: Path,
    has_audio: bool = True,
    video_duration: Optional[float] = None,
) -> Dict[str, Any]:
    """Run transcription on a video file and persist transcript.json."""
    if not has_audio:
        raise TranscriptionError(
            "NO_AUDIO_TRACK",
            "This video does not contain an audio track to transcribe.",
            "Upload a video file with a recorded voice or audio track.",
        )

    if not video_path.exists():
        raise TranscriptionError(
            "FILE_NOT_FOUND",
            f"Source video file not found at {video_path.name}.",
            "Resubmit the upload job.",
        )

    # 1. Extract audio to 16kHz WAV in job workspace
    temp_wav_path = job_dir / "temp_audio_16k.wav"
    try:
        extract_audio_wav(video_path, temp_wav_path)

        if settings.MOCK_TRANSCRIPTION:
            # Deterministic mock inference for fast automated tests without external model downloads
            class MockSegment:
                def __init__(self, start, end, text):
                    self.start = start
                    self.end = end
                    self.text = text
                    self.avg_logprob = -0.1
                    self.no_speech_prob = 0.01

            dur = float(video_duration or 2.0)

            class MockInfo:
                language = "en"
                language_probability = 0.99
                duration = dur

            sample_phrases = [
                "Welcome to Clipper AI, today we demonstrate end-to-end local video processing.",
                "Notice how speech transcription runs completely offline on your local machine.",
                "Here is an important key takeaway: always validate every audio and video parameter.",
                "Next up, let us examine subtitle styling, font rendering, and aspect ratio conversion.",
                "In conclusion, Clipper AI delivers reliable candidate selection and seamless export.",
            ]
            raw_segments = []
            curr_t = 0.0
            idx = 0
            while curr_t < dur:
                seg_end = min(dur, round(curr_t + 3.0, 2))
                if seg_end - curr_t < 0.4:
                    break
                phrase = sample_phrases[idx % len(sample_phrases)]
                idx += 1
                raw_segments.append(MockSegment(start=round(curr_t, 2), end=seg_end, text=phrase))
                curr_t = round(seg_end + 0.4, 2)

            if not raw_segments:
                raw_segments = [
                    MockSegment(
                        start=0.0,
                        end=min(2.0, dur),
                        text="Clipper AI local test transcript segment.",
                    )
                ]
            info = MockInfo()
        else:
            # 2. Acquire model
            model = get_whisper_model()

            # 3. Transcribe audio
            segments_gen, info = model.transcribe(
                str(temp_wav_path.resolve()),
                beam_size=5,
                word_timestamps=False,
            )

            raw_segments = list(segments_gen)

        # 4. Normalize & validate segments
        segments = validate_and_normalize_segments(raw_segments, video_duration)

        transcript_result = {
            "job_id": job_id,
            "language": info.language if info else "unknown",
            "language_probability": round(float(info.language_probability), 3) if info else 0.0,
            "duration": round(float(info.duration), 2) if info else (video_duration or 0.0),
            "model": settings.WHISPER_MODEL,
            "segments": segments,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        # 5. Persist transcript.json atomically
        transcript_json_path = job_dir / "transcript.json"
        save_transcript_atomic(transcript_result, transcript_json_path)

        return transcript_result

    finally:
        # Clean up intermediate audio WAV file
        if temp_wav_path.exists():
            try:
                temp_wav_path.unlink()
            except Exception:
                pass
