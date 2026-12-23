"""Local session and media-tool services shared by the web UI and terminal launcher.

No network access or credential reads happen at import time. Automatic login uses
an OnlySnap-owned browser profile on Windows desktop and runs only after the
user requests it. Other systems use manual header paste.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import errno
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import platform as system_platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from datetime import datetime, timezone
from http.client import HTTPException
from urllib.parse import urlparse
from urllib.request import Request, urlopen
import zipfile


ROOT = Path(__file__).resolve().parent.parent
SITE_DIR = Path(__file__).resolve().parent
CONFIG_DIR = SITE_DIR / "Configs"
PLATFORMS = {"onlyfans": "OnlyFans", "patreon": "Patreon"}
MAX_HEADERS = 256 * 1024
MAX_DOWNLOAD = 600 * 1024 * 1024
MAX_BINARY = 500 * 1024 * 1024
MANUAL_LOGIN_MESSAGE = "Browser login is available on Windows desktop only. Use manual paste on macOS, Linux, and servers."
_AUTH_LOCK = threading.RLock()
_INSTALL_LOCK = threading.Lock()
_PROBE_CACHE = {}
_PROBE_LOCK = threading.Lock()


def _launcher_version(source):
    # Keep the literal assignment in OnlySnap.py readable by older launchers.
    match = re.search(
        r"""^CURRENT_VERSION[ \t]*=[ \t]*(['"])([0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9})\1[ \t]*\r?$""",
        source, re.MULTILINE,
    )
    return match.group(2) if match else None


try:
    APP_VERSION = _launcher_version((ROOT / "OnlySnap.py").read_text(encoding="utf-8-sig")) or "unknown"
except (OSError, UnicodeError):
    APP_VERSION = "unknown"


def check_for_update(log):
    """Check the public launcher as plain text, only when a terminal requests it."""
    url = "https://raw.githubusercontent.com/jordon31/OnlySnap/main/OnlySnap.py"
    if APP_VERSION == "unknown":
        log("Could not verify the installed version.")
        return None
    log(f"Checking for updates (Current: v{APP_VERSION})...")
    try:
        with urlopen(url, timeout=5) as response:
            remote = _launcher_version(response.read(65536).decode("utf-8-sig")) if response.status == 200 else None
    except (OSError, HTTPException, UnicodeError):
        remote = None
    if not remote:
        log("Could not check for updates on GitHub.")
        return None
    if tuple(map(int, remote.split("."))) > tuple(map(int, APP_VERSION.split("."))):
        log(f"Update available: v{remote}")
        log("Download at https://github.com/jordon31/OnlySnap")
        return remote
    log("No newer version available.")
    return None


class ServiceError(Exception):
    """A user-safe error that never includes session values."""


def _platform(value):
    if not isinstance(value, str) or value.lower() not in PLATFORMS:
        raise ServiceError("Choose OnlyFans or Patreon.")
    return value.lower()


def _auth_path(platform):
    return CONFIG_DIR / PLATFORMS[_platform(platform)] / "Auth.json"


def _load_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix=".onlysnap-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def ensure_config(platform):
    """Copy the engine's shipped defaults only when no configuration exists."""
    folder = _auth_path(platform).parent
    config = folder / "Config.json"
    example = folder / "Config.json.example"
    with _AUTH_LOCK:
        if not config.exists() and example.is_file():
            _atomic_json(config, _load_json(example))


def parse_cookies(text):
    cookies = {}
    for segment in str(text or "").split(";"):
        if "=" in segment:
            key, value = segment.strip().split("=", 1)
            if key.strip():
                cookies[key.strip()] = value.strip()
    return cookies


# Cloudflare bot cookies (__cf_bm/_cfuvid) are deliberately not stored: they
# belong to the browser TLS/IP session, not to the OnlyFans API session, and
# forwarding a copied value from the Python client can trigger HTTP 403.
_HEADER_KEYS = {
    "cookie", "user-agent", "user-id", "x-bc", "x-hash", "x-of-rev",
    "x-csrf-signature", "sess", "st", "fp", "csrf", "lang", "session_id",
}


def parse_headers(platform, raw):
    """Accept request headers, alternating DevTools lines or an Auth JSON object.

    Only recognized fields are retained. This is a parser, not session validation;
    save_auth reports the names of missing fields without reflecting the input.
    """
    platform = _platform(platform)
    if isinstance(raw, str):
        if len(raw) > MAX_HEADERS:
            raise ServiceError("The pasted headers are too large.")
        text = raw.strip()
        if not text:
            raise ServiceError("Paste the request headers first.")
        if text.startswith("{"):
            try:
                raw = json.loads(text)
            except ValueError:
                raise ServiceError("The pasted JSON is not valid.") from None
        else:
            raw = {}
            lines = text.splitlines()
            index = 0
            while index < len(lines):
                line = lines[index].strip()
                if ":" in line:
                    key, value = line.split(":", 1)
                    if key.strip().lower() in _HEADER_KEYS and value.strip():
                        raw[key.strip().lower()] = value.strip()
                if line.lower() in _HEADER_KEYS and index + 1 < len(lines):
                    raw[line.lower()] = lines[index + 1].strip()
                    index += 1
                elif re.match(r"^(?:sess|session_id|auth_id|fp|csrf|st|lang)=", line) and "cookie" not in raw:
                    raw["cookie"] = line
                index += 1
    if not isinstance(raw, dict):
        raise ServiceError("Paste request headers or a JSON object.")
    if isinstance(raw.get("headers"), dict):
        raw = raw["headers"]
    data = {}
    for key, value in raw.items():
        normalized = str(key).strip().lower()
        if normalized not in _HEADER_KEYS:
            continue
        if not isinstance(value, (str, int)) or isinstance(value, bool):
            raise ServiceError("Header values must be text.")
        value = str(value).strip()
        if any(character in value for character in ("\r", "\n", "\x00")):
            raise ServiceError("A header contains an invalid line break.")
        if len(value) > MAX_HEADERS:
            raise ServiceError("A header value is too large.")
        if value:
            data[normalized] = value
    cookies = parse_cookies(data.get("cookie", ""))
    if platform == "onlyfans":
        result = {key: data.get(key, "") for key in
                  ("user-agent", "user-id", "x-bc", "x-hash", "x-of-rev", "sess", "st", "fp", "csrf", "lang")}
        for field, cookie in (("sess", "sess"), ("st", "st"), ("fp", "fp"), ("csrf", "csrf"), ("lang", "lang")):
            result[field] = cookies.get(cookie, result[field])
        result["user-id"] = data.get("user-id") or cookies.get("auth_id", "")
        # fp is a cookie fingerprint, not a reliable replacement for the x-bc
        # request header. Wait for /api2/ traffic during automatic capture.
        result["x-bc"] = data.get("x-bc", "")
        if data.get("user-id") and cookies.get("auth_id") and data["user-id"] != cookies["auth_id"]:
            raise ServiceError("The user-id header and auth_id cookie belong to different sessions. Copy one complete authenticated request.")
        return result
    cookie = data.get("cookie", "")
    if not cookie and data.get("session_id"):
        cookie = "session_id=" + data["session_id"]
    return {"user-agent": data.get("user-agent", ""), "cookie": cookie,
            "x-csrf-signature": data.get("x-csrf-signature", "")}


def _missing_fields(platform, data):
    fields = ("user-agent", "user-id", "x-bc", "sess") if platform == "onlyfans" else ("user-agent", "cookie")
    missing = [field for field in fields if not isinstance(data.get(field), str) or not data[field].strip()]
    if platform == "onlyfans" and data.get("user-id"):
        user_id = str(data["user-id"])
        if not user_id.isascii() or not user_id.isdigit() or not user_id.strip("0"):
            missing.append("valid user-id")
    if platform == "patreon" and not parse_cookies(data.get("cookie", "")).get("session_id"):
        missing.append("session_id cookie")
    return missing


def auth_status(platform):
    platform = _platform(platform)
    path = _auth_path(platform)
    with _AUTH_LOCK:
        data = _load_json(path)
    missing = _missing_fields(platform, data)
    meta = data.get("_onlysnap", {})
    if not isinstance(meta, dict):
        meta = {}
    method = meta.get("method")
    if method not in ("manual", "auto"):
        method = "existing" if data else None
    updated_at = meta.get("updated_at")
    if not isinstance(updated_at, str) or not re.fullmatch(r"[0-9T:.+Z-]{10,40}", updated_at):
        updated_at = None
    return {"platform": platform, "configured": not missing, "connected": False,
            "method": method, "updated_at": updated_at, "missing": missing,
            "message": "Session saved. Load creators to verify it." if not missing else "Session headers are incomplete."}


def save_auth(platform, raw, method="manual"):
    platform = _platform(platform)
    data = parse_headers(platform, raw)
    missing = _missing_fields(platform, data)
    if missing:
        raise ServiceError("Missing or invalid: " + ", ".join(missing) + ". Copy the complete request headers from DevTools.")
    if method not in ("manual", "auto"):
        raise ServiceError("Unsupported login method.")
    data["_onlysnap"] = {"method": method, "updated_at": datetime.now(timezone.utc).isoformat()}
    try:
        with _AUTH_LOCK:
            ensure_config(platform)
            _atomic_json(_auth_path(platform), data)
    except OSError:
        raise ServiceError("The session could not be saved. Check permissions for Site/Configs.") from None
    return auth_status(platform)


def disconnect_auth(platform):
    """Remove the local Auth file. Browser login state is left to the browser."""
    platform = _platform(platform)
    try:
        with _AUTH_LOCK:
            _auth_path(platform).unlink(missing_ok=True)
    except OSError:
        raise ServiceError("The saved session could not be removed.") from None
    return auth_status(platform)


def _manual_only():
    return (system_platform.system() != "Windows" or
            os.environ.get("ONLYSNAP_AUTH_MODE", "").lower() == "manual" or
            bool(os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY")))


def _browser_candidates():
    candidates = {"chrome": [], "edge": [], "brave": []}
    if system_platform.system() == "Windows":
        roots = [os.environ.get(key) for key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        suffixes = {"chrome": "Google/Chrome/Application/chrome.exe",
                    "edge": "Microsoft/Edge/Application/msedge.exe",
                    "brave": "BraveSoftware/Brave-Browser/Application/brave.exe"}
        for key, suffix in suffixes.items():
            candidates[key] = [str(Path(root) / suffix) for root in roots if root]
    elif system_platform.system() == "Darwin":
        suffixes = {"chrome": "Google Chrome.app/Contents/MacOS/Google Chrome",
                    "edge": "Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                    "brave": "Brave Browser.app/Contents/MacOS/Brave Browser"}
        for key, suffix in suffixes.items():
            candidates[key] = [str(root / suffix) for root in (Path("/Applications"), Path.home() / "Applications")]
    return candidates


def _default_browser():
    if system_platform.system() == "Windows":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice") as key:
                value = winreg.QueryValueEx(key, "ProgId")[0].lower()
            return next((name for name in ("brave", "chrome", "edge") if name in value), None)
        except (OSError, ImportError):
            pass
    return None


def browser_status():
    names = {"chrome": "Google Chrome", "edge": "Microsoft Edge", "brave": "Brave"}
    items = []
    for name, paths in _browser_candidates().items():
        executable = next((path for path in paths if Path(path).is_file()), None)
        items.append({"id": name, "name": names[name], "path": executable, "available": bool(executable)})
    default = _default_browser()
    items.sort(key=lambda item: item["id"] != default)
    installed = importlib.util.find_spec("playwright") is not None
    available = [item for item in items if item["available"]]
    manual = _manual_only()
    message = (MANUAL_LOGIN_MESSAGE if manual else
               "Install browser support in Tools to enable automatic login." if not installed else
               "Install Chrome, Edge or Brave, or paste headers manually." if not available else
               "Opens a separate OnlySnap browser profile. Sign in once; its session is reused.")
    return {"supported": list(names), "available": available, "items": items,
            "playwright_installed": installed, "autoLoginAvailable": bool(available and installed and not manual),
            "manualOnly": manual, "isMac": system_platform.system() == "Darwin" or sys.platform == "darwin", "message": message}


def _notify(callback, message, **extra):
    if callback:
        callback({"message": message, **extra})


def _cancelled(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise ServiceError("Operation cancelled.")


def _close_login_context(context):
    try:
        context.close()
    except Exception:
        pass


def _browser_response_auth(platform, response, allowed_hosts):
    """Read one accepted response's request; never combine requests or cookie jars."""
    if response.status != 200:
        return None
    request = response.request
    parsed_url = urlparse(request.url)
    if parsed_url.scheme != "https" or parsed_url.hostname not in allowed_hosts:
        return None
    if platform == "onlyfans" and parsed_url.path.rstrip("/") != "/api2/v2/users/me":
        return None
    headers = request.all_headers()
    parsed = parse_headers(platform, headers)
    if _missing_fields(platform, parsed):
        return None
    if platform == "onlyfans":
        account = response.json()
        if not isinstance(account, dict) or account.get("error") or account.get("errors"):
            return None
        # Some users/me versions omit isAuth. An explicit denial always wins;
        # otherwise the positive account ID must match this exact request.
        if "isAuth" in account and account["isAuth"] is not True:
            return None
        identity = account.get("id")
        if isinstance(identity, bool) or not isinstance(identity, (str, int)):
            return None
        identity = str(identity)
        if not identity.isascii() or not identity.isdigit() or not identity.strip("0"):
            return None
        # The current web client signs /users/me as an anonymous bootstrap
        # request: no user-id header (sig user 0), while the auth_id cookie
        # identifies the account. Accept either the header or the cookie, but
        # never a request that carries neither or disagrees with the response.
        request_identity = str(headers.get("user-id", "")).strip()
        cookie_identity = str(parse_cookies(headers.get("cookie", "")).get("auth_id") or "").strip()
        if identity != parsed["user-id"]:
            return None
        if request_identity and identity != request_identity:
            return None
        if cookie_identity and identity != cookie_identity:
            return None
        if not request_identity and not cookie_identity:
            return None
    return parsed


def _reset_owned_login_context(context, allowed_hosts, cancel_event):
    """Reset only the explicit OnlySnap profile before registering capture."""
    _cancelled(cancel_event)
    previous_pages = list(context.pages)
    # A page without an opener has fresh sessionStorage. Keep it open while
    # closing old tabs so Chromium does not exit when its last tab disappears.
    page = context.new_page()
    for previous in previous_pages:
        previous.close()
    _cancelled(cancel_event)
    context.clear_cookies()
    protocol = context.new_cdp_session(page)
    try:
        for host in sorted(allowed_hosts):
            _cancelled(cancel_event)
            protocol.send("Storage.clearDataForOrigin", {"origin": "https://" + host, "storageTypes": "all"})
    finally:
        protocol.detach()
    return page


def capture_browser_auth(platform, browser="auto", callback=None, cancel_event=None, timeout=180, switch_account=False):
    platform = _platform(platform)
    if type(switch_account) is not bool:
        raise ServiceError("Choose whether to switch accounts.")
    if _manual_only():
        raise ServiceError(MANUAL_LOGIN_MESSAGE)
    status = browser_status()
    if not status["playwright_installed"]:
        raise ServiceError("Install browser support from Tools before using automatic login.")
    if not isinstance(browser, str):
        raise ServiceError("Select a supported browser.")
    browser = browser.lower()
    candidates = status["available"]
    selected = next((item for item in candidates if browser == "auto" or item["id"] == browser), None)
    if not selected:
        raise ServiceError("The selected browser is unavailable. Install Chrome, Edge or Brave, or use manual paste.")
    _cancelled(cancel_event)
    try:
        from playwright.sync_api import sync_playwright, Error as PlaywrightError
    except ImportError:
        raise ServiceError("Browser support is incomplete. Reinstall it from Tools.") from None
    profile = ROOT / ".onlysnap" / "browser-profiles" / platform / selected["id"]
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    # No personal browser profile is opened, copied, modified or terminated.
    target = "https://onlyfans.com/my/chats/" if platform == "onlyfans" else "https://www.patreon.com/home"
    allowed_hosts = {"onlyfans.com", "www.onlyfans.com"} if platform == "onlyfans" else {"patreon.com", "www.patreon.com"}
    accepted = None
    context = None
    _notify(callback, "Opening " + selected["name"] + ". Sign in on the website, then leave the tab open.")
    try:
        with sync_playwright() as playwright, ExitStack() as cleanup:
            context = playwright.chromium.launch_persistent_context(
                str(profile), executable_path=selected["path"], headless=False,
                viewport={"width": 1280, "height": 820}, timeout=20000,
                args=["--no-first-run", "--no-default-browser-check"],
            )
            # Close our context while its driver is still alive, including when
            # cancellation or browser errors unwind the login loop.
            cleanup.callback(_close_login_context, context)
            if switch_account:
                _notify(callback, "Preparing a fresh sign-in in the OnlySnap browser. Your saved session is kept until a new login succeeds.")
                page = _reset_owned_login_context(context, allowed_hosts, cancel_event)
            else:
                page = context.pages[0] if context.pages else context.new_page()

            def observe(response):
                nonlocal accepted
                try:
                    candidate = _browser_response_auth(platform, response, allowed_hosts)
                    if candidate is not None:
                        accepted = candidate
                except (PlaywrightError, ServiceError, ValueError, TypeError, AttributeError):
                    # Missing, malformed, failed and anonymous responses cannot
                    # contribute any fields to a later authenticated capture.
                    pass
            context.on("response", observe)
            _cancelled(cancel_event)
            try:
                page.goto(target, wait_until="domcontentloaded", timeout=15000)
            except PlaywrightError:
                pass
            deadline = time.monotonic() + max(15, min(float(timeout), 600))
            _notify(callback, "Waiting for a confirmed signed-in OnlyFans account. Complete any login or verification in the browser." if platform == "onlyfans" else "Waiting for a complete signed-in session. Complete any login or verification in the browser.")
            while time.monotonic() < deadline:
                _cancelled(cancel_event)
                if not context.pages:
                    raise ServiceError("The login browser was closed before a session was captured.")
                page = context.pages[0]
                if accepted is not None:
                    _cancelled(cancel_event)
                    saved = save_auth(platform, accepted, method="auto")
                    _notify(callback, "Session saved locally. Load creators to verify access.")
                    return saved
                page.wait_for_timeout(300)
            raise ServiceError("Login timed out before a complete account session was confirmed. Retry or use manual paste.")
    except ServiceError:
        raise
    except Exception:
        # Browser errors can include request headers or URLs. Never return them.
        raise ServiceError("The login browser could not complete the request. Close other OnlySnap login windows and retry, or paste headers manually.") from None


TOOLS = {
    "ffmpeg": {"name": "FFmpeg", "args": ["-version"], "match": "ffmpeg version",
               "source": "https://ffmpeg.org/download.html"},
    "mp4decrypt": {"name": "mp4decrypt", "args": [], "match": "mp4decrypt",
                   "source": "https://www.bento4.com/downloads/"},
    "N_m3u8DL-RE": {"name": "N_m3u8DL-RE", "args": ["--version"], "match": "n_m3u8dl-re",
                    "source": "https://github.com/nilaoda/N_m3u8DL-RE/releases"},
}


def _tool_id(value):
    if not isinstance(value, str):
        raise ServiceError("Unknown media tool.")
    for key in TOOLS:
        if value.lower() == key.lower():
            return key
    raise ServiceError("Unknown media tool.")


def _filename(tool):
    return tool + (".exe" if system_platform.system() == "Windows" else "")


def _tool_candidates(tool):
    name = _filename(tool)
    paths = [ROOT / "dmr" / name, SITE_DIR / "dmr" / name]
    found = shutil.which(name)
    if found:
        paths.append(Path(found))
    # Continue beyond a broken executable that shadows a healthy PATH entry.
    paths.extend(Path(folder) / name for folder in os.get_exec_path() if folder)
    seen = set()
    for path in paths:
        absolute = path.resolve()
        identity = os.path.normcase(str(absolute))
        if identity not in seen:
            seen.add(identity)
            if absolute.is_file():
                yield absolute


def _probe_failure_message(output="", returncode=None, error=None):
    """Describe runtime failures without reflecting arbitrary executable output."""
    lower = output.lower()
    if any(value in lower for value in ("must install or update .net", "hostfxr", "libhostpolicy")):
        return "This copy requires a .NET runtime. Reinstall the official standalone tool from Tools, or install the required runtime yourself and recheck."
    if system_platform.system() == "Windows":
        winerror = getattr(error, "winerror", None)
        status = (returncode & 0xFFFFFFFF) if isinstance(returncode, int) else None
        if winerror in (126, 14001) or status in (0xC0000135, 0xC0000142) or any(
                value in lower for value in ("vcruntime", "msvcp", "side-by-side", "dll was not found")):
            arch = _architecture()
            return ("A required Windows DLL or runtime is missing or could not load. Install or repair the Microsoft Visual C++ Redistributable for "
                    + arch + " from Microsoft's official downloads, then recheck or retry installation. OnlySnap does not install system runtimes.")
        if winerror in (193, 216) or status == 0xC000007B:
            return "This executable or one of its libraries has the wrong architecture. Install a matching build for this system."
    elif system_platform.system() in ("Darwin", "Linux"):
        platform = _platform_label()
        if isinstance(error, PermissionError):
            return f"Execution denied on {platform}. Check file permissions and whether this volume allows programs to run."
        if (getattr(error, "errno", None) == errno.ENOEXEC
                or "bad cpu type" in str(error).lower()
                or any(s in lower for s in ("bad cpu type", "incompatible architecture", "exec format error"))):
            return f"Unsupported executable format or architecture. Choose a build for {platform}."
    if any(value in lower for value in ("error while loading shared libraries", "error loading shared library", "glibc_", "library not loaded")):
        return "A required system library is missing or incompatible. Install a compatible build using the tool's project website or your system package manager, then recheck."
    if error is not None:
        return "The file cannot run on this system. Check its architecture, permissions and required system libraries."
    return "The executable did not pass its version check."


def _probe(tool, path, refresh=False):
    path = Path(path)
    try:
        info = path.stat()
    except OSError:
        return False, "", "File is unavailable."
    cache_key = (tool, str(path), info.st_mtime_ns, info.st_size, info.st_mode)
    with _PROBE_LOCK:
        cached = _PROBE_CACHE.get(cache_key)
    if not refresh and cached:
        checked_at, answer = cached
        # A runtime repair does not change the binary's mtime or size. Retry
        # failures soon enough to notice repaired DLLs and system libraries.
        if time.monotonic() - checked_at < (300 if answer[0] else 15):
            return answer
    try:
        result = subprocess.run([str(path), *TOOLS[tool]["args"]], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace", timeout=8,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        output = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", result.stdout or "")
        # Bento4 prints help and returns 1 when invoked without an input file.
        valid_exit = result.returncode == 0 or (tool == "mp4decrypt" and result.returncode == 1)
        identity = TOOLS[tool]["match"] in output.lower()
        if tool == "mp4decrypt":
            identity = identity or ("mp4 decrypter" in output.lower() and "bento4" in output.lower())
        if tool == "N_m3u8DL-RE":
            identity = identity or bool(re.fullmatch(r"\s*\d+\.\d+\.\d+[^\r\n]*\s*", output))
        version = next((line.strip() for line in output.splitlines() if line.strip()), "")[:180]
        answer = (True, version, "Executable verified.") if valid_exit and identity else (False, "", _probe_failure_message(output, result.returncode))
    except subprocess.TimeoutExpired:
        answer = (False, "", "The executable did not respond within 8 seconds.")
    except OSError as error:
        answer = (False, "", _probe_failure_message(error=error))
    with _PROBE_LOCK:
        _PROBE_CACHE[cache_key] = (time.monotonic(), answer)
        if len(_PROBE_CACHE) > 100:
            _PROBE_CACHE.clear()
            _PROBE_CACHE[cache_key] = (time.monotonic(), answer)
    return answer


def _architecture():
    machine = system_platform.machine().lower()
    if machine in ("amd64", "x86_64", "x64"):
        return "x64"
    if machine in ("aarch64", "arm64"):
        return "arm64"
    return "unsupported"


def _platform_label():
    system = system_platform.system()
    arch = _architecture()
    if system == "Darwin":
        return "macOS Apple Silicon (arm64)" if arch == "arm64" else f"macOS ({arch})"
    return f"{system} ({arch})"


def _install_supported(tool):
    system, arch = system_platform.system(), _architecture()
    if tool == "N_m3u8DL-RE":
        return system in ("Windows", "Linux", "Darwin") and arch in ("x64", "arm64")
    if tool == "mp4decrypt":
        return arch == "x64" and system in ("Windows", "Linux", "Darwin")
    return (system in ("Windows", "Linux") and arch == "x64") or (system == "Linux" and arch == "arm64")


def tool_status(refresh=False):
    items = []
    for tool, definition in TOOLS.items():
        candidates = list(_tool_candidates(tool))
        state, path, version, message = "missing", None, "", "Not found in dmr, Site/dmr or PATH."
        for candidate in candidates:
            valid, detected_version, detail = _probe(tool, candidate, refresh=refresh)
            if valid:
                state, path, version, message = "ready", str(candidate), detected_version, detail
                break
            state, path, message = "broken", str(candidate), detail
        installable = _install_supported(tool)
        if state != "ready" and not installable:
            message += f" Automatic installation is unavailable for {_platform_label()}. Check for a compatible build on the project's website."
        items.append({"id": tool, "name": definition["name"], "state": state, "status": state,
                      "path": path, "version": version, "message": message, "detail": message,
                      "installable": installable, "source": definition["source"]})
    return items


def resolve_tool(tool_id):
    """Return a working executable from root dmr, legacy Site/dmr, then PATH."""
    tool = _tool_id(tool_id)
    for candidate in _tool_candidates(tool):
        if _probe(tool, candidate)[0]:
            return str(candidate)
    return None


_DOWNLOAD_HOSTS = {"api.github.com", "github.com", "release-assets.githubusercontent.com",
                   "objects.githubusercontent.com", "www.gyan.dev", "www.bok.net"}


def _request(url):
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in _DOWNLOAD_HOSTS or parsed.username or parsed.password:
        raise ServiceError("The download source is not an approved HTTPS host.")
    response = urlopen(Request(url, headers={"User-Agent": f"OnlySnap-Local/{APP_VERSION}", "Accept": "application/json,*/*"}), timeout=20)
    final = urlparse(response.geturl())
    if final.scheme != "https" or final.hostname not in _DOWNLOAD_HOSTS:
        response.close()
        raise ServiceError("The download redirected to an unexpected host.")
    return response


def _fetch_text(url):
    with _request(url) as response:
        body = response.read(3 * 1024 * 1024 + 1)
        if len(body) > 3 * 1024 * 1024:
            raise ServiceError("Download metadata is unexpectedly large.")
        return body.decode("utf-8")


def _release_asset(repo, match, tag="latest"):
    endpoint = "https://api.github.com/repos/" + repo + "/releases/" + ("latest" if tag == "latest" else "tags/" + tag)
    release = json.loads(_fetch_text(endpoint))
    for asset in release.get("assets", []):
        if match(asset.get("name", "").lower()):
            digest = asset.get("digest") or ""
            return {"url": asset["browser_download_url"], "name": asset["name"],
                    "sha256": digest[7:] if digest.startswith("sha256:") else None}
    raise ServiceError("The publisher has no matching archive for this operating system and architecture.")


def _download_spec(tool):
    system, arch = system_platform.system(), _architecture()
    if not _install_supported(tool):
        raise ServiceError("Automatic installation is unavailable for this platform. Use the tool's project website.")
    if tool == "N_m3u8DL-RE":
        triplet = {"Windows": "win", "Linux": "linux", "Darwin": "osx"}[system] + "-" + arch
        return _release_asset("nilaoda/N_m3u8DL-RE", lambda name: "_" + triplet + "_" in name and name.endswith((".zip", ".tar.gz")))
    if tool == "ffmpeg":
        if system == "Windows":
            url = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
            checksum = _fetch_text(url + ".sha256").split()[0].lower()
            if not re.fullmatch(r"[0-9a-f]{64}", checksum):
                raise ServiceError("The FFmpeg publisher did not provide a valid checksum.")
            return {"url": url, "name": "ffmpeg.zip", "sha256": checksum}
        triplet = "linux64" if arch == "x64" else "linuxarm64"
        return _release_asset("BtbN/FFmpeg-Builds", lambda name: "-" + triplet + "-gpl.tar.xz" in name)
    # Bento4's own binary distribution, linked from its official project site.
    suffix = {"Windows": "x86_64-microsoft-win32.zip", "Linux": "x86_64-unknown-linux.zip",
              "Darwin": "universal-apple-macosx.zip"}[system]
    listing = _fetch_text("https://www.bok.net/Bento4/binaries/")
    names = re.findall(r'href="(Bento4-SDK-[0-9-]+\.' + re.escape(suffix) + r')"', listing)
    if not names:
        raise ServiceError("Bento4 did not list a matching binary archive.")
    name = max(names, key=lambda value: tuple(map(int, re.search(r"SDK-([0-9-]+)", value).group(1).split("-"))))
    return {"url": "https://www.bok.net/Bento4/binaries/" + name, "name": name, "sha256": None}


def _download(spec, destination, callback=None, cancel_event=None):
    _cancelled(cancel_event)
    digest, received, last_report = hashlib.sha256(), 0, 0
    with _request(spec["url"]) as response, open(destination, "wb") as output:
        total = int(response.headers.get("Content-Length", "0") or 0)
        if total > MAX_DOWNLOAD:
            raise ServiceError("The archive exceeds the maximum download size.")
        while True:
            _cancelled(cancel_event)
            chunk = response.read(256 * 1024)
            if not chunk:
                break
            received += len(chunk)
            if received > MAX_DOWNLOAD:
                raise ServiceError("The archive exceeds the maximum download size.")
            output.write(chunk)
            digest.update(chunk)
            if time.monotonic() - last_report >= 1:
                _notify(callback, "Downloading: " + str(received // (1024 * 1024)) + " MB", progress=round(received / total * 100) if total else None)
                last_report = time.monotonic()
        if total and received != total:
            raise ServiceError("The download was incomplete. Retry the installation.")
    if not received:
        raise ServiceError("The publisher returned an empty download.")
    if spec.get("sha256") and digest.hexdigest() != spec["sha256"].lower():
        raise ServiceError("The archive checksum did not match. Nothing was installed.")


def _safe_member(name):
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or ".." in path.parts or any(":" in part for part in path.parts):
        raise ServiceError("The archive contains an unsafe path.")
    return path


def _extract_binary(archive, filename, destination):
    """Extract exactly one expected binary; never run archive extraction paths."""
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as bundle:
            selected = []
            for member in bundle.infolist():
                member_path = _safe_member(member.filename)
                if stat.S_ISLNK(member.external_attr >> 16):
                    raise ServiceError("The archive contains a symbolic link.")
                if member_path.name == filename and not member.is_dir():
                    selected.append(member)
            if len(selected) != 1 or not 0 < selected[0].file_size <= MAX_BINARY:
                raise ServiceError("The archive does not contain one valid expected executable.")
            with bundle.open(selected[0]) as source, open(destination, "wb") as output:
                shutil.copyfileobj(source, output, 1024 * 1024)
    else:
        with tarfile.open(archive, "r:*") as bundle:
            selected = []
            for member in bundle.getmembers():
                member_path = _safe_member(member.name)
                if member.issym() or member.islnk() or member.isdev():
                    raise ServiceError("The archive contains a link or device entry.")
                if member_path.name == filename and member.isfile():
                    selected.append(member)
            if len(selected) != 1 or not 0 < selected[0].size <= MAX_BINARY:
                raise ServiceError("The archive does not contain one valid expected executable.")
            with bundle.extractfile(selected[0]) as source, open(destination, "wb") as output:
                shutil.copyfileobj(source, output, 1024 * 1024)
    os.chmod(destination, 0o755)


def install_tools(tool="missing", callback=None, cancel_event=None):
    if tool not in ("missing", "all"):
        tool = _tool_id(tool)
    if not _INSTALL_LOCK.acquire(blocking=False):
        raise ServiceError("A tool installation is already running.")
    results = []
    try:
        for item in tool_status(refresh=True):
            if tool not in ("missing", "all", item["id"]):
                continue
            _cancelled(cancel_event)
            if item["state"] == "ready":
                _notify(callback, item["name"] + " is already working; keeping it.", tool=item["id"], status="ready")
                results.append({**item, "action": "kept"})
                continue
            if not item["installable"]:
                results.append({**item, "action": "unsupported", "success": False})
                _notify(callback, item["name"] + ": " + item["message"], level="warning", tool=item["id"])
                continue
            try:
                _notify(callback, "Finding the official " + item["name"] + " download.", tool=item["id"])
                spec = _download_spec(item["id"])
                folder = ROOT / "dmr"
                folder.mkdir(parents=True, exist_ok=True)
                # Staging on the target filesystem makes the final replacement atomic.
                with tempfile.TemporaryDirectory(prefix=".onlysnap-install-", dir=folder) as temporary:
                    temporary = Path(temporary)
                    archive = temporary / "download.archive"
                    executable = temporary / _filename(item["id"])
                    _download(spec, archive, callback, cancel_event)
                    _notify(callback, "Verifying " + item["name"] + ".", tool=item["id"])
                    _extract_binary(archive, _filename(item["id"]), executable)
                    valid, version, message = _probe(item["id"], executable, refresh=True)
                    if not valid:
                        raise ServiceError("The downloaded tool cannot run on this system. " + message)
                    _cancelled(cancel_event)
                    destination = folder / _filename(item["id"])
                    # A different process may have repaired it during the download.
                    working = resolve_tool(item["id"])
                    if working:
                        action = "kept"
                    else:
                        os.replace(executable, destination)
                        action = "installed"
                    final = next(entry for entry in tool_status(refresh=True) if entry["id"] == item["id"])
                    if final["state"] != "ready":
                        raise ServiceError("Installation finished but the executable verification failed.")
                    results.append({**final, "action": action, "success": True})
                    _notify(callback, item["name"] + " is ready.", tool=item["id"], status="ready")
            except ServiceError as error:
                if cancel_event is not None and cancel_event.is_set():
                    raise
                results.append({**item, "action": "failed", "success": False, "message": str(error), "detail": str(error)})
                _notify(callback, item["name"] + ": " + str(error), level="error", tool=item["id"])
            except Exception:
                message = "Download or installation failed. Check your internet connection, disk space and folder permissions, then retry."
                results.append({**item, "action": "failed", "success": False, "message": message, "detail": message})
                _notify(callback, item["name"] + ": " + message, level="error", tool=item["id"])
        return results
    finally:
        _INSTALL_LOCK.release()


def manual_auth_cli(platform):
    platform = _platform(platform)
    page = "https://onlyfans.com/my/chats/" if platform == "onlyfans" else "https://www.patreon.com/messages/?mode=user&tab=chats"
    print("1. Open " + page + " in your browser and sign in.")
    print("2. Open Developer Tools (Mac: Cmd+Option+I; Windows/Linux: Ctrl+Shift+I), then select Network.")
    print("3. Refresh the page (Mac: Cmd+R; Windows/Linux: Ctrl+R) with Network open.")
    if platform == "onlyfans":
        print("4. Select the request matching onlyfans.com/api2/v2/chats?limit=10&... (the remaining parameters may vary).")
    else:
        print("4. Select patreon.com/_next/data/.../messages.json?mode=user&tab=chats (the build ID in ... changes).")
    print("5. Open Headers > Request Headers. Select ALL request headers and copy them (Mac: Cmd+C; Windows/Linux: Ctrl+C).")
    print("6. Paste all copied headers below. Existing Auth JSON is also accepted. Type END on its own line, then press Enter to save.")
    print("On a server, copy the headers from your desktop browser and paste them here.")
    lines, size = [], 0
    while True:
        try:
            line = input()
        except EOFError:
            break
        if line.strip() == "END":
            break
        size += len(line) + 1
        if size > MAX_HEADERS:
            raise ServiceError("The pasted headers are too large.")
        lines.append(line)
    raw = "\n".join(lines)
    result = save_auth(platform, raw, method="manual")
    print("Session saved locally. The scraper will verify it when you load creators.")
    return result


def cookie_cli(platform, argv=None):
    parser = argparse.ArgumentParser(description=PLATFORMS[platform] + " session setup")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--manual", action="store_true", help="Paste headers directly in the terminal")
    modes.add_argument("--auto", action="store_true", help="Open an OnlySnap browser profile on Windows desktop")
    parser.add_argument("--browser", choices=("auto", "chrome", "edge", "brave"), default="auto")
    args = parser.parse_args(argv)
    try:
        manual = args.manual or _manual_only()
        if args.auto and manual:
            print(MANUAL_LOGIN_MESSAGE)
        if not args.auto and not manual:
            print("1. Open browser and capture session\n2. Paste request headers")
            manual = input("Select mode [2]: ").strip() != "1"
        if manual:
            manual_auth_cli(platform)
        else:
            capture_browser_auth(platform, args.browser, callback=lambda event: print(event["message"]))
        return 0
    except (ServiceError, EOFError) as error:
        print(str(error) or "No headers were entered.")
        return 1
    except KeyboardInterrupt:
        print("\nSession setup cancelled.")
        return 130


def main():
    parser = argparse.ArgumentParser(description="OnlySnap media tools")
    parser.add_argument("--check-tools", action="store_true")
    parser.add_argument("--install-tools", action="store_true")
    args = parser.parse_args()
    try:
        if args.install_tools:
            results = install_tools(callback=lambda event: print(event["message"]))
        else:
            results = tool_status(refresh=True)
        for item in results:
            print(item["name"] + ": " + item["state"] + " - " + item["message"])
        return 0 if all(item["state"] == "ready" for item in results) else 1
    except ServiceError as error:
        print(str(error))
        return 1
    except KeyboardInterrupt:
        print("\nTool setup cancelled.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
