import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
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

from app.cancellation import cancellation_registry, JobCancelledError, run_cancellable_subprocess
from app.config import settings
from app.media import compute_source_identity

logger = logging.getLogger("ezy_clipper.transcription")

_model_lock = threading.Lock()
_cached_model = None
_cached_model_key = None


class TranscriptionError(Exception):
    def __init__(self, code: str, message: str, action: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.action = action


def get_whisper_model(device: Optional[str] = None, compute_type: Optional[str] = None):
    """Lazily load and cache the faster-whisper model instance for device/compute_type."""
    global _cached_model, _cached_model_key

    target_device = (device or settings.WHISPER_DEVICE).strip().lower()
    target_compute = (compute_type or settings.WHISPER_COMPUTE_TYPE).strip().lower()

    # Guarantee CPU mode uses a supported CPU compute type and never invokes CUDA
    if target_device == "cpu":
        if target_compute not in ("int8", "float32", "int8_float32", "int16"):
            target_compute = "int8"
        cpu_threads = min(8, max(1, os.cpu_count() or 4))
    else:
        cpu_threads = 4

    model_key = (
        settings.WHISPER_MODEL,
        target_device,
        target_compute,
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

        t_load = time.monotonic()
        try:
            if target_device != "cpu":
                try:
                    from app.cuda_manager import register_cuda_dll_directory
                    register_cuda_dll_directory()
                except Exception:
                    pass

            logger.info(
                f"Loading faster-whisper model '{settings.WHISPER_MODEL}' on {target_device} ({target_compute})..."
            )
            model = WhisperModel(
                model_size_or_path=settings.WHISPER_MODEL,
                device=target_device,
                compute_type=target_compute,
                download_root=str(settings.WHISPER_MODELS_DIR),
                cpu_threads=cpu_threads,
            )
            _cached_model = model
            _cached_model_key = model_key
            logger.info(
                f"faster-whisper model '{settings.WHISPER_MODEL}' initialized successfully on {target_device} ({target_compute}) in {time.monotonic() - t_load:.2f}s."
            )
            return _cached_model
        except Exception as exc:
            err_str = str(exc)
            logger.error(f"Failed to initialize faster-whisper model on {target_device}: {exc}")
            if "download" in err_str.lower() or "connection" in err_str.lower():
                raise TranscriptionError(
                    "MODEL_DOWNLOAD_FAILED",
                    f"Failed to download Whisper model '{settings.WHISPER_MODEL}': {exc}",
                    "Check your internet connection for the initial model download.",
                )
            if "cublas" in err_str.lower():
                raise TranscriptionError(
                    "CUDA_DLL_MISSING",
                    f"NVIDIA CUDA runtime library cublas64_12.dll is not found: {exc}",
                    "Switch to CPU mode or install CUDA 12 runtime.",
                )
            raise TranscriptionError(
                "MODEL_INIT_FAILED",
                f"Failed to initialize Whisper model on {target_device}: {exc}",
                "Verify system memory and model configuration.",
            )


def extract_audio_wav(video_path: Path, output_wav_path: Path, job_id: Optional[str] = None):
    """Extract a 16kHz mono PCM WAV file from video using FFmpeg with cooperative cancellation."""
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
        res = run_cancellable_subprocess(
            cmd,
            job_id=job_id,
            timeout=60.0,
            check=False,
        )
    except JobCancelledError:
        if output_wav_path.exists():
            try:
                output_wav_path.unlink()
            except Exception:
                pass
        raise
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
    """Normalize and validate segment and word timestamps."""
    normalized: List[Dict[str, Any]] = []

    for idx, seg in enumerate(raw_segments):
        start = float(getattr(seg, "start", 0.0) if not isinstance(seg, dict) else seg.get("start", 0.0) or 0.0)
        end = float(getattr(seg, "end", 0.0) if not isinstance(seg, dict) else seg.get("end", 0.0) or 0.0)
        text = str(getattr(seg, "text", "") if not isinstance(seg, dict) else seg.get("text", "") or "").strip()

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

        avg_logprob = getattr(seg, "avg_logprob", None) if not isinstance(seg, dict) else seg.get("avg_logprob")
        no_speech_prob = getattr(seg, "no_speech_prob", None) if not isinstance(seg, dict) else seg.get("no_speech_prob")

        # Normalize word timestamps if present
        raw_words = getattr(seg, "words", None) if not isinstance(seg, dict) else seg.get("words")
        normalized_words: Optional[List[Dict[str, Any]]] = None
        if raw_words is not None:
            normalized_words = []
            for w in raw_words:
                w_start = float(getattr(w, "start", 0.0) if not isinstance(w, dict) else w.get("start", 0.0) or 0.0)
                w_end = float(getattr(w, "end", 0.0) if not isinstance(w, dict) else w.get("end", 0.0) or 0.0)
                w_text = str(getattr(w, "word", "") if not isinstance(w, dict) else (w.get("word") or w.get("text") or "")).strip()
                if not w_text:
                    continue
                w_start = max(0.0, w_start)
                if w_end < w_start:
                    w_end = w_start + 0.05
                if video_duration and video_duration > 0:
                    w_start = min(w_start, video_duration)
                    w_end = min(w_end, video_duration)
                w_prob = getattr(w, "probability", None) if not isinstance(w, dict) else w.get("probability")
                normalized_words.append({
                    "word": w_text,
                    "start": round(w_start, 3),
                    "end": round(w_end, 3),
                    "probability": round(float(w_prob), 3) if w_prob is not None else None,
                })

        seg_dict: Dict[str, Any] = {
            "id": idx,
            "start": round(start, 2),
            "end": round(end, 2),
            "text": text,
            "avg_logprob": round(float(avg_logprob), 3) if avg_logprob is not None else None,
            "no_speech_prob": round(float(no_speech_prob), 3) if no_speech_prob is not None else None,
        }
        if normalized_words is not None:
            seg_dict["words"] = normalized_words

        normalized.append(seg_dict)

    return normalized


def save_transcript_atomic(transcript_data: Dict[str, Any], output_path: Path):
    """Save transcript data to JSON file atomically."""
    from app.storage import atomic_write_json
    atomic_write_json(output_path, transcript_data, indent=2, ensure_ascii=False)



def transcribe_video_job(
    job_id: str,
    video_path: Path,
    job_dir: Path,
    has_audio: bool = True,
    video_duration: Optional[float] = None,
    device: Optional[str] = None,
    compute_type: Optional[str] = None,
    progress_cb: Optional[Any] = None,
) -> Dict[str, Any]:
    """Run transcription on a video file with cooperative cancellation, hardware selection, and segment progress."""
    cancellation_registry.check_cancelled(job_id)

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

    # Check if a valid transcript already exists with word timestamps and matching source identity
    src_id = compute_source_identity(video_path)
    transcript_json_path = job_dir / "transcript.json"
    if transcript_json_path.exists():
        try:
            with open(transcript_json_path, "r", encoding="utf-8") as f:
                existing_transcript = json.load(f)
            cached_src_id = existing_transcript.get("source_identity")
            if src_id and cached_src_id == src_id:
                existing_segs = existing_transcript.get("segments", [])
                if existing_segs:
                    has_words = any(isinstance(seg.get("words"), list) and len(seg["words"]) > 0 for seg in existing_segs)
                    if has_words:
                        logger.info(
                            f"Reusing existing transcript with valid word timestamps for job {job_id} "
                            f"({len(existing_segs)} segments, source_identity={src_id})."
                        )
                        if progress_cb:
                            progress_cb(100.0)
                        return existing_transcript
            # Identity mismatch, missing, or malformed: invalidate obsolete transcript and dependent candidates
            logger.info(
                "Transcript cache invalidated for job %s: source identity mismatch or missing (cached=%s, active=%s). Rebuilding...",
                job_id, cached_src_id, src_id,
            )
            try:
                transcript_json_path.unlink()
            except Exception:
                pass
            stale_candidates = job_dir / "candidates.json"
            if stale_candidates.exists():
                try:
                    stale_candidates.unlink()
                except Exception:
                    pass
        except Exception as exc:
            logger.warning(f"Could not load existing transcript.json for job {job_id}: {exc}")
            try:
                transcript_json_path.unlink()
            except Exception:
                pass
            stale_candidates = job_dir / "candidates.json"
            if stale_candidates.exists():
                try:
                    stale_candidates.unlink()
                except Exception:
                    pass

    # 1. Extract audio to 16kHz WAV in job workspace
    temp_wav_path = job_dir / "temp_audio_16k.wav"
    try:
        t_audio = time.monotonic()
        logger.info(f"Extracting 16kHz audio for job {job_id} from {video_path.name}...")
        extract_audio_wav(video_path, temp_wav_path, job_id=job_id)
        audio_size = temp_wav_path.stat().st_size if temp_wav_path.exists() else 0
        logger.info(
            f"Audio extraction for job {job_id} completed in {time.monotonic() - t_audio:.2f}s (size: {audio_size:,} bytes)."
        )
        cancellation_registry.check_cancelled(job_id)

        # Extract audio energy profile if enabled (Phase 4B / Phase 5B)
        if getattr(settings, "ENABLE_AUDIO_ENERGY_SCORING", True):
            audio_feat_path = job_dir / "audio_features.json"
            try:
                from app.audio_analysis import (
                    extract_audio_energy_profile,
                    load_audio_features,
                    save_audio_features_atomic,
                )

                existing_profile = load_audio_features(
                    audio_feat_path,
                    expected_duration=video_duration,
                    expected_source_identity=src_id,
                )
                if existing_profile is None:
                    profile = extract_audio_energy_profile(
                        temp_wav_path,
                        job_id=job_id,
                        source_identity=src_id,
                    )
                    if profile is not None:
                        save_audio_features_atomic(profile, audio_feat_path)
            except JobCancelledError:
                raise
            except Exception as a_exc:
                logger.warning("Audio energy extraction non-fatal failure for job %s: %s", job_id, a_exc)

        if settings.MOCK_TRANSCRIPTION:
            # Deterministic mock inference for fast automated tests without external model downloads
            class MockWord:
                def __init__(self, word, start, end, probability=0.99):
                    self.word = word
                    self.start = start
                    self.end = end
                    self.probability = probability

            class MockSegment:
                def __init__(self, start, end, text, words=None):
                    self.start = start
                    self.end = end
                    self.text = text
                    self.words = words or []
                    self.avg_logprob = -0.1
                    self.no_speech_prob = 0.01

            dur = float(video_duration or 2.0)

            class MockInfo:
                language = "en"
                language_probability = 0.99
                duration = dur

            sample_phrases = [
                "Welcome to Ezy-Clipper, today we demonstrate end-to-end local video processing.",
                "Notice how speech transcription runs completely offline on your local machine.",
                "Here is an important key takeaway: always validate every audio and video parameter.",
                "Next up, let us examine subtitle styling, font rendering, and aspect ratio conversion.",
                "In conclusion, Ezy-Clipper delivers reliable candidate selection and seamless export.",
            ]
            raw_segments = []
            curr_t = 0.0
            idx = 0
            while curr_t < dur:
                cancellation_registry.check_cancelled(job_id)
                seg_end = min(dur, round(curr_t + 3.0, 2))
                if seg_end - curr_t < 0.4:
                    break
                phrase = sample_phrases[idx % len(sample_phrases)]
                idx += 1

                # Generate synchronized mock words for each token
                tokens = phrase.split()
                seg_dur = seg_end - curr_t
                step = seg_dur / max(1, len(tokens))
                words_list = []
                for w_idx, token in enumerate(tokens):
                    w_start = round(curr_t + (w_idx * step), 3)
                    w_end = round(min(seg_end, curr_t + ((w_idx + 1) * step)), 3)
                    words_list.append(MockWord(token, w_start, w_end))

                raw_segments.append(
                    MockSegment(start=round(curr_t, 2), end=seg_end, text=phrase, words=words_list)
                )
                curr_t = round(seg_end + 0.4, 2)
                if progress_cb and dur > 0:
                    progress_cb(min(100.0, (curr_t / dur) * 100.0))

            if not raw_segments:
                default_words = [
                    MockWord("Ezy-Clipper", 0.0, 0.4),
                    MockWord("AI", 0.4, 0.8),
                    MockWord("local", 0.8, 1.2),
                    MockWord("test", 1.2, 1.6),
                    MockWord("segment.", 1.6, min(2.0, dur)),
                ]
                raw_segments = [
                    MockSegment(
                        start=0.0,
                        end=min(2.0, dur),
                        text="Ezy-Clipper local test segment.",
                        words=default_words,
                    )
                ]
            info = MockInfo()
        else:
            # 2. Acquire model for requested hardware device
            t_model = time.monotonic()
            logger.info(f"Acquiring Whisper model '{settings.WHISPER_MODEL}' on {device} ({compute_type}) for job {job_id}...")
            model = get_whisper_model(device=device, compute_type=compute_type)
            logger.info(f"Whisper model ready for job {job_id} (acquired in {time.monotonic() - t_model:.2f}s).")
            cancellation_registry.check_cancelled(job_id)

            # 3. Transcribe audio with segment-level cancellation and progress reporting
            t_infer = time.monotonic()
            logger.info(f"Starting faster-whisper speech transcription for job {job_id} on {device} ({compute_type})...")
            try:
                segments_gen, info = model.transcribe(
                    str(temp_wav_path.resolve()),
                    beam_size=5,
                    word_timestamps=True,
                )

                raw_segments = []
                total_dur = float(video_duration or getattr(info, "duration", 0.0) or 1.0)
                timeout_limit = max(300.0, total_dur * 5.0)

                for seg in segments_gen:
                    cancellation_registry.check_cancelled(job_id)
                    if time.monotonic() - t_infer > timeout_limit:
                        raise TranscriptionError(
                            "TRANSCRIPTION_TIMEOUT",
                            f"Transcription exceeded safety timeout limit ({timeout_limit:.0f}s).",
                            "Try splitting the video or reducing target duration.",
                        )
                    raw_segments.append(seg)
                    if progress_cb and total_dur > 0:
                        pct = min(100.0, max(0.0, (float(getattr(seg, "end", 0.0)) / total_dur) * 100.0))
                        progress_cb(pct)

                logger.info(
                    f"Speech transcription for job {job_id} completed successfully in {time.monotonic() - t_infer:.2f}s ({len(raw_segments)} segments)."
                )
            except JobCancelledError:
                raise
            except TranscriptionError:
                raise
            except Exception as exc:
                err_msg = str(exc)
                logger.error(f"Speech transcription failed on {device} for job {job_id}: {exc}")
                if "cublas" in err_msg.lower():
                    raise TranscriptionError(
                        "CUDA_DLL_MISSING",
                        f"NVIDIA CUDA runtime library cublas64_12.dll is not found: {exc}",
                        "Switch to CPU mode or install CUDA 12 runtime.",
                    )
                raise TranscriptionError(
                    "TRANSCRIPTION_FAILED",
                    f"Transcription failed: {exc}",
                    "Try again with CPU mode or verify audio stream.",
                )

        cancellation_registry.check_cancelled(job_id)

        # 4. Normalize & validate segments
        segments = validate_and_normalize_segments(raw_segments, video_duration)

        now_iso = datetime.now(timezone.utc).isoformat()
        transcript_result = {
            "job_id": job_id,
            "source_identity": src_id,
            "language": info.language if info else "unknown",
            "language_probability": round(float(info.language_probability), 3) if info else 0.0,
            "duration": round(float(info.duration), 2) if info else (video_duration or 0.0),
            "model": settings.WHISPER_MODEL,
            "version": 1,
            "segments": segments,
            "created_at": now_iso,
            "updated_at": now_iso,
        }

        # 5. Persist transcript.json atomically
        save_transcript_atomic(transcript_result, transcript_json_path)

        return transcript_result

    finally:
        # Clean up intermediate audio WAV file
        if temp_wav_path.exists():
            try:
                temp_wav_path.unlink()
            except Exception:
                pass
