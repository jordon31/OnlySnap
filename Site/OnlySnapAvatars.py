"""Small, credential-free local cache for known creators' profile pictures."""
from __future__ import annotations

from collections import OrderedDict
import hashlib
import http.client
import ipaddress
import os
from pathlib import Path
import socket
import ssl
import tempfile
import threading
import time
from urllib.parse import urljoin, urlsplit

MAX_IMAGE_BYTES = 2 * 1024 * 1024
MAX_CACHE_ITEMS = 96
CACHE_SECONDS = 6 * 60 * 60
REQUEST_SECONDS = 8
ALLOWED_HOSTS = {
    "onlyfans": ("onlyfans.com",),
    "patreon": ("patreonusercontent.com", "patreon.com"),
}


class AvatarError(ValueError):
    """A profile image could not be safely loaded (never includes its URL)."""


def avatar_version(creator):
    value = creator.get("avatar", "")
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:16] if value else ""


def validate_url(platform, url):
    if platform not in ALLOWED_HOSTS or not isinstance(url, str) or len(url) > 16384:
        raise AvatarError("Profile picture is unavailable.")
    try:
        parsed = urlsplit(url)
        hostname = (parsed.hostname or "").lower()
        if (parsed.scheme != "https" or parsed.port not in (None, 443)
                or parsed.username is not None or parsed.password is not None
                or parsed.fragment or any(ord(char) < 33 for char in url)
                or not any(hostname == root or hostname.endswith("." + root) for root in ALLOWED_HOSTS[platform])):
            raise ValueError()
    except (ValueError, UnicodeError):
        raise AvatarError("Profile picture URL is not supported.") from None
    return parsed


def image_type(data):
    # Send only raster image formats, with a MIME type obtained from the bytes.
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if len(data) >= 16 and data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis"):
        return "image/avif"
    raise AvatarError("The profile picture is not a supported image.")


def public_addresses(hostname):
    try:
        addresses = list(dict.fromkeys(item[4][0] for item in socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)))
        if not addresses or any(not ipaddress.ip_address(address).is_global or ipaddress.ip_address(address).is_multicast for address in addresses):
            raise ValueError()
        return addresses
    except (OSError, ValueError):
        raise AvatarError("Profile picture host is unavailable.") from None


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Keep TLS hostname verification while connecting to a checked public IP."""
    def __init__(self, host, address, timeout):
        super().__init__(host, timeout=timeout, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        sock = socket.create_connection((self.address, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


class AvatarService:
    """Call get only with a creator already present in the local discovery cache."""
    def __init__(self, cache_dir):
        self.cache_dir = Path(cache_dir)
        self._memory = OrderedDict()
        self._failed = OrderedDict()
        self._lock = threading.Lock()
        self._stripes = [threading.Lock() for _ in range(32)]
        self._slots = threading.BoundedSemaphore(4)

    def get(self, platform, creator):
        url = creator.get("avatar", "")
        validate_url(platform, url)
        key = hashlib.sha256((platform + "\0" + url).encode("utf-8")).hexdigest()
        stripe = self._stripes[int(key[:2], 16) % len(self._stripes)]
        if not stripe.acquire(timeout=REQUEST_SECONDS):
            raise AvatarError("Profile picture is still loading.")
        try:
            cached = self._cached(key)
            if cached:
                return cached
            with self._lock:
                failed_at = self._failed.get(key)
            if failed_at is not None and failed_at > time.monotonic() - 30:
                raise AvatarError("Profile picture is temporarily unavailable.")
            if not self._slots.acquire(timeout=REQUEST_SECONDS):
                raise AvatarError("Profile pictures are still loading.")
            try:
                result = self._download(platform, url)
            except (OSError, ValueError, http.client.HTTPException):
                with self._lock:
                    self._failed[key] = time.monotonic()
                    while len(self._failed) > MAX_CACHE_ITEMS:
                        self._failed.popitem(last=False)
                raise AvatarError("Profile picture is temporarily unavailable.") from None
            finally:
                self._slots.release()
            self._remember(key, result)
            return result
        finally:
            stripe.release()

    def _cached(self, key):
        now = time.time()
        with self._lock:
            cached = self._memory.get(key)
            if cached and now - cached[0] < CACHE_SECONDS:
                self._memory.move_to_end(key)
                return cached[1]
            self._memory.pop(key, None)
        try:
            path = self.cache_dir / (key + ".avatar")
            stat = path.stat()
            if now - stat.st_mtime >= CACHE_SECONDS or stat.st_size > MAX_IMAGE_BYTES:
                return None
            data = path.read_bytes()
            result = (data, image_type(data))
            with self._lock:
                self._memory[key] = (stat.st_mtime, result)
                while len(self._memory) > MAX_CACHE_ITEMS:
                    self._memory.popitem(last=False)
            return result
        except (OSError, AvatarError):
            return None

    def _remember(self, key, result):
        with self._lock:
            self._memory[key] = (time.time(), result)
            self._failed.pop(key, None)
            while len(self._memory) > MAX_CACHE_ITEMS:
                self._memory.popitem(last=False)
        temporary = None
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.cache_dir, prefix=".avatar-", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(result[0])
            os.replace(temporary, self.cache_dir / (key + ".avatar"))
            files = sorted(self.cache_dir.glob("*.avatar"), key=lambda path: path.stat().st_mtime, reverse=True)
            for path in files[MAX_CACHE_ITEMS:]:
                path.unlink(missing_ok=True)
        except OSError:
            pass  # A read-only disk must not prevent profile photos from loading.
        finally:
            if temporary:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass

    def _download(self, platform, url):
        deadline = time.monotonic() + REQUEST_SECONDS
        for redirect in range(4):
            parsed = validate_url(platform, url)
            addresses = public_addresses(parsed.hostname)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AvatarError("Profile picture request timed out.")
            connection = _PinnedHTTPSConnection(parsed.hostname, addresses[0], remaining)
            try:
                path = parsed.path or "/"
                if parsed.query:
                    path += "?" + parsed.query
                connection.request("GET", path, headers={
                    "User-Agent": "Mozilla/5.0",
                    "Accept": "image/avif,image/webp,image/png,image/jpeg,image/gif",
                    "Referer": "https://onlyfans.com/" if platform == "onlyfans" else "https://www.patreon.com/",
                })
                response = connection.getresponse()
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location")
                    if redirect == 3 or not location:
                        raise AvatarError("Profile picture redirect was rejected.")
                    url = urljoin(url, location)
                    continue
                if response.status != 200:
                    raise AvatarError("Profile picture is unavailable.")
                length = response.getheader("Content-Length")
                if length and (not length.isdigit() or int(length) > MAX_IMAGE_BYTES):
                    raise AvatarError("Profile picture is too large.")
                advertised = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                if advertised not in ("", "application/octet-stream", "image/png", "image/jpeg", "image/gif", "image/webp", "image/avif"):
                    raise AvatarError("Profile picture is not an image.")
                chunks, size = [], 0
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise AvatarError("Profile picture request timed out.")
                    if connection.sock:
                        connection.sock.settimeout(remaining)
                    chunk = response.read1(min(65536, MAX_IMAGE_BYTES + 1 - size))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    size += len(chunk)
                    if size > MAX_IMAGE_BYTES:
                        raise AvatarError("Profile picture is too large.")
                data = b"".join(chunks)
                return data, image_type(data)
            finally:
                connection.close()
        raise AvatarError("Profile picture is unavailable.")
