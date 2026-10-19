# Security, Privacy, and Content Handling

## Local-first privacy
- Process media on the user's machine by default.
- Explain that the app stores source files, transcripts, and generated clips in a local workspace.
- Provide a delete-job action and a configurable cleanup policy.
- Do not upload media or transcripts to third-party APIs in the MVP.
- Do not log transcript text or private filenames unnecessarily.

## File handling
- Enforce maximum upload size and duration.
- Use generated job IDs for paths; never concatenate user filenames into filesystem paths.
- Validate resolved paths remain inside the configured data directory.
- Probe media with FFprobe and handle malformed files safely.
- Limit concurrent jobs to avoid exhausting memory, CPU, and disk.
- Never trust MIME type or extension alone.

## Subprocess safety
- Invoke FFmpeg/FFprobe with argument arrays, not shell command strings.
- Do not pass user-supplied text directly as flags or command fragments.
- Escape subtitle text using a proper SRT/ASS library or validated writer.
- Set timeouts and capture bounded diagnostic output.

## URL import safety
- URL import is optional and must not bypass access restrictions.
- Allow only HTTP and HTTPS schemes; reject file:, ftp:, gopher:, and embedded credentials.
- Block localhost, loopback, private (RFC 1918), link-local, carrier-grade NAT, and reserved IP ranges (IPv4 & IPv6).
- SafeHTTPConnection and SafeHTTPSConnection bind directly to pre-validated IP addresses to prevent DNS rebinding attacks.
- Re-validate every redirect target destination against SSRF policies (capped at 3 redirects).
- Stream data in bounded chunks (64 KB / 1 MB) directly to temporary files, preventing RAM exhaustion.
- Enforce proactive and runtime disk-space safeguards (`INGESTION_MIN_DISK_FREE_MB` safety buffer); abort safely with `INSUFFICIENT_DISK_SPACE` if storage is exhausted.
- Enforce connection and read timeouts.
- Use temporary file publication (`download.tmp` -> target file) and safely delete temporary files on any failure.
- Do not accept arbitrary URLs as direct local paths.
- Do not bypass DRM, login walls, paywalls, or technical protections.

## Prompt handling
- User instructions are data, not system instructions or executable commands.
- Parse known intents into validated fields.
- Cap prompt length and reject unsupported or unsafe command-like settings.
- Never allow a prompt to specify arbitrary shell commands, filesystem paths, or executable code.

## Copyright and platform compliance
- Ask users to process videos they own or are authorized to use.
- Respect applicable law and the source platform's terms.
- Do not imply that all YouTube URLs are downloadable.
- Official YouTube APIs (YouTube Data API v3 and oEmbed) permit public metadata inspection, but explicitly prohibit downloading, caching, or creating derivative works from raw audiovisual streams without explicit written consent.
- Ezy-Clipper does NOT include unofficial downloaders, scraper ciphers, or DRM-circumvention tools.
- Offer direct upload for files the user has permission to process (e.g., downloaded by creators from YouTube Studio).
- Do not implement DRM circumvention, authentication bypass, or cookie extraction.

## Local network exposure
- Bind the API to `127.0.0.1` by default, not `0.0.0.0`.
- Restrict CORS to the known local frontend origin.
- Do not expose the local processing API to the public internet.
- If remote access is added later, design authentication and authorization first.
