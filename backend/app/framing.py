import json
import logging
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from app.cancellation import JobCancelledError, cancellation_registry

logger = logging.getLogger("ezy_clipper.framing")

# Lazy-loaded detectors
_face_cascade: Optional[cv2.CascadeClassifier] = None
_body_cascade: Optional[cv2.CascadeClassifier] = None
_yunet_detector: Optional[Any] = None
_yunet_failed: bool = False
_detector_lock = threading.Lock()


def invalidate_detector_cache():
    """Clear cached detectors for testing or dynamic model reload."""
    global _face_cascade, _body_cascade, _yunet_detector, _yunet_failed
    with _detector_lock:
        _face_cascade = None
        _body_cascade = None
        _yunet_detector = None
        _yunet_failed = False


def _get_cascades() -> Tuple[Optional[cv2.CascadeClassifier], Optional[cv2.CascadeClassifier]]:
    """Lazy initialize built-in OpenCV Haar cascades (100% offline, zero network requests)."""
    global _face_cascade, _body_cascade
    if _face_cascade is None:
        try:
            face_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
            _face_cascade = cv2.CascadeClassifier(face_path)
            if _face_cascade.empty():
                logger.warning("Haar frontal face cascade is empty at %s", face_path)
                _face_cascade = None
        except Exception as exc:
            logger.warning("Failed to initialize face cascade: %s", exc)
            _face_cascade = None

    if _body_cascade is None:
        try:
            body_path = cv2.data.haarcascades + "haarcascade_upperbody.xml"
            _body_cascade = cv2.CascadeClassifier(body_path)
            if _body_cascade.empty():
                _body_cascade = None
        except Exception as exc:
            logger.debug("Upper body cascade not loaded: %s", exc)
            _body_cascade = None

    return _face_cascade, _body_cascade


def get_yunet_detector(
    model_path: Optional[Path] = None,
    score_threshold: Optional[float] = None,
    nms_threshold: Optional[float] = None,
    force_refresh: bool = False,
) -> Optional[Any]:
    """
    Lazy initialize OpenCV YuNet DNN face detector (MIT License, 100% offline).
    Returns None if model is absent, corrupt, or fails initialization.
    Thread-safe and cached.
    """
    global _yunet_detector, _yunet_failed
    with _detector_lock:
        if _yunet_detector is not None and not force_refresh:
            return _yunet_detector
        if _yunet_failed and not force_refresh:
            return None

        from app.config import settings

        p = model_path if model_path is not None else settings.YUNET_MODEL_PATH
        if not p.exists() or not p.is_file() or p.stat().st_size < 1000:
            _yunet_failed = True
            return None

        s_thresh = score_threshold if score_threshold is not None else getattr(settings, "YUNET_SCORE_THRESHOLD", 0.60)
        n_thresh = nms_threshold if nms_threshold is not None else getattr(settings, "YUNET_NMS_THRESHOLD", 0.30)

        try:
            # Create instance with default 320x320; setInputSize is called per frame before detect
            detector = cv2.FaceDetectorYN.create(
                str(p.resolve()),
                "",
                (320, 320),
                score_threshold=float(s_thresh),
                nms_threshold=float(n_thresh),
                top_k=5000,
            )
            _yunet_detector = detector
            _yunet_failed = False
            logger.info("OpenCV YuNet face detector initialized successfully from %s", p)
            return _yunet_detector
        except Exception as exc:
            logger.warning("Failed to initialize YuNet face detector from %s: %s", p, exc)
            _yunet_failed = True
            _yunet_detector = None
            return None


@dataclass
class DetectionPoint:
    time_offset: float  # seconds relative to clip start
    norm_x: float  # 0.0 (left) to 1.0 (right)
    norm_y: float  # 0.0 (top) to 1.0 (bottom)
    confidence: float
    subject_type: str  # "face", "body", or "fallback"


@dataclass
class FramingResult:
    mode: str  # "smart_static", "smart_pan", or "center_fallback"
    has_subject: bool
    subject_type: Optional[str]
    norm_x: float  # Representative normalized center X
    norm_y: float  # Representative normalized center Y
    crop_x: int  # Computed horizontal crop offset for scaled target
    crop_y: int  # Computed vertical crop offset for scaled target
    filter_string: str  # Complete FFmpeg video filter for scale and crop
    sample_count: int
    movement_spread: float  # Standard deviation or spread of horizontal subject position
    cached: bool = False


def detect_subject_in_frame(
    bgr_frame: np.ndarray,
    face_cascade: Optional[cv2.CascadeClassifier] = None,
    body_cascade: Optional[cv2.CascadeClassifier] = None,
    yunet_detector: Optional[Any] = None,
) -> Optional[Tuple[float, float, str]]:
    """
    Detect primary visual subject (face or upper body) in a BGR frame using layered detectors:
    1. OpenCV YuNet DNN face detector (Tier 1: robust to profiles, head tilt, occlusions).
    2. Haar frontal face cascade (Tier 2 primary fallback).
    3. Haar upper body cascade (Tier 2 secondary fallback).
    Returns (norm_x, norm_y, subject_type) or None if no subject found.
    Downscales processing frame to <= 480px for sub-millisecond CPU execution.
    """
    if bgr_frame is None or bgr_frame.size == 0:
        return None

    h, w = bgr_frame.shape[:2]
    if h == 0 or w == 0:
        return None

    # Downscale for ultra-fast detection
    max_dim = 480
    scale = min(1.0, max_dim / max(h, w))
    if scale < 1.0:
        proc_w = max(1, int(w * scale))
        proc_h = max(1, int(h * scale))
        proc_frame = cv2.resize(bgr_frame, (proc_w, proc_h), interpolation=cv2.INTER_AREA)
    else:
        proc_w, proc_h = w, h
        proc_frame = bgr_frame

    # Tier 1: OpenCV YuNet DNN face detector
    y_detector = yunet_detector if yunet_detector is not None else get_yunet_detector()
    if y_detector is not None:
        try:
            y_detector.setInputSize((proc_w, proc_h))
            _, faces = y_detector.detect(proc_frame)
            if faces is not None and len(faces) > 0:
                # Filter valid detections: width > 0, height > 0
                valid_faces = [f for f in faces if float(f[2]) > 0 and float(f[3]) > 0]
                if valid_faces:
                    # Select most prominent face: weighted by score * bounding_box_area
                    best_face = max(
                        valid_faces,
                        key=lambda f: float(f[14]) * (float(f[2]) * float(f[3])),
                    )
                    fx, fy, fw, fh = float(best_face[0]), float(best_face[1]), float(best_face[2]), float(best_face[3])
                    center_x = (fx + fw / 2.0) / proc_w
                    center_y = (fy + fh / 2.0) / proc_h
                    return float(np.clip(center_x, 0.0, 1.0)), float(np.clip(center_y, 0.0, 1.0)), "face"
        except Exception as exc:
            logger.debug("YuNet detection exception on frame: %s", exc)

    # Tier 2: Haar cascades fallback
    fc, bc = face_cascade, body_cascade
    if fc is None and bc is None:
        fc, bc = _get_cascades()

    gray = cv2.cvtColor(proc_frame, cv2.COLOR_BGR2GRAY)
    # Histogram equalization to enhance contrast in dim or backlit conditions
    gray = cv2.equalizeHist(gray)

    # 2a. Haar frontal face detection
    if fc is not None:
        try:
            faces = fc.detectMultiScale(
                gray,
                scaleFactor=1.15,
                minNeighbors=4,
                minSize=(24, 24),
                flags=cv2.CASCADE_SCALE_IMAGE,
            )
            if len(faces) > 0:
                # Pick largest detected face
                best_face = max(faces, key=lambda f: f[2] * f[3])
                fx, fy, fw, fh = best_face
                center_x = (fx + fw / 2.0) / proc_w
                center_y = (fy + fh / 2.0) / proc_h
                return float(np.clip(center_x, 0.0, 1.0)), float(np.clip(center_y, 0.0, 1.0)), "face"
        except Exception as exc:
            logger.debug("Face detection exception: %s", exc)

    # 2b. Secondary fallback: Upper body detection
    if bc is not None:
        try:
            bodies = bc.detectMultiScale(
                gray,
                scaleFactor=1.2,
                minNeighbors=3,
                minSize=(40, 40),
            )
            if len(bodies) > 0:
                best_body = max(bodies, key=lambda b: b[2] * b[3])
                bx, by, bw, bh = best_body
                center_x = (bx + bw / 2.0) / proc_w
                center_y = (by + bh / 2.0) / proc_h
                return float(np.clip(center_x, 0.0, 1.0)), float(np.clip(center_y, 0.0, 1.0)), "body"
        except Exception as exc:
            logger.debug("Body detection exception: %s", exc)

    return None


def sample_video_detections(
    video_path: Path,
    start_sec: float,
    end_sec: float,
    sample_fps: float = 1.0,
    job_id: Optional[str] = None,
    detector: Optional[Any] = None,
) -> List[DetectionPoint]:
    """
    Sample video frames across [start_sec, end_sec] and detect subjects.
    Honors job cancellation token if job_id is provided.
    Avoids unnecessary per-frame CPU work by sampling at 1.0 Hz (clamped between 3 and 30 samples).
    Caches detector instances across sampled frames.
    """
    if not video_path.exists():
        return []

    duration = max(0.5, end_sec - start_sec)
    # Calculate sample timestamps
    step = 1.0 / max(0.2, sample_fps)
    sample_times: List[float] = []
    t = start_sec
    while t < end_sec:
        sample_times.append(t)
        t += step

    if not sample_times:
        sample_times = [start_sec]

    # Ensure max 30 sample points per clip to bound execution time < 100ms
    if len(sample_times) > 30:
        indices = np.linspace(0, len(sample_times) - 1, 30, dtype=int)
        sample_times = [sample_times[i] for i in indices]

    face_cascade, body_cascade = _get_cascades()
    yunet_det = detector if detector is not None else get_yunet_detector()
    detections: List[DetectionPoint] = []

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        logger.warning("Could not open video file for framing detection: %s", video_path)
        return []

    try:
        for st in sample_times:
            if job_id:
                cancellation_registry.check_cancelled(job_id)

            cap.set(cv2.CAP_PROP_POS_MSEC, st * 1000.0)
            ret, frame = cap.read()
            if not ret or frame is None:
                continue

            rel_time = st - start_sec
            det = detect_subject_in_frame(
                frame,
                face_cascade=face_cascade,
                body_cascade=body_cascade,
                yunet_detector=yunet_det,
            )
            if det is not None:
                nx, ny, stype = det
                detections.append(
                    DetectionPoint(
                        time_offset=round(rel_time, 2),
                        norm_x=round(nx, 3),
                        norm_y=round(ny, 3),
                        confidence=0.95 if (stype == "face" and yunet_det is not None) else (0.85 if stype == "face" else 0.70),
                        subject_type=stype,
                    )
                )
    except JobCancelledError:
        raise
    except Exception as exc:
        logger.warning("Exception during framing sampling for %s: %s", video_path, exc)
    finally:
        cap.release()

    return detections


def cluster_horizontal_positions(
    points: List[Tuple[float, float]],
    distance_threshold: float = 0.20,
) -> List[List[Tuple[float, float]]]:
    """
    Partition spatial detections into discrete horizontal clusters.
    Two positions belong to the same cluster if horizontal distance <= distance_threshold.
    Returns list of clusters, each containing (time_offset, norm_x) tuples.
    """
    if not points:
        return []

    sorted_pts = sorted(points, key=lambda p: p[1])
    clusters: List[List[Tuple[float, float]]] = [[sorted_pts[0]]]

    for pt in sorted_pts[1:]:
        curr_cluster = clusters[-1]
        cluster_mean_x = sum(p[1] for p in curr_cluster) / len(curr_cluster)
        if abs(pt[1] - cluster_mean_x) <= distance_threshold:
            curr_cluster.append(pt)
        else:
            clusters.append([pt])

    return clusters


def smooth_trajectory(
    detections: List[DetectionPoint],
    clip_duration: float,
) -> Tuple[float, float, float, Optional[str], List[Tuple[float, float]]]:
    """
    Apply temporal smoothing over detected subject positions with multi-person spatial clustering.
    Prevents collapsing separate speakers into an empty center position.
    Returns:
      (representative_norm_x, representative_norm_y, movement_spread, subject_type, keyframes)
    """
    if not detections:
        return 0.5, 0.5, 0.0, None, [(0.0, 0.5), (clip_duration, 0.5)]

    raw_points = [(d.time_offset, d.norm_x) for d in detections]
    ys = [d.norm_y for d in detections]
    types = [d.subject_type for d in detections]
    primary_type = "face" if "face" in types else "body"

    time_sorted = sorted(raw_points, key=lambda p: p[0])
    clusters = cluster_horizontal_positions(time_sorted, distance_threshold=0.20)

    # Check for bimodal oscillation between distinct spatial clusters (e.g. alternating speakers)
    is_oscillating = False
    if len(clusters) >= 2:
        def get_cid(pt: Tuple[float, float]) -> int:
            for i, c in enumerate(clusters):
                if pt in c:
                    return i
            return 0

        c_seq = [get_cid(pt) for pt in time_sorted]
        visited: List[int] = []
        osc_count = 0
        prev_cid: Optional[int] = None
        for cid in c_seq:
            if cid != prev_cid:
                if cid in visited:
                    osc_count += 1
                visited.append(cid)
                prev_cid = cid
        if osc_count >= 1:
            is_oscillating = True

    if is_oscillating:
        # Multiple speakers rapidly alternating: anchor firmly on dominant cluster to avoid midpoint collapse
        # Sort clusters by count descending, then by earliest appearance
        clusters.sort(key=lambda c: (len(c), -min(p[0] for p in c)), reverse=True)
        primary_cluster = clusters[0]
        chosen_points = sorted(primary_cluster, key=lambda p: p[0])
        xs = [p[1] for p in chosen_points]
        ts = [p[0] for p in chosen_points]
    elif len(clusters) >= 2:
        # Check for sustained switch (> 2.0s continuously in secondary cluster)
        clusters_by_size = sorted(clusters, key=lambda c: len(c), reverse=True)
        c_primary = clusters_by_size[0]
        c_secondary = clusters_by_size[1]
        sec_times = sorted([p[0] for p in c_secondary])
        sec_duration = (sec_times[-1] - sec_times[0]) if len(sec_times) >= 2 else 0.0

        is_sustained = (
            len(c_secondary) >= 3
            and sec_duration >= 2.0
            and len(c_secondary) >= 0.35 * len(detections)
        )

        if is_sustained:
            c1_t = sum(p[0] for p in c_primary) / len(c_primary)
            c2_t = sum(p[0] for p in c_secondary) / len(c_secondary)
            first_c = c_primary if c1_t < c2_t else c_secondary
            second_c = c_secondary if c1_t < c2_t else c_primary
            c1_x = float(np.median([p[1] for p in first_c]))
            c2_x = float(np.median([p[1] for p in second_c]))
            switch_t = float(np.median([p[0] for p in second_c]))
            spread = round(abs(c2_x - c1_x), 3)
            keyframes = [
                (0.0, c1_x),
                (max(0.0, switch_t - 1.0), c1_x),
                (min(clip_duration, switch_t + 1.0), c2_x),
                (clip_duration, c2_x),
            ]
            return c1_x, float(np.median(ys)), spread, primary_type, keyframes
        else:
            # Continuous movement / panning subject across space: keep full trajectory
            chosen_points = time_sorted
            xs = [p[1] for p in chosen_points]
            ts = [p[0] for p in chosen_points]
    else:
        chosen_points = time_sorted
        xs = [p[1] for p in chosen_points]
        ts = [p[0] for p in chosen_points]

    # Moving average smoothing over horizontal coordinates with edge padding
    window_size = min(3, len(xs))
    if window_size > 1:
        pad_left = window_size // 2
        pad_right = window_size - 1 - pad_left
        padded_xs = np.pad(xs, (pad_left, pad_right), mode="edge")
        kernel = np.ones(window_size) / window_size
        smoothed_xs = np.convolve(padded_xs, kernel, mode="valid")
    else:
        smoothed_xs = np.array(xs)

    movement_spread = float(np.std(smoothed_xs)) if len(smoothed_xs) > 1 else 0.0
    median_x = float(np.median(smoothed_xs))
    median_y = float(np.median(ys))

    keyframes: List[Tuple[float, float]] = []
    # If spread < 0.07 (less than 7% of screen width), subject is effectively static
    # Lock to median to eliminate micro-jitter completely
    if movement_spread < 0.07 or len(xs) < 3:
        keyframes = [(0.0, median_x), (clip_duration, median_x)]
    else:
        # Build smooth keyframe trajectory (downsample to 3-5 anchors)
        anchors_idx = np.linspace(0, len(ts) - 1, min(4, len(ts)), dtype=int)
        for idx in anchors_idx:
            keyframes.append((float(ts[idx]), float(smoothed_xs[idx])))

        # Ensure bounds cover [0.0, clip_duration]
        if keyframes[0][0] > 0.0:
            keyframes.insert(0, (0.0, keyframes[0][1]))
        if keyframes[-1][0] < clip_duration:
            keyframes.append((clip_duration, keyframes[-1][1]))

    return median_x, median_y, round(movement_spread, 3), primary_type, keyframes


def compute_crop_offsets(
    source_w: int,
    source_h: int,
    target_w: int,
    target_h: int,
    norm_x: float,
    norm_y: float = 0.5,
) -> Tuple[int, int, int, int]:
    """
    Compute scaled video dimensions and crop offsets (crop_x, crop_y).
    Ensures crop_x and crop_y are strictly even integers for YUV420p video codecs.
    Returns (scaled_w, scaled_h, crop_x, crop_y).
    """
    source_aspect = source_w / max(1, source_h)
    target_aspect = target_w / max(1, target_h)

    if source_aspect > target_aspect:
        # Source is wider than target: scale height to target_h, crop width horizontally
        scaled_h = target_h
        scaled_w = int(round(source_w * (target_h / source_h) / 2.0)) * 2
        max_crop_x = max(0, scaled_w - target_w)

        # Center crop window on subject's horizontal position
        ideal_crop_x = int(round(norm_x * scaled_w - target_w / 2.0))
        crop_x = max(0, min(max_crop_x, ideal_crop_x))
        # Ensure even integer
        crop_x -= crop_x % 2
        crop_y = 0
    elif source_aspect < target_aspect:
        # Source is taller than target: scale width to target_w, crop height vertically
        scaled_w = target_w
        scaled_h = int(round(source_h * (target_w / source_w) / 2.0)) * 2
        max_crop_y = max(0, scaled_h - target_h)

        ideal_crop_y = int(round(norm_y * scaled_h - target_h / 2.0))
        crop_y = max(0, min(max_crop_y, ideal_crop_y))
        crop_y -= crop_y % 2
        crop_x = 0
    else:
        # Exact aspect ratio match: no cropping needed
        scaled_w = target_w
        scaled_h = target_h
        crop_x = 0
        crop_y = 0

    return scaled_w, scaled_h, crop_x, crop_y


def build_framing_filter(
    source_w: int,
    source_h: int,
    target_w: int,
    target_h: int,
    crop_x: int,
    crop_y: int,
    keyframes: Optional[List[Tuple[float, float]]] = None,
    clip_duration: float = 10.0,
) -> Tuple[str, str]:
    """
    Construct robust FFmpeg video filter chain for smart scale & crop.
    Supports either rock-solid static crop or smooth linear pan if subject moves.
    Returns (filter_string, mode).
    """
    source_aspect = source_w / max(1, source_h)
    target_aspect = target_w / max(1, target_h)

    # Scale filter maintains aspect ratio without anamorphic stretching
    scale_part = (
        f"scale=w='if(gt(a,{target_w}/{target_h}),-2,{target_w})':"
        f"h='if(gt(a,{target_w}/{target_h}),{target_h},-2)'"
    )

    if source_aspect <= target_aspect:
        # Vertical or matching: use static crop
        filter_str = f"{scale_part},crop={target_w}:{target_h}:{crop_x}:{crop_y}"
        return filter_str, "smart_static"

    scaled_w = int(round(source_w * (target_h / source_h) / 2.0)) * 2
    max_crop_x = max(0, scaled_w - target_w)

    # Check if smooth pan is needed across keyframes
    if keyframes and len(keyframes) >= 2:
        x_start_norm = keyframes[0][1]
        x_end_norm = keyframes[-1][1]
        spread = abs(x_end_norm - x_start_norm)

        if spread >= 0.08 and max_crop_x > 0:
            # Significant horizontal subject shift: generate smooth linear pan
            start_cx = max(0, min(max_crop_x, int(round(x_start_norm * scaled_w - target_w / 2.0))))
            end_cx = max(0, min(max_crop_x, int(round(x_end_norm * scaled_w - target_w / 2.0))))
            dur = max(0.5, clip_duration)

            # FFmpeg crop expression evaluating x over time t
            pan_expr = f"min(max(0,{start_cx}+({end_cx}-{start_cx})*(t/{dur:.2f})),in_w-out_w)"
            filter_str = f"{scale_part},crop={target_w}:{target_h}:x='{pan_expr}':y=0"
            return filter_str, "smart_pan"

    # Default: stable static crop
    filter_str = f"{scale_part},crop={target_w}:{target_h}:{crop_x}:{crop_y}"
    return filter_str, "smart_static"


def resolve_smart_framing(
    video_path: Path,
    start_sec: float,
    end_sec: float,
    source_w: int,
    source_h: int,
    target_w: int,
    target_h: int,
    smart_framing: bool = True,
    job_id: Optional[str] = None,
    cache_path: Optional[Path] = None,
) -> FramingResult:
    """
    Main entry point for smart vertical reframing.
    1. Checks disk cache if cache_path is provided.
    2. If smart_framing is disabled or aspect ratio doesn't require horizontal cropping, returns center crop.
    3. Samples frames locally using OpenCV Haar Cascades (offline).
    4. Smooths trajectory and prevents jitter.
    5. Falls back safely to center crop if detection fails.
    6. Persists result to cache_path.
    """
    clip_dur = max(0.5, end_sec - start_sec)

    from app.media import compute_source_identity
    src_id = compute_source_identity(video_path)

    # 1. Check cached framing metadata
    if cache_path and cache_path.exists():
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            # Check candidate boundary match within 0.05s tolerance (Phase 5B)
            c_start = data.get("start_sec")
            c_end = data.get("end_sec")
            valid_boundaries = (
                c_start is not None
                and c_end is not None
                and abs(float(c_start) - start_sec) < 0.05
                and abs(float(c_end) - end_sec) < 0.05
            )

            # Check source identity match
            c_src_id = data.get("source_identity")
            valid_source = (not src_id) or (c_src_id == src_id)

            if (
                valid_boundaries
                and valid_source
                and data.get("target_w") == target_w
                and data.get("target_h") == target_h
                and data.get("smart_framing") == smart_framing
            ):
                return FramingResult(
                    mode=data.get("mode", "smart_static"),
                    has_subject=data.get("has_subject", False),
                    subject_type=data.get("subject_type"),
                    norm_x=data.get("norm_x", 0.5),
                    norm_y=data.get("norm_y", 0.5),
                    crop_x=data.get("crop_x", 0),
                    crop_y=data.get("crop_y", 0),
                    filter_string=data.get("filter_string", ""),
                    sample_count=data.get("sample_count", 0),
                    movement_spread=data.get("movement_spread", 0.0),
                    cached=True,
                )
        except Exception as exc:
            logger.debug("Failed reading framing cache: %s", exc)

    # Standard center crop fallback definition
    _, _, center_cx, center_cy = compute_crop_offsets(source_w, source_h, target_w, target_h, 0.5, 0.5)
    center_filter = (
        f"scale=w='if(gt(a,{target_w}/{target_h}),-2,{target_w})':"
        f"h='if(gt(a,{target_w}/{target_h}),{target_h},-2)',"
        f"crop={target_w}:{target_h}:{center_cx}:{center_cy}"
    )

    # If disabled by configuration or source already matches target ratio
    source_aspect = source_w / max(1, source_h)
    target_aspect = target_w / max(1, target_h)
    if not smart_framing or abs(source_aspect - target_aspect) < 0.01:
        res = FramingResult(
            mode="center_fallback" if not smart_framing else "standard_match",
            has_subject=False,
            subject_type=None,
            norm_x=0.5,
            norm_y=0.5,
            crop_x=center_cx,
            crop_y=center_cy,
            filter_string=center_filter,
            sample_count=0,
            movement_spread=0.0,
        )
        if cache_path:
            _persist_framing_cache(
                cache_path, res, target_w, target_h, smart_framing,
                start_sec=start_sec, end_sec=end_sec, source_identity=src_id,
            )
        return res

    # 2. Sample frames and detect subject
    detections = sample_video_detections(
        video_path=video_path,
        start_sec=start_sec,
        end_sec=end_sec,
        sample_fps=1.0,
        job_id=job_id,
    )

    if not detections:
        logger.info("No subjects detected in clip [%.1f, %.1f]; falling back to center crop", start_sec, end_sec)
        res = FramingResult(
            mode="center_fallback",
            has_subject=False,
            subject_type=None,
            norm_x=0.5,
            norm_y=0.5,
            crop_x=center_cx,
            crop_y=center_cy,
            filter_string=center_filter,
            sample_count=0,
            movement_spread=0.0,
        )
        if cache_path:
            _persist_framing_cache(
                cache_path, res, target_w, target_h, smart_framing,
                start_sec=start_sec, end_sec=end_sec, source_identity=src_id,
            )
        return res

    # 3. Smooth trajectory
    rep_x, rep_y, spread, stype, keyframes = smooth_trajectory(detections, clip_dur)

    # 4. Compute crop coordinate
    scaled_w, scaled_h, crop_x, crop_y = compute_crop_offsets(source_w, source_h, target_w, target_h, rep_x, rep_y)

    # 5. Build filter string
    filter_str, mode = build_framing_filter(
        source_w=source_w,
        source_h=source_h,
        target_w=target_w,
        target_h=target_h,
        crop_x=crop_x,
        crop_y=crop_y,
        keyframes=keyframes,
        clip_duration=clip_dur,
    )

    result = FramingResult(
        mode=mode,
        has_subject=True,
        subject_type=stype,
        norm_x=round(rep_x, 3),
        norm_y=round(rep_y, 3),
        crop_x=crop_x,
        crop_y=crop_y,
        filter_string=filter_str,
        sample_count=len(detections),
        movement_spread=spread,
    )

    if cache_path:
        _persist_framing_cache(
            cache_path, result, target_w, target_h, smart_framing,
            start_sec=start_sec, end_sec=end_sec, source_identity=src_id,
        )

    return result


def _persist_framing_cache(
    cache_path: Path,
    res: FramingResult,
    target_w: int,
    target_h: int,
    smart_framing: bool,
    start_sec: Optional[float] = None,
    end_sec: Optional[float] = None,
    source_identity: Optional[str] = None,
):
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        payload = asdict(res)
        payload["target_w"] = target_w
        payload["target_h"] = target_h
        payload["smart_framing"] = smart_framing
        if start_sec is not None:
            payload["start_sec"] = round(float(start_sec), 3)
        if end_sec is not None:
            payload["end_sec"] = round(float(end_sec), 3)
        if source_identity:
            payload["source_identity"] = source_identity

        from app.storage import atomic_write_json
        atomic_write_json(cache_path, payload, indent=2)
    except Exception as exc:
        logger.debug("Failed saving framing cache: %s", exc)
