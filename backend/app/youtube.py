"""
YouTube integration feasibility and metadata inspection module.

Handles:
1. YouTube URL recognition across standard, shortened, shorts, and embed formats.
2. Safe extraction and syntax validation of 11-character YouTube video IDs.
3. Official metadata retrieval via YouTube oEmbed (zero API key required)
   or YouTube Data API v3 (when an optional API key is provided).
4. Explicit, honest status reporting explaining that official YouTube APIs
   provide public metadata but prohibit and do not provide raw video stream downloading.
"""

import json
import logging
import re
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional, Tuple

from app.config import settings

logger = logging.getLogger("ezy_clipper.youtube")

# Standard 11-character YouTube video identifier pattern
YOUTUBE_ID_REGEX = re.compile(r"^[a-zA-Z0-9_-]{11}$")

# Hostnames associated with YouTube
YOUTUBE_DOMAINS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "gaming.youtube.com",
    "youtu.be",
    "www.youtu.be",
    "youtube-nocookie.com",
    "www.youtube-nocookie.com",
}

# Regex to parse ISO 8601 duration format from YouTube Data API (e.g. PT1H2M30S)
ISO_8601_DURATION_REGEX = re.compile(
    r"^PT(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?$"
)

MEDIA_ACCESS_EXPLANATION = (
    "YouTube Terms of Service and official Developer Policies prohibit downloading, "
    "storing, or creating derivative works from YouTube audiovisual content without explicit "
    "prior written permission from YouTube and the copyright owners. "
    "The official YouTube Data API v3 provides video metadata, but does not provide "
    "an authorized endpoint or stream URL to download raw video files (.mp4)."
)

SUPPORTED_ACTION_GUIDANCE = (
    "To edit this video with Ezy-Clipper: If you are the content creator or have permission, "
    "download the original video file directly from YouTube Studio (or your local media archive) "
    "and upload it via the File Upload tab. Direct video file uploads and self-hosted direct video "
    "URLs remain fully supported."
)


def is_youtube_url(url: str) -> bool:
    """Check if a URL hostname matches known YouTube domains."""
    if not url or not isinstance(url, str):
        return False
    try:
        parsed = urllib.parse.urlsplit(url.strip())
        host = (parsed.hostname or "").lower()
        if not host:
            return False
        return host in YOUTUBE_DOMAINS or any(
            host.endswith("." + d) for d in ("youtube.com", "youtu.be")
        )
    except Exception:
        return False


def extract_youtube_video_id(url: str) -> Optional[str]:
    """
    Extract and validate the 11-character video ID from various YouTube URL formats:
    - https://www.youtube.com/watch?v=dQw4w9WgXcQ
    - https://youtu.be/dQw4w9WgXcQ
    - https://www.youtube.com/shorts/dQw4w9WgXcQ
    - https://www.youtube.com/embed/dQw4w9WgXcQ
    - https://www.youtube.com/live/dQw4w9WgXcQ
    - https://m.youtube.com/watch?v=dQw4w9WgXcQ
    - Query strings with extra params (e.g., &t=30s, &feature=share)
    """
    if not url or not isinstance(url, str):
        return None

    url_clean = url.strip()

    # Direct 11-char ID passed
    if YOUTUBE_ID_REGEX.match(url_clean):
        return url_clean

    try:
        parsed = urllib.parse.urlsplit(url_clean)
        host = (parsed.hostname or "").lower()
        path = parsed.path or ""

        # Format 1: youtu.be/<id>
        if "youtu.be" in host:
            parts = [p for p in path.split("/") if p]
            if parts and YOUTUBE_ID_REGEX.match(parts[0]):
                return parts[0]

        # Format 2: youtube.com/watch?v=<id>
        if "watch" in path:
            query = urllib.parse.parse_qs(parsed.query)
            v_list = query.get("v")
            if v_list and YOUTUBE_ID_REGEX.match(v_list[0]):
                return v_list[0]

        # Format 3: youtube.com/shorts/<id>, /embed/<id>, /v/<id>, /live/<id>
        for prefix in ("/shorts/", "/embed/", "/v/", "/live/"):
            if prefix in path:
                sub = path.split(prefix, 1)[1]
                cand_id = sub.split("/")[0].split("?")[0]
                if YOUTUBE_ID_REGEX.match(cand_id):
                    return cand_id

    except Exception as exc:
        logger.debug("Failed parsing YouTube URL '%s': %s", url, exc)
        return None

    return None


def parse_iso8601_duration(duration_str: str) -> Optional[float]:
    """Parse an ISO 8601 duration string into total seconds."""
    if not duration_str or not isinstance(duration_str, str):
        return None
    match = ISO_8601_DURATION_REGEX.match(duration_str)
    if not match:
        return None
    groups = match.groupdict()
    hours = int(groups.get("hours") or 0)
    minutes = int(groups.get("minutes") or 0)
    seconds = int(groups.get("seconds") or 0)
    return float(hours * 3600 + minutes * 60 + seconds)


def fetch_youtube_oembed_metadata(
    video_id: str,
    timeout: float = 10.0,
) -> Tuple[bool, Dict[str, Any]]:
    """
    Fetch public metadata using YouTube's official, free oEmbed endpoint.
    Requires no API keys or developer registration.
    """
    canonical_url = f"https://www.youtube.com/watch?v={video_id}"
    oembed_url = f"https://www.youtube.com/oembed?url={urllib.parse.quote(canonical_url)}&format=json"

    req = urllib.request.Request(
        oembed_url,
        headers={"User-Agent": "Ezy-Clipper/1.0 (local media inspection)"},
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                return True, {
                    "title": data.get("title"),
                    "author_name": data.get("author_name"),
                    "author_url": data.get("author_url"),
                    "thumbnail_url": data.get("thumbnail_url"),
                    "metadata_source": "oembed",
                }
    except urllib.error.HTTPError as err:
        logger.info("YouTube oEmbed returned HTTP %d for video %s", err.code, video_id)
        if err.code == 404:
            return False, {"error": "Video not found or is set to private."}
        elif err.code == 401 or err.code == 403:
            return False, {"error": "Video is restricted or requires authentication."}
    except Exception as exc:
        logger.warning("Failed to reach YouTube oEmbed endpoint for video %s: %s", video_id, exc)

    return False, {"error": "Unable to reach YouTube oEmbed endpoint."}


def fetch_youtube_data_api_metadata(
    video_id: str,
    api_key: str,
    timeout: float = 10.0,
) -> Tuple[bool, Dict[str, Any]]:
    """
    Fetch comprehensive metadata using YouTube Data API v3 when an optional API key is configured.
    """
    api_url = (
        f"https://www.googleapis.com/youtube/v3/videos"
        f"?id={video_id}"
        f"&part=snippet,contentDetails,status"
        f"&key={api_key}"
    )

    req = urllib.request.Request(
        api_url,
        headers={"User-Agent": "Ezy-Clipper/1.0 (local media inspection)"},
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                items = data.get("items", [])
                if not items:
                    return False, {"error": "Video not found or is private."}

                item = items[0]
                snippet = item.get("snippet", {})
                content_details = item.get("contentDetails", {})
                status = item.get("status", {})

                duration_raw = content_details.get("duration", "")
                duration_seconds = parse_iso8601_duration(duration_raw)

                thumbnails = snippet.get("thumbnails", {})
                best_thumb = (
                    thumbnails.get("maxres")
                    or thumbnails.get("standard")
                    or thumbnails.get("high")
                    or thumbnails.get("medium")
                    or thumbnails.get("default")
                    or {}
                ).get("url")

                return True, {
                    "title": snippet.get("title"),
                    "author_name": snippet.get("channelTitle"),
                    "author_url": f"https://www.youtube.com/channel/{snippet.get('channelId')}"
                    if snippet.get("channelId")
                    else None,
                    "thumbnail_url": best_thumb,
                    "duration_seconds": duration_seconds,
                    "privacy_status": status.get("privacyStatus"),
                    "embeddable": status.get("embeddable"),
                    "metadata_source": "data_api_v3",
                }
    except urllib.error.HTTPError as err:
        logger.info("YouTube Data API returned HTTP %d for video %s", err.code, video_id)
        if err.code == 400:
            return False, {"error": "Invalid API key or request parameters."}
        elif err.code == 403:
            return False, {"error": "API quota exceeded or key does not have access."}
        elif err.code == 404:
            return False, {"error": "Video not found."}
    except Exception as exc:
        logger.warning("Failed to reach YouTube Data API for video %s: %s", video_id, exc)

    return False, {"error": "Unable to reach YouTube Data API."}


def inspect_youtube_source(
    url_or_id: str,
    api_key: Optional[str] = None,
    timeout: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Public entry point to inspect a YouTube URL.
    Extracts the video ID, retrieves public metadata via Data API or oEmbed,
    and returns a structured response clearly delineating metadata availability
    from audiovisual file download capability.
    """
    if timeout is None:
        timeout = float(settings.YOUTUBE_METADATA_TIMEOUT_SECONDS)

    video_id = extract_youtube_video_id(url_or_id)
    if not video_id:
        is_yt = is_youtube_url(url_or_id)
        return {
            "is_youtube": is_yt,
            "video_id": None,
            "canonical_url": None,
            "has_metadata": False,
            "title": None,
            "author_name": None,
            "thumbnail_url": None,
            "duration_seconds": None,
            "metadata_source": "none",
            "media_access_permitted": False,
            "media_access_message": MEDIA_ACCESS_EXPLANATION if is_yt else "Not a supported YouTube URL.",
            "supported_action": "authorized_upload" if is_yt else "direct_url_or_upload",
            "guidance": SUPPORTED_ACTION_GUIDANCE if is_yt else "Provide a direct video URL (.mp4, .mov, .webm) or upload a local video file.",
            "error": "Could not identify a valid 11-character YouTube video ID." if is_yt else "Not a recognized YouTube video URL.",
        }

    canonical_url = f"https://www.youtube.com/watch?v={video_id}"
    resolved_api_key = api_key or settings.YOUTUBE_API_KEY

    metadata: Dict[str, Any] = {}
    has_meta = False

    # 1. Try YouTube Data API v3 if API key is provided
    if resolved_api_key:
        ok, res = fetch_youtube_data_api_metadata(video_id, resolved_api_key, timeout=timeout)
        if ok:
            has_meta = True
            metadata = res

    # 2. Fall back to free official oEmbed endpoint (zero API key required)
    if not has_meta:
        ok, res = fetch_youtube_oembed_metadata(video_id, timeout=timeout)
        if ok:
            has_meta = True
            metadata = res
        elif "error" in res:
            metadata = res

    return {
        "is_youtube": True,
        "video_id": video_id,
        "canonical_url": canonical_url,
        "has_metadata": has_meta,
        "title": metadata.get("title"),
        "author_name": metadata.get("author_name"),
        "author_url": metadata.get("author_url"),
        "thumbnail_url": metadata.get("thumbnail_url"),
        "duration_seconds": metadata.get("duration_seconds"),
        "metadata_source": metadata.get("metadata_source", "none"),
        "media_access_permitted": False,
        "media_access_message": MEDIA_ACCESS_EXPLANATION,
        "supported_action": "authorized_upload",
        "guidance": SUPPORTED_ACTION_GUIDANCE,
        "error": metadata.get("error") if not has_meta else None,
    }
