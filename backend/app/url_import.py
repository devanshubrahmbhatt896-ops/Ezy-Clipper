import http.client
import ipaddress
import logging
import re
import socket
import ssl
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Callable, Optional, Tuple

from app.config import get_max_download_bytes, get_max_download_mb, settings
from app.ingestion.base import IngestionError, check_cancellation, check_disk_space, check_runtime_free_space
from app.media import sanitize_filename

logger = logging.getLogger("ezy_clipper.url_import")


class UrlImportError(IngestionError):
    def __init__(self, code: str, message: str, action: Optional[str] = None):
        super().__init__(code=code, message=message, action=action)


def is_ip_allowed(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address, allow_local: bool = False) -> bool:
    """
    Check if an IP destination is safe from SSRF.
    Rejects loopback, private, link-local, multicast, reserved, and CGNAT IP ranges.
    """
    if allow_local:
        return True

    # 1. Loopback addresses (127.0.0.0/8, ::1)
    if ip_obj.is_loopback:
        return False

    # 2. Private addresses (10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, fc00::/7)
    if ip_obj.is_private:
        return False

    # 3. Link-local (169.254.0.0/16, fe80::/10)
    if ip_obj.is_link_local:
        return False

    # 4. Multicast (224.0.0.0/4, ff00::/8)
    if ip_obj.is_multicast:
        return False

    # 5. Reserved / Unspecified (240.0.0.0/4, 0.0.0.0, ::)
    if ip_obj.is_reserved or ip_obj.is_unspecified:
        return False

    # 6. IPv4-mapped IPv6 (e.g. ::ffff:127.0.0.1)
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped:
        if not is_ip_allowed(ip_obj.ipv4_mapped, allow_local=False):
            return False

    # 7. Carrier-grade NAT (100.64.0.0/10 - RFC 6598)
    cgnat_network = ipaddress.ip_network("100.64.0.0/10")
    if ip_obj in cgnat_network:
        return False

    return True


def validate_url(url: str, allow_local: Optional[bool] = None) -> Tuple[str, str, int, str]:
    """
    Validate URL scheme, credentials, length, and destination IP address.
    Returns (scheme, hostname, port, resolved_ip_str).
    """
    if allow_local is None:
        allow_local = settings.ALLOW_LOCAL_URL_IMPORT

    if not url or not isinstance(url, str) or not url.strip():
        raise UrlImportError(
            "INVALID_URL",
            "URL must be a non-empty string.",
            "Provide a valid web URL starting with http:// or https://.",
        )

    url_clean = url.strip()
    if len(url_clean) > settings.MAX_URL_LENGTH:
        raise UrlImportError(
            "URL_TOO_LONG",
            f"URL exceeds maximum allowed length of {settings.MAX_URL_LENGTH} characters.",
            "Shorten the URL or upload the file directly.",
        )

    try:
        parsed = urllib.parse.urlsplit(url_clean)
    except Exception as exc:
        raise UrlImportError(
            "INVALID_URL",
            f"Unable to parse URL: {exc}",
            "Verify the URL syntax.",
        )

    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise UrlImportError(
            "UNSUPPORTED_SCHEME",
            f"Scheme '{scheme}' is not supported. Only HTTP and HTTPS are permitted.",
            "Provide a URL starting with http:// or https://.",
        )

    if parsed.username or parsed.password:
        raise UrlImportError(
            "CREDENTIALS_NOT_ALLOWED",
            "URLs containing embedded credentials (user:password) are not permitted.",
            "Remove credentials from the URL.",
        )

    hostname = parsed.hostname
    if not hostname:
        raise UrlImportError(
            "INVALID_URL",
            "URL is missing a valid hostname.",
            "Provide a complete URL including domain name.",
        )

    # Check for known proprietary video streaming platforms
    lower_host = hostname.lower()
    is_yt = lower_host in ("youtube.com", "youtu.be", "youtube-nocookie.com") or any(
        lower_host.endswith("." + d) for d in ("youtube.com", "youtu.be")
    )
    if is_yt:
        raise UrlImportError(
            "UNSUPPORTED_PLATFORM",
            f"Direct web pages from '{hostname}' cannot be downloaded directly because streaming portal pages are not direct media streams, and official YouTube APIs and Terms of Service do not provide raw video files (.mp4) for local rendering.",
            "If you own or have permission to edit this video, download the source file from YouTube Studio and upload it using the File Upload tab. Public metadata can be inspected via the YouTube inspector.",
        )

    unsupported_domains = (
        "tiktok.com",
        "instagram.com",
        "vimeo.com",
        "twitch.tv",
    )
    if any(lower_host == d or lower_host.endswith("." + d) for d in unsupported_domains):
        raise UrlImportError(
            "UNSUPPORTED_PLATFORM",
            f"Direct web pages from '{hostname}' cannot be downloaded directly because streaming portal pages are not direct media streams.",
            "Please upload the authorized video file (.mp4, .mov, or .webm) directly using the upload tab.",
        )

    port = parsed.port
    if not port:
        port = 443 if scheme == "https" else 80

    # Resolve hostname to IP addresses
    try:
        addrinfo = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise UrlImportError(
            "DNS_RESOLUTION_FAILED",
            f"Unable to resolve hostname '{hostname}'.",
            "Check that the domain name is valid and online.",
        )
    except Exception as exc:
        raise UrlImportError(
            "INVALID_URL",
            f"Failed to resolve destination: {exc}",
            "Verify the URL hostname.",
        )

    if not addrinfo:
        raise UrlImportError(
            "DNS_RESOLUTION_FAILED",
            f"No address records found for hostname '{hostname}'.",
            "Verify the domain name is active.",
        )

    # Validate all resolved IPs to prevent DNS rebinding to prohibited destinations
    resolved_ips = []
    for entry in addrinfo:
        sockaddr = entry[4]
        ip_str = sockaddr[0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            raise UrlImportError(
                "INVALID_DESTINATION_IP",
                f"Resolved destination '{ip_str}' is not a valid IP address.",
                "Verify the domain name.",
            )

        if not is_ip_allowed(ip_obj, allow_local=allow_local):
            raise UrlImportError(
                "PROHIBITED_DESTINATION",
                "Target destination points to a private, loopback, or reserved network address.",
                "Provide a publicly accessible video URL.",
            )
        resolved_ips.append(ip_str)

    return scheme, hostname, port, resolved_ips[0]


class SafeHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection that connects directly to pre-validated IP to avoid DNS rebinding."""

    def __init__(self, host: str, port: int, resolved_ip: str, timeout: int = 10):
        super().__init__(host, port, timeout=timeout)
        self.resolved_ip = resolved_ip

    def connect(self):
        self.sock = socket.create_connection((self.resolved_ip, self.port), self.timeout)


class SafeHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection that connects directly to pre-validated IP and passes SNI hostname with strict TLS verification."""

    def __init__(
        self,
        host: str,
        port: int,
        resolved_ip: str,
        timeout: int = 10,
        context: Optional[ssl.SSLContext] = None,
    ):
        super().__init__(host, port, timeout=timeout, context=context)
        self.resolved_ip = resolved_ip

    def connect(self):
        raw_sock = socket.create_connection((self.resolved_ip, self.port), self.timeout)
        ctx = self._context or ssl.create_default_context()
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
        self.sock = ctx.wrap_socket(raw_sock, server_hostname=self.host)


def extract_filename_from_cd(cd_header: str) -> Optional[str]:
    """Safely extract filename from Content-Disposition header."""
    if not cd_header:
        return None

    # Matches filename*=UTF-8''name or filename="name" or filename=name
    star_match = re.search(r"filename\*\s*=\s*(?:[A-Za-z0-9_-]+''|['\"]?)([^;\r\n\"']+)", cd_header, re.IGNORECASE)
    if star_match:
        return urllib.parse.unquote(star_match.group(1).strip())

    match = re.search(r'filename\s*=\s*["\']?([^;\r\n"\']+)["\']?', cd_header, re.IGNORECASE)
    if match:
        return match.group(1).strip()

    return None


def download_video_from_url(
    job_id: str,
    url: str,
    job_source_dir: Path,
    allow_local: Optional[bool] = None,
    max_redirects: Optional[int] = None,
    timeout_seconds: Optional[int] = None,
    progress_cb: Optional[Callable[[float, int, int], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    overall_timeout_seconds: Optional[int] = None,
) -> Tuple[Path, str, int]:
    """
    Safely download video from URL to job_source_dir with SSRF protection,
    redirect re-validation, bounded streaming, atomic file publication,
    disk space verification, cancellation support, and progress reporting.

    Returns: (final_path, safe_filename, bytes_written)
    """
    if allow_local is None:
        allow_local = settings.ALLOW_LOCAL_URL_IMPORT
    if max_redirects is None:
        max_redirects = settings.URL_IMPORT_MAX_REDIRECTS
    if timeout_seconds is None:
        timeout_seconds = settings.URL_IMPORT_TIMEOUT_SECONDS
    if overall_timeout_seconds is None:
        overall_timeout_seconds = getattr(settings, "INGESTION_OVERALL_TIMEOUT_SECONDS", 300)

    # Pre-flight resource and cancellation checks
    check_cancellation(cancel_event)
    try:
        check_disk_space(job_source_dir)
    except IngestionError as err:
        raise UrlImportError(err.code, err.message, err.action)

    job_source_dir.mkdir(parents=True, exist_ok=True)
    temp_download_path = job_source_dir / "download.tmp"

    current_url = url
    bytes_written = 0
    final_content_disposition: Optional[str] = None
    final_url = url
    start_time = time.monotonic()

    try:
        for redirect_step in range(max_redirects + 1):
            check_cancellation(cancel_event)
            scheme, hostname, port, resolved_ip = validate_url(current_url, allow_local=allow_local)

            parsed = urllib.parse.urlsplit(current_url)
            req_path = parsed.path or "/"
            if parsed.query:
                req_path += f"?{parsed.query}"

            connect_timeout = timeout_seconds

            conn: http.client.HTTPConnection
            if scheme == "https":
                conn = SafeHTTPSConnection(
                    hostname, port, resolved_ip, timeout=connect_timeout
                )
            else:
                conn = SafeHTTPConnection(
                    hostname, port, resolved_ip, timeout=connect_timeout
                )

            try:
                conn.request(
                    "GET",
                    req_path,
                    headers={
                        "User-Agent": "Ezy-Clipper-VideoImporter/1.0",
                        "Accept": "video/*,*/*;q=0.8",
                    },
                )
                response = conn.getresponse()
            except (socket.timeout, TimeoutError):
                conn.close()
                raise UrlImportError(
                    "DOWNLOAD_TIMEOUT",
                    f"Connection or download timed out after {timeout_seconds} seconds.",
                    "Verify the URL is responsive or try again.",
                )
            except Exception as exc:
                conn.close()
                raise UrlImportError(
                    "DOWNLOAD_FAILED",
                    f"Network error while connecting to source: {exc}",
                    "Verify the video URL is reachable.",
                )

            # Handle redirects
            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader("Location")
                conn.close()
                if not location:
                    raise UrlImportError(
                        "INVALID_REDIRECT",
                        "Redirect response missing Location header.",
                        "Check the source URL.",
                    )
                if redirect_step >= max_redirects:
                    raise UrlImportError(
                        "TOO_MANY_REDIRECTS",
                        f"Exceeded maximum redirect limit of {max_redirects}.",
                        "Ensure the URL points directly to the video.",
                    )

                new_url = urllib.parse.urljoin(current_url, location)
                # Re-validate destination of redirect
                validate_url(new_url, allow_local=allow_local)
                current_url = new_url
                continue

            # Handle HTTP errors
            if response.status in (401, 403):
                conn.close()
                raise UrlImportError(
                    "HTTP_FORBIDDEN",
                    f"Remote server returned HTTP {response.status} (Access Denied / Forbidden).",
                    "The video requires authorization or access controls that Ezy-Clipper cannot bypass. Upload the video directly.",
                )
            if response.status == 404:
                conn.close()
                raise UrlImportError(
                    "HTTP_NOT_FOUND",
                    "Remote server returned HTTP 404 Not Found.",
                    "Verify the video URL is correct and still accessible.",
                )
            if response.status < 200 or response.status >= 300:
                conn.close()
                raise UrlImportError(
                    "HTTP_ERROR",
                    f"Remote server returned HTTP status {response.status}.",
                    "Check that the remote server is operating correctly.",
                )

            # Valid 2xx response
            final_url = current_url
            final_content_disposition = response.getheader("Content-Disposition")

            # Check Content-Type header
            content_type = (response.getheader("Content-Type") or "").lower()
            if any(bad_type in content_type for bad_type in ("text/html", "application/json", "text/plain", "text/xml")):
                conn.close()
                raise UrlImportError(
                    "NOT_A_VIDEO",
                    f"URL returned non-video content type '{content_type}' instead of a video.",
                    "Ensure the URL points directly to a video file (.mp4, .mov, or .webm).",
                )

            # Check Content-Length header if present
            max_bytes = get_max_download_bytes()
            max_mb = get_max_download_mb()
            cl_header = response.getheader("Content-Length")
            expected_total: Optional[int] = None
            if cl_header:
                try:
                    cl_val = int(cl_header.strip())
                    expected_total = cl_val
                    # Only enforce if an explicit admin limit was configured
                    if max_bytes is not None and cl_val > max_bytes:
                        conn.close()
                        cl_str = f"{cl_val / (1024 * 1024):.1f} MB" if cl_val >= 1024 * 1024 else f"{cl_val / (1024 * 1024):.2f} MB"
                        raise UrlImportError(
                            "FILE_TOO_LARGE",
                            f"Remote video size ({cl_str}) exceeds maximum limit of {max_mb} MB.",
                            f"Choose a video smaller than {max_mb} MB.",
                        )
                    check_disk_space(job_source_dir, required_bytes=cl_val)
                except IngestionError as err:
                    conn.close()
                    raise UrlImportError(err.code, err.message, err.action)
                except ValueError:
                    try:
                        check_disk_space(job_source_dir, required_bytes=0)
                    except IngestionError as err:
                        conn.close()
                        raise UrlImportError(err.code, err.message, err.action)
            else:
                try:
                    check_disk_space(job_source_dir, required_bytes=0)
                except IngestionError as err:
                    conn.close()
                    raise UrlImportError(err.code, err.message, err.action)

            # Stream response body to disk
            chunk_size = 64 * 1024  # 64 KB
            chunks_since_disk_check = 0
            try:
                with open(temp_download_path, "wb") as f_out:
                    while True:
                        check_cancellation(cancel_event)
                        if (time.monotonic() - start_time) > overall_timeout_seconds:
                            conn.close()
                            raise UrlImportError(
                                "DOWNLOAD_TIMEOUT",
                                f"Download exceeded overall timeout of {overall_timeout_seconds} seconds.",
                                "The remote host was too slow to transfer the video stream.",
                            )
                        chunk = response.read(chunk_size)
                        if not chunk:
                            break
                        bytes_written += len(chunk)
                        chunks_since_disk_check += 1

                        if max_bytes is not None and bytes_written > max_bytes:
                            conn.close()
                            bw_str = f"{bytes_written / (1024 * 1024):.1f} MB" if bytes_written >= 1024 * 1024 else f"{bytes_written / (1024 * 1024):.2f} MB"
                            raise UrlImportError(
                                "FILE_TOO_LARGE",
                                f"Downloaded stream ({bw_str}) exceeded maximum limit of {max_mb} MB.",
                                f"Choose a video smaller than {max_mb} MB.",
                            )

                        f_out.write(chunk)

                        # Runtime disk safety check every ~32 MB (500 chunks)
                        if chunks_since_disk_check >= 500:
                            chunks_since_disk_check = 0
                            try:
                                check_runtime_free_space(job_source_dir)
                            except IngestionError as err:
                                conn.close()
                                raise UrlImportError(err.code, err.message, err.action)

                        if progress_cb:
                            if expected_total and expected_total > 0:
                                pct = min(99.0, (bytes_written / expected_total) * 100.0) if bytes_written < expected_total else 99.0
                            else:
                                pct = 0.0
                            progress_cb(pct, bytes_written, expected_total or 0)
            except (socket.timeout, TimeoutError):
                conn.close()
                raise UrlImportError(
                    "DOWNLOAD_TIMEOUT",
                    f"Download timed out after {timeout_seconds} seconds.",
                    "The remote host was too slow to transfer the video stream.",
                )
            except (ConnectionError, http.client.IncompleteRead, http.client.RemoteDisconnected, OSError) as exc:
                conn.close()
                raise UrlImportError(
                    "DOWNLOAD_FAILED",
                    f"Network connection interrupted during media download: {exc}",
                    "Check network connectivity or retry with an alternative URL.",
                )
            finally:
                conn.close()

            break

        if bytes_written == 0:
            if temp_download_path.exists():
                temp_download_path.unlink(missing_ok=True)
            raise UrlImportError(
                "EMPTY_FILE",
                "Remote URL returned an empty file (0 bytes).",
                "Ensure the video URL contains media content.",
            )

        # Derive safe filename
        inferred_name = extract_filename_from_cd(final_content_disposition or "")
        if not inferred_name:
            url_path_name = Path(urllib.parse.urlsplit(final_url).path).name
            if url_path_name:
                inferred_name = urllib.parse.unquote(url_path_name)

        if not inferred_name:
            inferred_name = "imported_video.mp4"

        safe_filename = sanitize_filename(inferred_name)
        ext = Path(safe_filename).suffix.lower()
        if ext not in settings.ALLOWED_EXTENSIONS:
            safe_filename = f"{Path(safe_filename).stem}.mp4"

        final_path = job_source_dir / safe_filename
        # Atomically publish file
        temp_download_path.replace(final_path)

        logger.info(
            f"Successfully imported video from URL for job {job_id}: {safe_filename} ({bytes_written} bytes)"
        )
        return final_path, safe_filename, bytes_written

    except Exception:
        # Clean up temporary download on any failure
        if temp_download_path.exists():
            try:
                temp_download_path.unlink(missing_ok=True)
            except Exception:
                pass
        raise
