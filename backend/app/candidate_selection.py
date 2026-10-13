import json
import logging
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from app.config import settings
from app.schemas import CandidateClip

logger = logging.getLogger("clipper.candidates")

# Common English stopwords to ignore when extracting topic keywords
STOPWORDS = {
    "a", "about", "above", "after", "again", "against", "all", "am", "an", "and",
    "any", "are", "aren't", "as", "at", "be", "because", "been", "before", "being",
    "below", "between", "both", "but", "by", "can", "cannot", "could", "did", "do",
    "does", "doing", "don't", "down", "during", "each", "few", "for", "from",
    "further", "had", "has", "have", "having", "he", "her", "here", "hers",
    "herself", "him", "himself", "his", "how", "i", "if", "in", "into", "is",
    "it", "its", "itself", "let's", "me", "more", "most", "my", "myself", "no",
    "nor", "not", "of", "off", "on", "once", "only", "or", "other", "ought", "our",
    "ours", "ourselves", "out", "over", "own", "same", "she", "should", "so", "some",
    "such", "than", "that", "the", "their", "theirs", "them", "themselves", "then",
    "there", "these", "they", "this", "those", "through", "to", "too", "under",
    "until", "up", "very", "was", "we", "were", "what", "when", "where", "which",
    "while", "who", "whom", "why", "with", "would", "you", "your", "yours",
    "yourself", "yourselves", "clip", "clips", "video", "make", "find", "get",
}

# Hook / opening patterns
HOOK_PATTERNS = [
    r"^(why|how|what|who|when|where|which|can you|did you|have you|could you)\b",
    r"^(the secret to|the truth about|the reason why|here is how|here's how)\b",
    r"^(stop doing|never|always|if you want|you need to|listen to this)\b",
    r"^(most people don't|in this video|number one|first of all)\b",
]


@dataclass
class ParsedInstructions:
    topics: Set[str] = field(default_factory=set)
    include_terms: List[str] = field(default_factory=list)
    exclude_terms: List[str] = field(default_factory=list)
    prefer_hooks: bool = False
    prefer_fast_pace: bool = False
    unsupported_notes: List[str] = field(default_factory=list)


def parse_instructions(instructions: Optional[str]) -> ParsedInstructions:
    """
    Safely and deterministically extract supported intent preferences from instruction text.
    Never executes user instructions as code or shell commands.
    """
    parsed = ParsedInstructions()
    if not instructions or not instructions.strip():
        return parsed

    text = instructions.strip()[:settings.MAX_INSTRUCTIONS_LENGTH]
    lower_text = text.lower()

    # 1. Extract quoted terms e.g. "machine learning" or 'growth'
    quoted_matches = re.findall(r"['\"]([^'\"]+)['\"]", text)
    for qm in quoted_matches:
        term = qm.strip().lower()
        if term:
            parsed.include_terms.append(term)
            parsed.topics.add(term)

    # 2. Extract exclude terms (e.g. "exclude pricing and billing", "avoid swearing")
    exclude_patterns = [
        r"(?:exclude|avoid|no|don't include|without)\s+['\"]?([a-zA-Z0-9_\-\s,]+?)['\"]?(?=[,\.;\n]|$)",
    ]
    for pat in exclude_patterns:
        for match in re.finditer(pat, lower_text):
            raw_val = match.group(1).strip()
            # Split by 'and', 'or', commas
            parts = re.split(r"\b(?:and|or)\b|,", raw_val)
            for p in parts:
                term = p.strip()
                if term and term not in STOPWORDS:
                    parsed.exclude_terms.append(term)

    # 3. Extract include terms (e.g. "include tips and tricks", "focus on python")
    include_patterns = [
        r"(?:include|must have|focus on|topic\s*:?|talk about)\s+['\"]?([a-zA-Z0-9_\-\s,]+?)['\"]?(?=[,\.;\n]|$)",
    ]
    for pat in include_patterns:
        for match in re.finditer(pat, lower_text):
            raw_val = match.group(1).strip()
            parts = re.split(r"\b(?:and|or)\b|,", raw_val)
            for p in parts:
                term = p.strip()
                if term and term not in STOPWORDS:
                    parsed.include_terms.append(term)
                    parsed.topics.add(term)

    # 4. Check hook preference
    if any(k in lower_text for k in ["hook", "opening", "attention", "first sentence", "question"]):
        parsed.prefer_hooks = True

    # 5. Check fast pace / silence preference
    if any(k in lower_text for k in ["silence", "pause", "fast paced", "fast-paced", "energetic", "remove silence"]):
        parsed.prefer_fast_pace = True

    # 6. Extract individual meaningful topic words
    words = re.findall(r"\b[a-zA-Z]{3,}\b", lower_text)
    for w in words:
        if (
            w not in STOPWORDS
            and w not in parsed.exclude_terms
            and not any(w in exc for exc in parsed.exclude_terms)
        ):
            parsed.topics.add(w)

    # Remove any topics that are excluded
    for exc in parsed.exclude_terms:
        if exc in parsed.topics:
            parsed.topics.remove(exc)

    # 7. Note unsupported intents (honest reporting)
    if any(k in lower_text for k in ["viral", "algorithm", "social media", "million views"]):
        parsed.unsupported_notes.append("Virality prediction is outside MVP scope; ranking is heuristic only.")

    return parsed


def calculate_temporal_iou(
    start_a: float, end_a: float, start_b: float, end_b: float
) -> float:
    """Calculate temporal Intersection over Union (IoU) between two time intervals."""
    intersection = max(0.0, min(end_a, end_b) - max(start_a, start_b))
    union = max(end_a, end_b) - min(start_a, start_b)
    if union <= 0.0:
        return 0.0
    return intersection / union


def score_candidate_window(
    start: float,
    end: float,
    target_duration: int,
    overlapping_segments: List[Dict[str, Any]],
    parsed_instructions: ParsedInstructions,
    source_duration: float,
) -> Tuple[float, List[str], str]:
    """
    Compute a normalized heuristic score (0.0 to 1.0) and human-readable score explanations.
    Score is a ranking aid, NOT a probability of going viral.
    """
    duration = end - start
    reasons: List[str] = []

    # Combined excerpt text
    excerpt_texts = [s.get("text", "").strip() for s in overlapping_segments if s.get("text")]
    full_excerpt = " ".join(excerpt_texts).strip()

    if not full_excerpt or duration <= 0:
        return 0.1, ["Insufficient speech text in window"], full_excerpt

    # Feature 1: Hook / Strong Opening (Weight ~ 0.25)
    first_seg_text = excerpt_texts[0].lower() if excerpt_texts else ""
    hook_score = 0.45
    is_hook = False

    if "?" in first_seg_text or re.search(r"^(why|how|what|who|when|where|which|can you|did you)\b", first_seg_text):
        hook_score = 1.0
        is_hook = True
        reasons.append("Begins with an engaging question")
    elif any(re.search(pat, first_seg_text) for pat in HOOK_PATTERNS):
        hook_score = 0.9
        is_hook = True
        reasons.append("Strong hook opening pattern")
    elif len(first_seg_text.split()) <= 7:
        hook_score = 0.75
        reasons.append("Punchy opening phrase")

    if parsed_instructions.prefer_hooks and is_hook:
        hook_score = min(1.0, hook_score + 0.15)
        reasons.append("Matches user hook preference")

    # Feature 2: Sentence Completeness (Weight ~ 0.20)
    complete_score = 0.5
    starts_capital = bool(re.match(r"^[A-Z]", excerpt_texts[0])) if excerpt_texts else False
    ends_punct = bool(re.search(r"[\.!\?]$", excerpt_texts[-1])) if excerpt_texts else False

    if starts_capital and ends_punct:
        complete_score = 1.0
        reasons.append("Begins and ends on complete sentence boundaries")
    elif ends_punct:
        complete_score = 0.8
        reasons.append("Ends on a complete thought")
    elif starts_capital:
        complete_score = 0.7
        reasons.append("Clean sentence opening")

    # Feature 3: Speech Density (Weight ~ 0.20)
    spoken_seconds = 0.0
    for s in overlapping_segments:
        s_start = max(start, float(s.get("start", 0.0)))
        s_end = min(end, float(s.get("end", 0.0)))
        if s_end > s_start:
            spoken_seconds += (s_end - s_start)

    density = spoken_seconds / duration if duration > 0 else 0.0
    if density >= 0.70:
        density_score = 1.0
        reasons.append(f"High speech density ({int(density * 100)}%)")
    elif density >= 0.45:
        density_score = 0.75
    else:
        density_score = 0.3
        reasons.append("Penalized for low speech activity")

    # Feature 4: Pause Penalty (Weight ~ 0.15)
    max_pause = 0.0
    for idx in range(len(overlapping_segments) - 1):
        gap = float(overlapping_segments[idx + 1].get("start", 0.0)) - float(overlapping_segments[idx].get("end", 0.0))
        if gap > max_pause:
            max_pause = gap

    if max_pause <= 1.0:
        pause_score = 1.0
    elif max_pause <= 2.2:
        pause_score = 0.7
    else:
        pause_score = 0.25
        reasons.append(f"Penalized for long pause ({max_pause:.1f}s)")

    if parsed_instructions.prefer_fast_pace and max_pause > 1.5:
        pause_score = max(0.1, pause_score - 0.2)
        reasons.append("Penalized per fast-pace instruction")

    # Feature 5: Duration Fit (Weight ~ 0.10)
    dur_err = abs(duration - target_duration) / target_duration
    if dur_err <= 0.05:
        dur_fit_score = 1.0
        reasons.append("Near-perfect duration fit")
    elif dur_err <= 0.15:
        dur_fit_score = 0.85
    else:
        dur_fit_score = max(0.2, 1.0 - dur_err)

    # Feature 6: Topic Keyword & Include / Exclude Terms
    instruction_score_adj = 0.0
    excerpt_lower = full_excerpt.lower()

    # Exclude terms check
    has_excluded = False
    for exc in parsed_instructions.exclude_terms:
        if exc and exc in excerpt_lower:
            instruction_score_adj -= 0.6
            has_excluded = True
            reasons.append(f"Contains excluded phrase: '{exc}'")
            break

    # Include terms check
    for inc in parsed_instructions.include_terms:
        if inc and inc in excerpt_lower:
            instruction_score_adj += 0.25
            reasons.append(f"Matches required phrase: '{inc}'")

    # Topics keyword check (supports exact substring or root stem match)
    matched_topics = []
    excerpt_words = [re.sub(r"[^\w]", "", w) for w in excerpt_lower.split()]
    for top in parsed_instructions.topics:
        if not top:
            continue
        if top in excerpt_lower:
            matched_topics.append(top)
        elif len(top) >= 5 and any(
            (len(w) >= 5 and (w.startswith(top[:5]) or top.startswith(w[:5])))
            for w in excerpt_words
        ):
            matched_topics.append(top)

    if matched_topics:
        instruction_score_adj += min(0.3, len(matched_topics) * 0.1)
        reasons.append(f"Matches requested topic: {', '.join(matched_topics[:3])}")

    # Combine weighted components
    base_score = (
        0.25 * hook_score
        + 0.20 * complete_score
        + 0.20 * density_score
        + 0.15 * pause_score
        + 0.10 * dur_fit_score
    )

    final_score = base_score + instruction_score_adj
    if has_excluded:
        final_score = min(0.15, final_score)

    final_score = max(0.05, min(0.98, final_score))
    final_score = round(final_score, 2)

    if not reasons:
        reasons.append("Consistent speech flow")

    return final_score, reasons, full_excerpt


def generate_candidate_clips(
    job_id: str,
    segments: List[Dict[str, Any]],
    source_duration: float,
    target_durations: List[int],
    instructions: Optional[str] = None,
    aspect_ratio: str = "9:16",
    max_per_duration: Optional[int] = None,
    iou_threshold: Optional[float] = None,
    target_clip_count: Optional[int] = None,
) -> List[CandidateClip]:
    """
    Generate, score, rank, and deduplicate candidate clip ranges.
    Returns deterministic list of CandidateClip objects up to target_clip_count (or max_per_duration).
    Never duplicates or fabricates clips to satisfy requested count.
    """
    if iou_threshold is None:
        iou_threshold = settings.CANDIDATE_OVERLAP_IOU_THRESHOLD

    # Determine limit on total clips to return
    total_requested = (
        target_clip_count
        if target_clip_count is not None and target_clip_count > 0
        else (max_per_duration or settings.MAX_CANDIDATES_PER_DURATION) * len(target_durations)
    )
    total_requested = min(total_requested, getattr(settings, "MAX_CLIPS_PER_JOB", 30))

    if not segments or source_duration <= 0.0:
        logger.info("Empty transcript segments or invalid source duration, returning 0 candidates")
        return []

    parsed_inst = parse_instructions(instructions)

    raw_candidates_by_duration: Dict[int, List[Dict[str, Any]]] = {d: [] for d in target_durations}

    # Generate windows for each supported target duration
    for target_dur in target_durations:
        # Check duration limit: Reject/skip target duration that exceeds source duration
        if target_dur > source_duration:
            logger.info(
                f"Skipping target duration {target_dur}s: exceeds source duration ({source_duration:.1f}s)"
            )
            continue

        for i, start_seg in enumerate(segments):
            start_t = max(0.0, float(start_seg.get("start", 0.0)))
            ideal_end_t = start_t + target_dur

            # If ideal end point is beyond source duration by more than small tolerance, skip starting here
            if ideal_end_t > source_duration + 0.5:
                continue

            # Snap end time to nearest segment boundary near ideal_end_t
            best_end_t = None
            min_dist = float("inf")

            for k in range(i, len(segments)):
                k_end = float(segments[k].get("end", 0.0))
                dist = abs(k_end - ideal_end_t)
                if dist < min_dist and dist <= 2.5:
                    min_dist = dist
                    best_end_t = k_end

            if best_end_t is None:
                best_end_t = min(source_duration, ideal_end_t)
            else:
                best_end_t = min(source_duration, best_end_t)

            start_t = round(start_t, 2)
            end_t = round(best_end_t, 2)
            duration = round(end_t - start_t, 2)

            # Enforce non-negative, ordered timestamps inside source boundaries
            if start_t < 0.0 or start_t >= end_t or end_t > source_duration:
                continue

            # Boundary fit validation: duration must be at least 65% of target
            if duration < min(5.0, target_dur * 0.65):
                continue

            # Identify overlapping segments
            overlapping = [
                s for s in segments
                if float(s.get("end", 0.0)) > start_t and float(s.get("start", 0.0)) < end_t
            ]

            if not overlapping:
                continue

            # Calculate active speech duration inside window
            spoken_sec = sum(
                max(0.0, min(end_t, float(s.get("end", 0.0))) - max(start_t, float(s.get("start", 0.0))))
                for s in overlapping
            )
            # Require minimum active speech to avoid pure silence windows
            if spoken_sec < min(4.0, duration * 0.25):
                continue

            score, reasons, excerpt = score_candidate_window(
                start=start_t,
                end=end_t,
                target_duration=target_dur,
                overlapping_segments=overlapping,
                parsed_instructions=parsed_inst,
                source_duration=source_duration,
            )

            raw_candidates_by_duration[target_dur].append({
                "start_seconds": start_t,
                "end_seconds": end_t,
                "duration_seconds": duration,
                "target_duration": target_dur,
                "score": score,
                "score_reasons": reasons,
                "transcript_excerpt": excerpt,
                "aspect_ratio": aspect_ratio,
            })

    # Combine all raw candidates and sort descending by score, tie-break by start_seconds
    all_raw_candidates: List[Dict[str, Any]] = []
    for d_cands in raw_candidates_by_duration.values():
        all_raw_candidates.extend(d_cands)
    all_raw_candidates.sort(key=lambda c: (-c["score"], c["start_seconds"]))

    # Deduplicate candidates across transcript using Non-Maximum Suppression (NMS)
    kept: List[Dict[str, Any]] = []
    for cand in all_raw_candidates:
        is_dup = False
        for k in kept:
            iou = calculate_temporal_iou(
                cand["start_seconds"], cand["end_seconds"],
                k["start_seconds"], k["end_seconds"]
            )
            if iou >= iou_threshold:
                is_dup = True
                break

        if not is_dup:
            kept.append(cand)
            if len(kept) >= total_requested:
                break

    final_candidates: List[CandidateClip] = []
    for idx, k in enumerate(kept, start=1):
        candidate_id = f"cand_{idx}"
        final_candidates.append(
            CandidateClip(
                candidate_id=candidate_id,
                start_seconds=k["start_seconds"],
                end_seconds=k["end_seconds"],
                duration_seconds=k["duration_seconds"],
                target_duration=k["target_duration"],
                score=k["score"],
                score_reasons=k["score_reasons"],
                transcript_excerpt=k["transcript_excerpt"],
                aspect_ratio=k["aspect_ratio"],
            )
        )

    # Sort final candidates: primary by target duration, secondary by score descending
    final_candidates.sort(key=lambda c: (c.target_duration, -c.score))
    return final_candidates


def save_candidates_atomic(candidates_data: Dict[str, Any], output_path: Path):
    """Save candidate list data to JSON file atomically."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(".tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(candidates_data, f, indent=2, ensure_ascii=False)
        tmp_path.replace(output_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except Exception:
                pass


def select_and_persist_candidates(
    job_id: str,
    job_dir: Path,
    source_duration: float,
    durations: List[int],
    aspect_ratio: str = "9:16",
    instructions: Optional[str] = None,
    target_clip_count: int = 3,
) -> Dict[str, Any]:
    """
    Load transcript.json for job, run candidate selection, and atomically persist candidates.json.
    """
    transcript_path = job_dir / "transcript.json"
    segments: List[Dict[str, Any]] = []

    if transcript_path.exists():
        try:
            with open(transcript_path, "r", encoding="utf-8") as f:
                tdata = json.load(f)
                segments = tdata.get("segments", [])
        except Exception as exc:
            logger.warning(f"Failed to read transcript.json in {job_dir}: {exc}")

    candidates = generate_candidate_clips(
        job_id=job_id,
        segments=segments,
        source_duration=source_duration,
        target_durations=durations,
        instructions=instructions,
        aspect_ratio=aspect_ratio,
        target_clip_count=target_clip_count,
    )

    parsed_inst = parse_instructions(instructions)
    instructions_summary = None
    if instructions and instructions.strip():
        instructions_summary = {
            "applied": True,
            "raw_text": instructions.strip()[:settings.MAX_INSTRUCTIONS_LENGTH],
            "topics": sorted(list(parsed_inst.topics)),
            "include_terms": parsed_inst.include_terms,
            "exclude_terms": parsed_inst.exclude_terms,
            "prefer_hooks": parsed_inst.prefer_hooks,
            "prefer_fast_pace": parsed_inst.prefer_fast_pace,
            "unsupported_notes": parsed_inst.unsupported_notes,
        }

    actual_count = len(candidates)
    if actual_count < target_clip_count:
        explanation = (
            f"{actual_count} of {target_clip_count} requested clips generated. "
            "The source video transcript had limited non-overlapping speech sections suitable for highlights."
        )
    else:
        explanation = f"{actual_count} of {target_clip_count} requested clips generated."

    result_payload = {
        "job_id": job_id,
        "source_duration": round(source_duration, 2),
        "aspect_ratio": aspect_ratio,
        "requested_clip_count": target_clip_count,
        "candidate_count": actual_count,
        "explanation": explanation,
        "candidates": [c.model_dump() for c in candidates],
        "instructions_summary": instructions_summary,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    candidates_path = job_dir / "candidates.json"
    save_candidates_atomic(result_payload, candidates_path)

    top_score = max((c.score for c in candidates), default=None)
    summary = {
        "has_candidates": True,
        "candidate_count": actual_count,
        "requested_clip_count": target_clip_count,
        "explanation": explanation,
        "durations": durations,
        "top_score": top_score,
        "instructions_applied": bool(instructions_summary),
    }

    return {
        "summary": summary,
        "candidates": result_payload,
    }
