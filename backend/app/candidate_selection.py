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

logger = logging.getLogger("ezy_clipper.candidates")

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
    r"^(why|how|what|who|when|where|which|can you|did you|have you|could you|would you|do you)\b",
    r"^(the secret to|the truth about|the reason why|here is how|here's how|imagine if)\b",
    r"^(stop doing|never|always|if you want|you need to|listen to this|pay attention)\b",
    r"^(most people don't|in this video|number one|first of all|what happens when)\b",
]

# Ambiguous opening pronouns that imply missing context
DANGLING_PRONOUNS = {
    "he", "she", "it", "they", "him", "her", "them", "his", "their", "its", "this", "that", "these", "those"
}

# Hanging opening conjunctions that imply starting mid-sentence
DANGLING_CONJUNCTIONS = {
    "and", "but", "so", "or", "because", "although", "however", "therefore", "furthermore", "anyway"
}

# Words indicating punchlines, surprising statements, useful insights, or emotional impact
INSIGHT_KEYWORDS = {
    "secret", "truth", "mistake", "never", "key", "lesson", "surprising", "actually",
    "important", "remember", "imagine", "best part", "crucial", "game changer",
    "breakthrough", "mind-blowing", "crazy", "warning", "tip", "hack", "rule",
    "proven", "powerful", "huge", "essential", "fundamental", "critical", "revealed",
}

# Conclusive wrapping patterns
CONCLUSION_PATTERNS = [
    r"\b(in conclusion|that is why|that's why|and that is how|and that's how|the takeaway is|the takeaway|in the end|finally|remember this|the bottom line is|the result was)\b"
]

# Trailing conjunctions indicating cut off speech at window end
TRAILING_CONJUNCTIONS = {
    "and", "but", "or", "because", "if", "so", "when", "while", "with", "to", "that", "as"
}


class CandidateWindowScore(tuple):
    """
    3-tuple subclass (score, score_reasons, transcript_excerpt) for 100% backward compatibility,
    with additional attributes for breakdown and warnings.
    """
    def __new__(cls, score: float, reasons: List[str], excerpt: str, breakdown: Optional[Dict[str, float]] = None, warnings: Optional[List[str]] = None):
        return super().__new__(cls, (score, reasons, excerpt))

    def __init__(self, score: float, reasons: List[str], excerpt: str, breakdown: Optional[Dict[str, float]] = None, warnings: Optional[List[str]] = None):
        self.score = score
        self.reasons = reasons
        self.excerpt = excerpt
        self.breakdown = breakdown or {}
        self.warnings = warnings or []


def calculate_transcript_similarity(text_a: str, text_b: str) -> float:
    """Calculate token-based Jaccard similarity between two transcript excerpts."""
    words_a = set(re.findall(r"\b\w{3,}\b", text_a.lower())) - STOPWORDS
    words_b = set(re.findall(r"\b\w{3,}\b", text_b.lower())) - STOPWORDS
    if not words_a or not words_b:
        return 0.0
    intersection = words_a.intersection(words_b)
    union = words_a.union(words_b)
    if not union:
        return 0.0
    return len(intersection) / len(union)


def generate_suggested_metadata(
    candidate_id: str,
    start_t: float,
    end_t: float,
    transcript_excerpt: str,
    aspect_ratio: str,
    job_title_hint: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate creator export metadata suggestions based on transcript content and aspect ratio."""
    clean_text = transcript_excerpt.strip()
    sentences = re.split(r"(?<=[.!?])\s+", clean_text)
    candidate_title = ""
    for s in sentences:
        s_clean = s.strip().rstrip(".!?")
        if len(s_clean.split()) >= 3:
            candidate_title = s_clean
            break

    if not candidate_title:
        candidate_title = clean_text[:50].strip()

    words = candidate_title.split()[:8]
    raw_title = " ".join(words)
    title = " ".join(w.capitalize() if w.lower() not in STOPWORDS else w.lower() for w in raw_title.split())
    if title:
        title = title[0].upper() + title[1:]
    else:
        title = f"Highlight {candidate_id.replace('cand_', '#')}"

    desc = clean_text[:180].strip()
    if len(clean_text) > 180:
        desc += "..."

    content_words = [
        re.sub(r"[^\w]", "", w.lower())
        for w in clean_text.split()
        if len(w) >= 4 and w.lower() not in STOPWORDS
    ]
    word_counts: Dict[str, int] = {}
    for w in content_words:
        if w:
            word_counts[w] = word_counts.get(w, 0) + 1
    top_words = sorted(word_counts.keys(), key=lambda k: word_counts[k], reverse=True)[:3]

    hashtags = [f"#{tw.capitalize()}" for tw in top_words]

    if aspect_ratio == "9:16":
        for tag in ["#Shorts", "#Reels", "#ViralClip"]:
            if tag not in hashtags and len(hashtags) < 5:
                hashtags.append(tag)
        target_platform = "YouTube Shorts / TikTok / Instagram Reels"
    elif aspect_ratio == "1:1":
        for tag in ["#Video", "#Content", "#Social"]:
            if tag not in hashtags and len(hashtags) < 5:
                hashtags.append(tag)
        target_platform = "Instagram Feed / LinkedIn"
    else:
        for tag in ["#YouTube", "#Video"]:
            if tag not in hashtags and len(hashtags) < 5:
                hashtags.append(tag)
        target_platform = "YouTube / Landscape"

    return {
        "suggested_title": title[:70],
        "suggested_description": desc,
        "suggested_hashtags": hashtags,
        "target_platform": target_platform,
    }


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
    speech_boundary_quality: str = "safe",
    audio_profile: Optional[Any] = None,
    words: Optional[List[Dict[str, Any]]] = None,
) -> CandidateWindowScore:
    """
    Compute a normalized heuristic score (0.0 to 1.0) and human-readable score explanations.
    Evaluates:
      1. Hook / opening question / punchy lead (0.25)
      2. Context completeness / standalone understandability (0.20)
      3. Sentence completeness & conclusion delivery (0.15)
      4. Speech density & natural cadence (0.15)
      5. Key insights & memorable statements (0.15)
      6. Duration fit (0.10)
    Score is a ranking aid, NOT a probability of going viral.
    """
    duration = end - start
    reasons: List[str] = []
    context_warnings: List[str] = []

    # Combined excerpt text
    excerpt_texts = [s.get("text", "").strip() for s in overlapping_segments if s.get("text")]
    full_excerpt = " ".join(excerpt_texts).strip()

    if not full_excerpt or duration <= 0:
        breakdown_empty = {
            "hook": 0.1,
            "context": 0.1,
            "conclusion": 0.1,
            "speech_density": 0.1,
            "insight": 0.1,
            "duration_fit": 0.1,
        }
        return CandidateWindowScore(0.1, ["Insufficient speech text in window"], full_excerpt, breakdown_empty, ["Empty speech window"])

    words_in_excerpt = [w for w in full_excerpt.split() if w]
    first_few_words = [re.sub(r"[^\w]", "", w.lower()) for w in words_in_excerpt[:4]]

    # ---------------------------------------------------------
    # Feature 1: Hook / Strong Opening (Weight: 0.25)
    # ---------------------------------------------------------
    first_seg_text = excerpt_texts[0].lower() if excerpt_texts else ""
    hook_score = 0.50
    is_hook = False

    if "?" in first_seg_text or re.search(r"^(why|how|what|who|when|where|which|can you|did you|could you|have you|would you|do you)\b", first_seg_text):
        hook_score = 1.0
        is_hook = True
        reasons.append("Begins with an engaging question")
    elif any(re.search(pat, first_seg_text) for pat in HOOK_PATTERNS):
        hook_score = 0.95
        is_hook = True
        reasons.append("Strong hook opening pattern")
    elif len(first_seg_text.split()) <= 7 and not any(w in ("um", "uh", "like") for w in first_few_words[:2]):
        hook_score = 0.80
        reasons.append("Punchy opening phrase")
    elif any(w in ("um", "uh", "like", "basically", "so") for w in first_few_words[:2]):
        hook_score = 0.35
        reasons.append("Opener starts with filler or hesitation")

    if parsed_instructions.prefer_hooks and is_hook:
        hook_score = min(1.0, hook_score + 0.15)
        reasons.append("Matches user hook preference")

    # ---------------------------------------------------------
    # Feature 2: Standalone Context Completeness (Weight: 0.20)
    # ---------------------------------------------------------
    # Check if opening word is an ambiguous dangling pronoun or hanging conjunction
    context_score = 0.85
    first_word_clean = first_few_words[0] if first_few_words else ""

    if first_word_clean in DANGLING_PRONOUNS:
        context_score = 0.45
        context_warnings.append(f"Opens with reference pronoun ('{first_word_clean}') without prior context")
        reasons.append(f"Penalized for dangling opening pronoun ('{first_word_clean}')")
    elif first_word_clean in DANGLING_CONJUNCTIONS:
        context_score = 0.55
        context_warnings.append(f"Opens mid-sentence with conjunction ('{first_word_clean}')")
        reasons.append(f"Penalized for hanging opening conjunction ('{first_word_clean}')")
    else:
        context_score = 1.0
        reasons.append("Self-contained opening without dangling references")

    # ---------------------------------------------------------
    # Feature 3: Sentence Completeness & Conclusion (Weight: 0.15)
    # ---------------------------------------------------------
    complete_score = 0.50
    starts_capital = bool(re.match(r"^[A-Z]", excerpt_texts[0])) if excerpt_texts else False
    ends_punct = bool(re.search(r"[\.!\?]$", excerpt_texts[-1])) if excerpt_texts else False
    last_word_clean = re.sub(r"[^\w]", "", words_in_excerpt[-1].lower()) if words_in_excerpt else ""

    has_conclusion = bool(any(re.search(pat, full_excerpt.lower()) for pat in CONCLUSION_PATTERNS))

    if has_conclusion:
        complete_score = 1.0
        reasons.append("Delivers a clear conclusion and takeaway")
    elif starts_capital and ends_punct:
        complete_score = 0.90
        reasons.append("Begins and ends on complete sentence boundaries")
    elif ends_punct:
        complete_score = 0.80
        reasons.append("Ends on a complete thought")
    elif starts_capital:
        complete_score = 0.65
        reasons.append("Clean sentence opening")

    # Check trailing cutoffs
    if last_word_clean in TRAILING_CONJUNCTIONS or full_excerpt.endswith("...") or full_excerpt.endswith(","):
        complete_score = max(0.20, complete_score - 0.35)
        context_warnings.append(f"Ends abruptly mid-thought on '{last_word_clean}'")
        reasons.append(f"Penalized for trailing cut-off thought ('{last_word_clean}')")

    # ---------------------------------------------------------
    # Feature 4: Speech Density & Silence (Weight: 0.15)
    # ---------------------------------------------------------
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
        density_score = 0.30
        reasons.append("Penalized for low speech activity")
        context_warnings.append("Low speech activity or excessive dead air")

    # Pause Penalty
    max_pause = 0.0
    for idx in range(len(overlapping_segments) - 1):
        gap = float(overlapping_segments[idx + 1].get("start", 0.0)) - float(overlapping_segments[idx].get("end", 0.0))
        if gap > max_pause:
            max_pause = gap

    if max_pause <= 1.0:
        pause_score = 1.0
    elif max_pause <= 2.2:
        pause_score = 0.70
    else:
        pause_score = 0.25
        reasons.append(f"Penalized for long pause ({max_pause:.1f}s)")
        context_warnings.append(f"Contains {max_pause:.1f}s speech pause")

    if parsed_instructions.prefer_fast_pace and max_pause > 1.5:
        pause_score = max(0.1, pause_score - 0.2)
        reasons.append("Penalized per fast-pace instruction")

    # ---------------------------------------------------------
    # Feature 5: Insight & Impactful Phrasing (Weight: 0.15)
    # ---------------------------------------------------------
    excerpt_lower = full_excerpt.lower()
    matched_insight_words = [kw for kw in INSIGHT_KEYWORDS if re.search(rf"\b{kw}\b", excerpt_lower)]
    has_exclamation = "!" in full_excerpt
    has_contrast = bool(re.search(r"\b(however|instead|suddenly|but actually|turned out|the problem is)\b", excerpt_lower))

    if len(matched_insight_words) >= 2 or (matched_insight_words and has_contrast):
        insight_score = 1.0
        reasons.append("High insight density and memorable phrasing")
    elif matched_insight_words or has_contrast or has_exclamation:
        insight_score = 0.80
        reasons.append("Contains key insight terminology or contrast")
    else:
        insight_score = 0.50

    # ---------------------------------------------------------
    # Feature 6: Duration Fit (Weight: 0.10)
    # ---------------------------------------------------------
    dur_err = abs(duration - target_duration) / target_duration
    if dur_err <= 0.05:
        dur_fit_score = 1.0
        reasons.append("Near-perfect duration fit")
    elif dur_err <= 0.15:
        dur_fit_score = 0.85
    else:
        dur_fit_score = max(0.2, 1.0 - dur_err)

    # ---------------------------------------------------------
    # Feature 7: Topic Keyword & Include / Exclude Terms
    # ---------------------------------------------------------
    instruction_score_adj = 0.0

    # Exclude terms check
    has_excluded = False
    for exc in parsed_instructions.exclude_terms:
        if exc and exc in excerpt_lower:
            instruction_score_adj -= 0.60
            has_excluded = True
            reasons.append(f"Contains excluded phrase: '{exc}'")
            context_warnings.append(f"Contains excluded topic phrase: '{exc}'")
            break

    # Include terms check
    for inc in parsed_instructions.include_terms:
        if inc and inc in excerpt_lower:
            instruction_score_adj += 0.25
            reasons.append(f"Matches required phrase: '{inc}'")

    # Topics keyword check (supports exact substring or root stem match)
    matched_topics = []
    excerpt_words_clean = [re.sub(r"[^\w]", "", w) for w in excerpt_lower.split()]
    for top in parsed_instructions.topics:
        if not top:
            continue
        if top in excerpt_lower:
            matched_topics.append(top)
        elif len(top) >= 5 and any(
            (len(w) >= 5 and (w.startswith(top[:5]) or top.startswith(w[:5])))
            for w in excerpt_words_clean
        ):
            matched_topics.append(top)

    if matched_topics:
        instruction_score_adj += min(0.3, len(matched_topics) * 0.1)
        reasons.append(f"Matches requested topic: {', '.join(matched_topics[:3])}")

    # Boundary Quality Penalty / Bonus
    boundary_score_adj = 0.0
    if speech_boundary_quality == "truncation_risk":
        boundary_score_adj = -0.08
        context_warnings.append("Potential syllable cut at speech boundary")
    elif speech_boundary_quality == "adjusted":
        boundary_score_adj = 0.03

    # Combine weighted components
    # Weights sum to 1.0: 0.25 + 0.20 + 0.15 + 0.15 + 0.15 + 0.10 = 1.0
    audio_score = None
    if audio_profile and getattr(audio_profile, "is_valid", False):
        try:
            from app.audio_analysis import compute_window_audio_score
            raw_audio_score, audio_reasons = compute_window_audio_score(
                start_sec=start,
                end_sec=end,
                energy_profile=audio_profile,
                speech_words=words,
            )
            audio_score = raw_audio_score
            if audio_reasons:
                reasons.extend(audio_reasons)
            # Calibrated speech cadence: 45% density, 20% pause, 35% audio expressiveness
            combined_speech_score = 0.45 * density_score + 0.20 * pause_score + 0.35 * audio_score
        except Exception as a_exc:
            logger.debug("Error computing window audio score: %s", a_exc)
            combined_speech_score = 0.70 * density_score + 0.30 * pause_score
    else:
        combined_speech_score = 0.70 * density_score + 0.30 * pause_score

    base_score = (
        0.25 * hook_score
        + 0.20 * context_score
        + 0.15 * complete_score
        + 0.15 * combined_speech_score
        + 0.15 * insight_score
        + 0.10 * dur_fit_score
    )

    final_score = base_score + instruction_score_adj + boundary_score_adj
    if has_excluded:
        final_score = min(0.15, final_score)

    final_score = max(0.05, min(0.98, final_score))
    final_score = round(final_score, 2)

    if not reasons:
        reasons.append("Consistent speech flow")

    score_breakdown = {
        "hook": round(hook_score, 2),
        "context": round(context_score, 2),
        "conclusion": round(complete_score, 2),
        "speech_density": round(combined_speech_score, 2),
        "cadence": round(combined_speech_score, 2),
        "insight": round(insight_score, 2),
        "duration_fit": round(dur_fit_score, 2),
    }
    if audio_score is not None:
        score_breakdown["audio_energy"] = round(audio_score, 2)

    return CandidateWindowScore(
        score=final_score,
        reasons=reasons,
        excerpt=full_excerpt,
        breakdown=score_breakdown,
        warnings=context_warnings,
    )


def extract_all_words(segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Flatten and sort all valid word entries from transcript segments."""
    words: List[Dict[str, Any]] = []
    for s in segments:
        for w in s.get("words", []) or []:
            text = (w.get("word") or "").strip()
            try:
                start = float(w.get("start", 0.0))
                end = float(w.get("end", 0.0))
            except (ValueError, TypeError):
                continue
            if end > start and text:
                words.append({
                    "word": text,
                    "start": start,
                    "end": end,
                    "probability": w.get("probability"),
                })
    words.sort(key=lambda w: w["start"])
    return words


def snap_speech_boundaries(
    start_t: float,
    end_t: float,
    target_dur: int,
    words: List[Dict[str, Any]],
    source_duration: float,
) -> Tuple[float, float, str, Optional[str], List[str]]:
    """
    Snap candidate start and end times to clean word and sentence boundaries.
    Prevents mid-word cuts and abrupt audio truncation.
    Preserves target duration constraints and source duration bounds.
    Returns: (snapped_start, snapped_end, speech_boundary_quality, speech_boundary_warning, boundary_notes)
    """
    if not words:
        return start_t, end_t, "safe", None, []

    quality = "safe"
    warning: Optional[str] = None
    notes: List[str] = []
    adjusted_start = False
    adjusted_end = False

    # 1. Start boundary check: detect mid-word cut
    cutting_start_word = None
    for w in words:
        if w["start"] < start_t < w["end"]:
            if (start_t - w["start"] > 0.03) and (w["end"] - start_t > 0.03):
                cutting_start_word = w
                break

    if cutting_start_word:
        proposed_start = round(cutting_start_word["start"] - 0.05, 2)
        if proposed_start < 0.0:
            start_t = 0.0
            quality = "truncation_risk"
            warning = "Start boundary cuts mid-word; beginning of video reached"
            notes.append("Speech boundary warning: potential mid-word cut at start")
        elif (end_t - proposed_start) > target_dur + 2.5:
            start_t = max(0.0, proposed_start)
            quality = "truncation_risk"
            warning = "Start boundary cuts mid-word; extending would exceed duration limit"
            notes.append("Speech boundary warning: potential mid-word cut at start")
        else:
            start_t = proposed_start
            adjusted_start = True
            notes.append("Aligned start before spoken word to prevent mid-word cut")
    else:
        # If start_t is slightly before an upcoming word (<= 0.35s), snap to word onset
        for w in words:
            if 0.0 <= (w["start"] - start_t) <= 0.35:
                start_t = max(0.0, round(w["start"] - 0.05, 2))
                break

    # 2. End boundary check: detect mid-word cut
    cutting_end_word = None
    for w in words:
        if w["start"] < end_t < w["end"]:
            if (end_t - w["start"] > 0.03) and (w["end"] - end_t > 0.03):
                cutting_end_word = w
                break

    if cutting_end_word:
        proposed_end = round(cutting_end_word["end"] + 0.08, 2)
        if proposed_end > source_duration:
            end_t = min(source_duration, proposed_end)
            quality = "truncation_risk"
            warning = "End boundary cuts mid-word; video bounds limit reached"
            notes.append("Speech boundary warning: potential abrupt cut at clip end")
        elif (proposed_end - start_t) > target_dur + 3.0:
            end_t = min(source_duration, proposed_end)
            quality = "truncation_risk"
            warning = "End boundary cuts mid-word; extending would exceed duration limit"
            notes.append("Speech boundary warning: potential abrupt cut at clip end")
        else:
            end_t = proposed_end
            adjusted_end = True
            if re.search(r"[\.\?!]$", cutting_end_word["word"]):
                notes.append("Aligned end to natural speech pause / sentence boundary")
            else:
                notes.append("Extended end past spoken word to complete utterance")
    else:
        # Look for nearby sentence boundary (punctuation or pause >= 0.25s) within +/- 1.2s
        best_boundary_word = None
        best_diff = float("inf")

        for i, w in enumerate(words):
            if abs(w["end"] - end_t) <= 1.2:
                has_punct = bool(re.search(r"[\.\?!,;:]$", w["word"]))
                has_pause = False
                if i + 1 < len(words):
                    gap = words[i + 1]["start"] - w["end"]
                    if gap >= 0.25:
                        has_pause = True
                else:
                    has_pause = True

                if has_punct or has_pause:
                    diff = abs(w["end"] - end_t)
                    if diff < best_diff:
                        best_diff = diff
                        best_boundary_word = w

        if best_boundary_word:
            proposed_end = min(source_duration, round(best_boundary_word["end"] + 0.08, 2))
            dur = proposed_end - start_t
            if (0.65 * target_dur <= dur <= target_dur + 2.5) and (proposed_end <= source_duration):
                end_t = proposed_end
                adjusted_end = True
                notes.append("Aligned end to natural speech pause / sentence boundary")

    start_t = max(0.0, round(start_t, 2))
    end_t = min(source_duration, round(end_t, 2))

    if (adjusted_start or adjusted_end) and quality != "truncation_risk":
        quality = "adjusted"

    return start_t, end_t, quality, warning, notes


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
    audio_profile: Optional[Any] = None,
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
    all_words = extract_all_words(segments)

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

            # Apply speech boundary snapping to avoid mid-word cuts and abrupt audio truncation
            start_t, best_end_t, bound_quality, bound_warning, bound_notes = snap_speech_boundaries(
                start_t=start_t,
                end_t=best_end_t,
                target_dur=target_dur,
                words=all_words,
                source_duration=source_duration,
            )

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

            window_res = score_candidate_window(
                start=start_t,
                end=end_t,
                target_duration=target_dur,
                overlapping_segments=overlapping,
                parsed_instructions=parsed_inst,
                source_duration=source_duration,
                speech_boundary_quality=bound_quality,
                audio_profile=audio_profile,
                words=all_words,
            )

            score = window_res.score
            reasons = list(window_res.reasons)
            excerpt = window_res.excerpt
            score_breakdown = getattr(window_res, "breakdown", {})
            context_warnings = list(getattr(window_res, "warnings", []))

            # Append speech boundary quality explanations if any
            if bound_notes:
                reasons.extend(bound_notes)
            if bound_warning and bound_warning not in context_warnings:
                context_warnings.append(bound_warning)

            raw_candidates_by_duration[target_dur].append({
                "start_seconds": start_t,
                "end_seconds": end_t,
                "duration_seconds": duration,
                "target_duration": target_dur,
                "score": score,
                "score_reasons": reasons,
                "score_breakdown": score_breakdown,
                "context_warnings": context_warnings,
                "transcript_excerpt": excerpt,
                "aspect_ratio": aspect_ratio,
                "speech_boundary_quality": bound_quality,
                "speech_boundary_warning": bound_warning,
            })

    # Deduplicate candidates per target duration group to avoid duration starvation
    # (e.g. shorter high-density clips must not suppress longer clips)
    deduped_by_duration: Dict[int, List[Dict[str, Any]]] = {}
    limit_per_dur = max_per_duration or settings.MAX_CANDIDATES_PER_DURATION
    if target_clip_count is not None and target_clip_count > 0 and target_durations:
        limit_per_dur = max(limit_per_dur, (target_clip_count + len(target_durations) - 1) // len(target_durations))

    for target_dur in target_durations:
        cands = raw_candidates_by_duration.get(target_dur, [])
        cands.sort(key=lambda c: (-c["score"], c["start_seconds"]))

        group_kept: List[Dict[str, Any]] = []
        for cand in cands:
            is_dup = False
            for k in group_kept:
                iou = calculate_temporal_iou(
                    cand["start_seconds"], cand["end_seconds"],
                    k["start_seconds"], k["end_seconds"]
                )
                sim = calculate_transcript_similarity(
                    cand["transcript_excerpt"], k["transcript_excerpt"]
                )
                # Deduplicate by temporal overlap (IoU) OR transcript similarity (token overlap >= 0.70)
                if iou >= iou_threshold or sim >= 0.70:
                    is_dup = True
                    break

            if not is_dup:
                group_kept.append(cand)
                if len(group_kept) >= limit_per_dur:
                    break

        deduped_by_duration[target_dur] = group_kept

    kept: List[Dict[str, Any]] = []
    if target_clip_count is not None and target_clip_count > 0:
        # Guarantee balanced representation across requested durations
        pool_by_dur = {d: list(cands) for d, cands in deduped_by_duration.items()}
        while len(kept) < total_requested:
            added_any = False
            for d in target_durations:
                if pool_by_dur.get(d) and len(kept) < total_requested:
                    cand_item = pool_by_dur[d].pop(0)
                    # Check near-duplicate overlap across duration groups
                    for existing in kept:
                        x_iou = calculate_temporal_iou(
                            cand_item["start_seconds"], cand_item["end_seconds"],
                            existing["start_seconds"], existing["end_seconds"]
                        )
                        x_sim = calculate_transcript_similarity(
                            cand_item["transcript_excerpt"], existing["transcript_excerpt"]
                        )
                        if x_iou >= 0.75 or x_sim >= 0.80:
                            cand_item["context_warnings"].append(
                                f"Near-duplicate content overlap with earlier candidate ({int(max(x_iou, x_sim)*100)}%)"
                            )
                            break
                    kept.append(cand_item)
                    added_any = True
            if not added_any:
                break
    else:
        for d in target_durations:
            limit = max_per_duration or settings.MAX_CANDIDATES_PER_DURATION
            kept.extend(deduped_by_duration.get(d, [])[:limit])
        if total_requested:
            kept = kept[:total_requested]

    final_candidates: List[CandidateClip] = []
    for idx, k in enumerate(kept, start=1):
        candidate_id = f"cand_{idx}"
        meta_sug = generate_suggested_metadata(
            candidate_id=candidate_id,
            start_t=k["start_seconds"],
            end_t=k["end_seconds"],
            transcript_excerpt=k["transcript_excerpt"],
            aspect_ratio=k["aspect_ratio"],
        )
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
                speech_boundary_quality=k.get("speech_boundary_quality", "safe"),
                speech_boundary_warning=k.get("speech_boundary_warning"),
                score_breakdown=k.get("score_breakdown"),
                context_warnings=k.get("context_warnings", []),
                suggested_title=meta_sug["suggested_title"],
                suggested_description=meta_sug["suggested_description"],
                suggested_hashtags=meta_sug["suggested_hashtags"],
                target_platform=meta_sug["target_platform"],
            )
        )

    # Sort final candidates: primary by target duration, secondary by score descending
    final_candidates.sort(key=lambda c: (c.target_duration, -c.score))
    # Number candidate IDs sequentially after sort
    for idx, c in enumerate(final_candidates, start=1):
        c.candidate_id = f"cand_{idx}"

    return final_candidates


def save_candidates_atomic(candidates_data: Dict[str, Any], output_path: Path):
    """Save candidate list data to JSON file atomically."""
    from app.storage import atomic_write_json
    atomic_write_json(output_path, candidates_data, indent=2, ensure_ascii=False)


def select_and_persist_candidates(
    job_id: str,
    job_dir: Path,
    source_duration: float,
    durations: List[int],
    aspect_ratio: str = "9:16",
    instructions: Optional[str] = None,
    target_clip_count: int = 3,
    audio_profile: Optional[Any] = None,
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

    # Resolve source video identity using established helper (Phase 5D)
    src_id: Optional[str] = None
    try:
        from app.render import find_source_video_path
        from app.media import compute_source_identity

        source_dir = job_dir / "source"
        v_files = [f for f in source_dir.iterdir() if f.is_file() and not f.name.endswith(".wav")] if source_dir.exists() else []
        if v_files:
            src_video = v_files[0]
        else:
            src_video = find_source_video_path(job_id)

        src_id = compute_source_identity(src_video) or None
    except Exception as src_err:
        logger.warning("Could not resolve source video for candidate selection job %s: %s", job_id, src_err)
        src_id = None

    # Load audio profile from cache if not explicitly provided (Phase 4B / Phase 5B / Phase 5D)
    if audio_profile is None and getattr(settings, "ENABLE_AUDIO_ENERGY_SCORING", True):
        audio_feat_path = job_dir / "audio_features.json"
        if audio_feat_path.exists():
            if not src_id:
                logger.warning(
                    "Source identity could not be verified for job %s; rejecting unverified audio_features.json cache",
                    job_id,
                )
                audio_profile = None
            else:
                try:
                    from app.audio_analysis import load_audio_features

                    audio_profile = load_audio_features(
                        audio_feat_path,
                        expected_duration=source_duration,
                        expected_source_identity=src_id,
                    )
                except Exception as exc:
                    logger.warning("Could not load audio_features.json for job %s: %s", job_id, exc)
                    audio_profile = None

    # Load any existing user custom metadata edits from previous candidates.json to preserve them
    existing_custom_edits: Dict[str, Dict[str, Any]] = {}
    candidates_path = job_dir / "candidates.json"
    if candidates_path.exists():
        try:
            with open(candidates_path, "r", encoding="utf-8") as f:
                prev_cdata = json.load(f)
                for prev_cand in prev_cdata.get("candidates", []):
                    cid = prev_cand.get("candidate_id")
                    if cid and any(prev_cand.get(k) for k in ("custom_title", "custom_description", "custom_hashtags", "custom_target_platform")):
                        existing_custom_edits[cid] = {
                            "custom_title": prev_cand.get("custom_title"),
                            "custom_description": prev_cand.get("custom_description"),
                            "custom_hashtags": prev_cand.get("custom_hashtags"),
                            "custom_target_platform": prev_cand.get("custom_target_platform"),
                        }
        except Exception as exc:
            logger.debug("Could not inspect existing custom edits: %s", exc)

    candidates = generate_candidate_clips(
        job_id=job_id,
        segments=segments,
        source_duration=source_duration,
        target_durations=durations,
        instructions=instructions,
        aspect_ratio=aspect_ratio,
        target_clip_count=target_clip_count,
        audio_profile=audio_profile,
    )

    # Re-apply preserved user custom creator edits
    for c in candidates:
        if c.candidate_id in existing_custom_edits:
            edits = existing_custom_edits[c.candidate_id]
            c.custom_title = edits.get("custom_title")
            c.custom_description = edits.get("custom_description")
            c.custom_hashtags = edits.get("custom_hashtags")
            c.custom_target_platform = edits.get("custom_target_platform")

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
        "source_identity": src_id,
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
    from app.storage import get_job_candidates_lock
    with get_job_candidates_lock(job_id):
        if candidates_path.exists():
            try:
                with open(candidates_path, "r", encoding="utf-8") as old_f:
                    old_cdata = json.load(old_f)
                old_list = old_cdata.get("candidates", []) if isinstance(old_cdata, dict) else old_cdata
                old_by_id = {c.get("candidate_id"): c for c in old_list if isinstance(c, dict) and c.get("candidate_id")}
                for new_c in result_payload.get("candidates", []):
                    cid = new_c.get("candidate_id")
                    match = old_by_id.get(cid)
                    if not match:
                        for oc in old_list:
                            if not isinstance(oc, dict):
                                continue
                            if (
                                abs(oc.get("start_seconds", -99.0) - new_c.get("start_seconds", 0.0)) < 0.5
                                and abs(oc.get("end_seconds", -99.0) - new_c.get("end_seconds", 0.0)) < 0.5
                            ):
                                match = oc
                                break
                    if match:
                        for custom_k in (
                            "custom_title",
                            "custom_description",
                            "custom_hashtags",
                            "custom_target_platform",
                        ):
                            if match.get(custom_k) is not None:
                                new_c[custom_k] = match[custom_k]
            except Exception as merge_err:
                logger.debug("Note: could not merge previous candidate customizations: %s", merge_err)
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
