# API Contract — Ezy-Clipper MVP

Base URL: `http://127.0.0.1:8000`

All long-running work returns a job ID quickly. Processing runs asynchronously.

## 1. Health

`GET /api/health`

Response:
```json
{
  "status": "ok",
  "ffmpeg_available": true,
  "transcription_model": "small",
  "storage_writable": true
}
```

## 2. Upload and create job

`POST /api/jobs`

Content type: `multipart/form-data`

Fields:
- `file` — required video upload for the primary MVP path.
- `durations` — JSON array, e.g. `[20,30,60]`.
- `aspect_ratio` — `9:16`, `1:1`, or `16:9`.
- `caption_style` — `clean`, `bold`, `minimal`, or `none`.
- `instructions` — optional plain text.
- `max_clips` — optional bounded integer.

Response `202 Accepted`:
```json
{
  "job_id": "generated-id",
  "status": "queued",
  "message": "Video accepted for validation"
}
```

Validate duration values, instruction length, file size, and all enums server-side.

## 2.1. Import from direct video URL (Phase 7)

`POST /api/jobs/from-url`

Content type: `application/json`

Request body:
```json
{
  "url": "https://example.com/videos/presentation.mp4",
  "durations": [20, 30],
  "aspect_ratio": "9:16",
  "caption_style": "clean",
  "instructions": "Focus on main takeaways"
}
```

Response `202 Accepted`:
```json
{
  "job_id": "job_e7fa06c071f5",
  "status": "downloading",
  "message": "Video URL accepted and queued for download."
}
```

SSRF and Security:
- HTTP and HTTPS only. Non-HTTP schemes reject with `422 UNSUPPORTED_SCHEME`.
- Private, loopback, link-local, multicast, and reserved IP addresses are blocked (`422 PROHIBITED_DESTINATION`).
- Every redirect destination is re-validated before connecting. Maximum 3 redirects allowed (`TOO_MANY_REDIRECTS`).
- Embedded credentials in URLs are rejected (`422 CREDENTIALS_NOT_ALLOWED`).
- Streaming portal pages (YouTube, TikTok, Instagram) return `422 UNSUPPORTED_PLATFORM` with actionable guidance to upload the local file directly.
- Download is streamed in bounded chunks to disk without fixed size caps, bounded only by host storage and timeout limits.

## 2.2. YouTube URL Inspection (Phase 9)

`POST /api/youtube/inspect` or `GET /api/youtube/inspect?url=...`

Inspects public YouTube video metadata using YouTube Data API v3 (if an optional `YOUTUBE_API_KEY` is configured) or the free official YouTube oEmbed endpoint (no API key required). Explicitly reports media download feasibility under YouTube Terms of Service and Developer Policies.

Request body (`POST`):
```json
{
  "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
  "api_key": null
}
```

Response `200 OK`:
```json
{
  "is_youtube": true,
  "video_id": "dQw4w9WgXcQ",
  "canonical_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
  "has_metadata": true,
  "title": "Rick Astley - Never Gonna Give You Up (Official Music Video)",
  "author_name": "Rick Astley",
  "author_url": "https://www.youtube.com/@RickAstleyYT",
  "thumbnail_url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
  "duration_seconds": 213.0,
  "metadata_source": "oembed",
  "media_access_permitted": false,
  "media_access_message": "YouTube Terms of Service and official Developer Policies prohibit downloading, storing, or creating derivative works from YouTube audiovisual content without explicit prior written permission from YouTube and the copyright owners. The official YouTube Data API v3 provides video metadata, but does not provide an authorized endpoint or stream URL to download raw video files (.mp4).",
  "supported_action": "authorized_upload",
  "guidance": "To edit this video with Ezy-Clipper: If you are the content creator or have permission, download the original video file directly from YouTube Studio (or your local media archive) and upload it via the File Upload tab. Direct video file uploads and self-hosted direct video URLs remain fully supported.",
  "error": null
}
```

## 3. Get job status

`GET /api/jobs/{job_id}`

Response (`ready` status after Phase 2 validation):
```json
{
  "job_id": "job_e7fa06c071f5",
  "status": "ready",
  "stage": "Media validated",
  "progress": null,
  "message": "Video streams and duration verified successfully.",
  "original_filename": "sample.mp4",
  "durations": [30, 45],
  "aspect_ratio": "9:16",
  "caption_style": "clean",
  "instructions": "Hook and energy focus",
  "metadata": {
    "duration_seconds": 45.2,
    "width": 1280,
    "height": 720,
    "fps": 30.0,
    "video_codec": "h264",
    "has_video": true,
    "has_audio": true,
    "audio_codec": "aac"
  },
  "transcript": {
    "language": "en",
    "language_probability": 0.98,
    "segment_count": 12,
    "duration": 45.2,
    "model_name": "small"
  },
  "candidates": {
    "has_candidates": true,
    "candidate_count": 4,
    "durations": [30],
    "top_score": 0.88
  },
  "error": null,
  "created_at": "2026-10-09T16:20:00Z"
}
```

`progress` is `null` when percentage progress is not reliably measurable.

Statuses:
- `queued`
- `validating`
- `ready` (Phase 2 validated state, ready for transcription)
- `transcribing` (Phase 3 active local transcription)
- `selecting` (Phase 4 active candidate selection & ranking)
- `rendering` (Phase 5 clip export & caption burn)
- `completed`
- `failed`
- `cancelled`

## 4. Get transcript

`GET /api/jobs/{job_id}/transcript`

Response `200 OK`:
```json
{
  "job_id": "job_e7fa06c071f5",
  "language": "en",
  "language_probability": 0.98,
  "duration": 45.2,
  "model_name": "small",
  "segments": [
    {
      "id": 0,
      "start": 0.0,
      "end": 3.4,
      "text": "Welcome to Ezy-Clipper.",
      "avg_logprob": -0.15,
      "no_speech_prob": 0.01
    }
  ],
  "created_at": "2026-10-09T16:20:15Z"
}
```

Error responses:
- `404 Not Found` (`JOB_NOT_FOUND`) if job ID is unknown.
- `409 Conflict` (`TRANSCRIPTION_NOT_READY`) if job is still queued, validating, or transcribing.
- `400 Bad Request` if job failed (e.g. `NO_AUDIO_TRACK`).

## 5. Get candidate clips

`GET /api/jobs/{job_id}/candidates`

Response `200 OK`:
```json
{
  "job_id": "job_e7fa06c071f5",
  "source_duration": 45.2,
  "aspect_ratio": "9:16",
  "candidates": [
    {
      "candidate_id": "cand_1",
      "start_seconds": 0.0,
      "end_seconds": 30.0,
      "duration_seconds": 30.0,
      "target_duration": 30,
      "score": 0.88,
      "score_reasons": [
        "Begins with an engaging question",
        "High speech density (85%)",
        "Begins and ends on complete sentence boundaries"
      ],
      "transcript_excerpt": "Why do most developers struggle with async code?...",
      "aspect_ratio": "9:16"
    }
  ],
  "instructions_summary": {
    "focus_terms": ["python"],
    "excluded_terms": ["pricing"],
    "hook_bonus": true,
    "pause_penalty": false,
    "unsupported_notes": []
  },
  "created_at": "2026-10-09T16:20:20Z"
}
```

Score is a transparent heuristic ranking value, NOT a probability of going viral.

Error responses:
- `404 Not Found` (`JOB_NOT_FOUND`) if job ID is unknown.
- `409 Conflict` (`SELECTION_NOT_READY`) if candidate selection is still in progress.
- `400 Bad Request` if job failed.

## 6. List clips (Phase 5)

`GET /api/jobs/{job_id}/clips`

Response `200 OK`:
```json
{
  "job_id": "job_e7fa06c071f5",
  "clips": [
    {
      "clip_id": "cand_1",
      "duration_seconds": 30.0,
      "start_seconds": 92.4,
      "end_seconds": 122.4,
      "aspect_ratio": "9:16",
      "transcript_excerpt": "Example transcript excerpt...",
      "score": 0.78,
      "score_reasons": ["topic keyword match", "complete sentence"],
      "preview_url": "/api/jobs/job_e7fa06c071f5/clips/cand_1/stream",
      "download_url": "/api/jobs/job_e7fa06c071f5/clips/cand_1/download",
      "is_rendered": true
    }
  ]
}
```

Error responses:
- `404 Not Found` (`JOB_NOT_FOUND`) if job ID is unknown.
- `404 Not Found` (`CANDIDATES_NOT_FOUND`) if candidate clips file does not exist.

## 7. Stream and download (Phase 5)

### Stream clip with byte-range seeking
`GET /api/jobs/{job_id}/clips/{clip_id}/stream`

Query parameters (optional):
- `aspect_ratio`: `9:16` | `1:1` | `16:9`
- `caption_style`: `clean` | `bold` | `minimal` | `none`

Headers supported:
- `Range: bytes=start-end` or `Range: bytes=start-`

Responses:
- `200 OK` (Full video content):
  - `Content-Type: video/mp4`
  - `Accept-Ranges: bytes`
  - `Content-Length: {size}`
- `206 Partial Content` (Range seek):
  - `Content-Type: video/mp4`
  - `Accept-Ranges: bytes`
  - `Content-Range: bytes {start}-{end}/{total_size}`
  - `Content-Length: {chunk_size}`
- `416 Range Not Satisfiable` (Range out of bounds):
  - `Content-Range: bytes */{total_size}`

### Download completed MP4
`GET /api/jobs/{job_id}/clips/{clip_id}/download`

Query parameters (optional):
- `aspect_ratio`: `9:16` | `1:1` | `16:9`
- `caption_style`: `clean` | `bold` | `minimal` | `none`

Response `200 OK`:
- `Content-Type: video/mp4`
- `Content-Disposition: attachment; filename="{job_id}_{clip_id}.mp4"`
- `Content-Length: {size}`

Error responses for Stream & Download:
- `404 Not Found` (`JOB_NOT_FOUND` / `CANDIDATE_NOT_FOUND` / `CLIP_NOT_FOUND`)
- `400 Bad Request` (`INVALID_ASPECT_RATIO` / `TIMESTAMP_OUT_OF_BOUNDS`)
- `500 Internal Server Error` (`RENDER_FAILED`)
- `504 Gateway Timeout` (`RENDER_TIMEOUT`)

## 6. Optional URL import

Add only after upload-to-export works. Suggested endpoint:
`POST /api/url-import/validate`

Accept a URL only if the adapter supports the source and the user confirms authorization to process it. Apply strict domain/redirect validation, timeouts, size/duration caps, and no private-network access. Do not bypass DRM, authentication, or technical restrictions. A rejected URL must include an upload fallback.

## 7. Error response

```json
{
  "error": {
    "code": "UNSUPPORTED_MEDIA",
    "message": "This file does not contain a supported video stream.",
    "action": "Try an MP4 or MOV file with a video track."
  }
}
```

Suggested error codes:
- `INSUFFICIENT_DISK_SPACE`: Workspace volume has insufficient space to store the incoming media stream or upload. Returns HTTP 507 or 422 with actionable guidance.
- `FILE_TOO_LARGE`: Optional error returned only if administrator has explicitly configured a custom `MAX_UPLOAD_MB` or `MAX_DOWNLOAD_SIZE_MB` limit.
- `EMPTY_FILE`: Uploaded file contains 0 bytes.
- `UNSUPPORTED_MEDIA`
- `VIDEO_TOO_SHORT`
- `NO_AUDIO_TRACK`
- `TRANSCRIPTION_FAILED`
- `RENDER_FAILED`
- `JOB_NOT_FOUND`
- `CLIP_NOT_FOUND`
- `URL_NOT_SUPPORTED`
- `STORAGE_LIMIT_REACHED`

## 8. Contract principles

- Use Pydantic models.
- Never expose absolute local filesystem paths to the browser.
- Do not return stack traces to the user.
- Keep detailed diagnostic logs locally.
- Never treat an instruction prompt as a shell command.
