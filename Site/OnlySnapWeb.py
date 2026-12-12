"""Loopback-only local web application for OnlySnap (standard library server)."""
from __future__ import annotations

import argparse
import base64
import copy
import datetime as dt
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
import webbrowser
import zipfile

try:
    from . import OnlySnapServices as services
    from . import OnlySnapPaths as paths
    from .OnlySnapAvatars import AvatarService, AvatarError, avatar_version
    from .OnlySnapBrowserBridge import BrowserBridge, BridgeError, EXTENSION_ORIGIN, ACTIVE_STATUSES as BROWSER_ACTIVE_STATES
    from .OnlySnapTrialsBridge import TrialsBridge, TrialsError
except ImportError:
    import OnlySnapServices as services
    import OnlySnapPaths as paths
    from OnlySnapAvatars import AvatarService, AvatarError, avatar_version
    from OnlySnapBrowserBridge import BrowserBridge, BridgeError, EXTENSION_ORIGIN, ACTIVE_STATUSES as BROWSER_ACTIVE_STATES
    from OnlySnapTrialsBridge import TrialsBridge, TrialsError

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent
WEB = SITE / "web"
EXTENSION = ROOT / "browser-extension"
EXTENSION_FILES = ("manifest.json", "background.js", "bridge-core.js", "content.js", "approve.html", "approve.css", "approve.js", "README.md")
APP_VERSION = services.APP_VERSION
PLATFORMS = {"onlyfans": "OnlyFans", "patreon": "Patreon"}
ACTIVE_STATES = {"queued", "running", "stopping"}
MAX_BODY = 1024 * 1024
CREATOR_LOAD_TIMEOUT = 60
DEPENDENCIES = {
    "textual": "textual", "requests": "requests", "colorama": "colorama",
    "pywidevine": "pywidevine", "Pillow": "PIL", "curl_cffi": "curl_cffi",
    "playwright": "playwright",
}
DEFAULT_SETTINGS = {
    "onlyfans": {
        "use_month_names": False, "use_month_numbers": False, "no_year_folders": False,
        "disable_cover_highlights": False, "disable_folder_highlights": False,
        "disable_download_post_with_txt": True, "download_tagged_posts": False,
        "merge_tagged_media": False, "download_labels": False, "thread_workers_count": 5,
        "custom_filename_prefix": "", "watermark_text": "", "trial_links_file": "", "download_directory": "",
    },
    "patreon": {"download_directory": ""},
}


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class APIError(Exception):
    def __init__(self, message, status=400, code="invalid_request"):
        super().__init__(message)
        self.status = status
        self.code = code


def platform_value(value):
    if not isinstance(value, str) or value not in PLATFORMS:
        raise APIError("Choose OnlyFans or Patreon.")
    return value


def clean_message(value):
    text = str(value)
    text = re.sub(r"https?://[^\s<>\"']+", "[remote URL]", text)
    text = re.sub(r"(?i)(cookie|sess|session_id|authorization|x-bc|x-csrf-signature|license key|decryption key)\s*[:=]\s*[^\r\n]+", r"\1: [redacted]", text)
    return text[:1800]


def dependency_status():
    items = []
    for package, module in DEPENDENCIES.items():
        try:
            installed = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            installed = False
        items.append({"id": package, "name": package, "installed": installed, "optional": package == "playwright"})
    return {"items": items, "ready": all(item["installed"] for item in items if not item["optional"])}


def read_settings(platform):
    settings = dict(DEFAULT_SETTINGS[platform])
    path = SITE / "Configs" / PLATFORMS[platform] / "Config.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        stored = data.get("settings", {})
        if isinstance(stored, dict):
            for key, default in settings.items():
                value = stored.get(key, default)
                if type(value) is type(default):
                    settings[key] = value
    except (OSError, ValueError, AttributeError):
        pass
    return settings


def write_settings(platform, changes):
    if not isinstance(changes, dict):
        raise APIError("Settings must be a JSON object.")
    changes = dict(changes)
    defaults = DEFAULT_SETTINGS[platform]
    if any(key not in defaults for key in changes):
        raise APIError("An unsupported setting was supplied.")
    for key, value in changes.items():
        if type(value) is not type(defaults[key]):
            raise APIError(f"Invalid value for {key}.")
        if key == "thread_workers_count" and not 1 <= value <= 20:
            raise APIError("Concurrent downloads must be between 1 and 20.")
        if isinstance(value, str) and len(value) > 500:
            raise APIError("Setting text is too long.")
        if key == "custom_filename_prefix" and (re.search(r'[<>:"/\\|?*\x00-\x1f]', value) or ".." in value):
            raise APIError("The filename prefix cannot contain path characters.")
    if "download_directory" in changes:
        try:
            changes["download_directory"] = paths.validate_directory(changes["download_directory"])
        except paths.PathError as exc:
            raise APIError(str(exc), 400, "invalid_download_directory") from None
    path = SITE / "Configs" / PLATFORMS[platform] / "Config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    merged = read_settings(platform)
    merged.update(changes)
    previous = data.get("settings", {})
    data["settings"] = {**(previous if isinstance(previous, dict) else {}), **merged}
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        temporary.write_text(json.dumps(data, indent=4, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return merged


def terminate_tree(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=10, check=False)
        except (OSError, subprocess.SubprocessError):
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if process.poll() is None:
        process.kill()


class AppState:
    def __init__(self):
        self.lock = threading.RLock()
        self.token = secrets.token_urlsafe(32)
        self.active = None
        self.history = []
        self.cancel = None
        self.processes = set()
        self.discovery = {key: self.empty_discovery() for key in PLATFORMS}
        self.discovery_cancel = {}
        self.auth_health = {}
        self.auth_versions = {}
        self.cached_tools = None
        self.cached_at = 0
        self.closing = False
        self.avatars = AvatarService(ROOT / ".onlysnap" / "avatar-cache")
        self.browser_bridge = BrowserBridge(save_auth=self.save_browser_auth)
        self.trials = TrialsBridge(SITE)

    def trials_request(self, action, body):
        body = dict(body)
        if action == "catalog":
            search = body.get("search", "")
            if not isinstance(search, str) or len(search) > 200:
                raise APIError("Use a search of up to 200 characters.")
            try:
                page = max(1, min(int(body.get("page", 1)), 100000))
            except (TypeError, ValueError):
                page = 1
            body = {"search": search, "page": page}
        elif action == "avatar":
            username = body.get("username")
            if not isinstance(username, str) or not re.fullmatch(r"[\w.-]{1,120}", username):
                raise APIError("Choose a creator from the trial catalog.")
            body = {"username": username}
        elif action == "profiles":
            usernames = body.get("usernames")
            if not isinstance(usernames, list) or len(usernames) > 24 or any(not isinstance(name, str) or not re.fullmatch(r"[\w.-]{1,120}", name) for name in usernames):
                raise APIError("Load profiles for up to 24 catalog creators at a time.")
            body = {"usernames": list(dict.fromkeys(usernames))}
        elif action in {"check", "claim"}:
            code = body.get("code")
            if not isinstance(code, str) or not code.strip() or len(code) > 500 or any(ord(character) < 32 for character in code):
                raise APIError("Choose a trial from the catalog.")
            body = {"code": code.strip()}
        elif action == "reload":
            body = {}
        else:
            raise APIError("Free Trials action not found.", 404, "not_found")
        with self.lock:
            if self.closing:
                raise APIError("OnlySnap is shutting down.", 503, "shutting_down")
            if action in {"profiles", "check", "claim"} and not self.auth_status("onlyfans").get("configured"):
                raise APIError("Connect your OnlyFans account before checking or subscribing to trials.", 409, "auth_required")
            discovery = self.discovery["onlyfans"]
            subscriptions = [{"id": str(item.get("id", "")), "username": str(item.get("username", ""))} for item in discovery["creators"]] if discovery["status"] == "ready" else None
        try:
            return self.trials.request(action, body, subscriptions=subscriptions)
        except TrialsError as exc:
            raise APIError(str(exc), exc.status, exc.code) from None

    def trial_avatar(self, username):
        status, payload = self.trials_request("avatar", {"username": username})
        if status != 200:
            raise APIError("Profile picture unavailable.", 404, "avatar_unavailable")
        try:
            mime = payload["mime"]
            content = base64.b64decode(payload["image"], validate=True)
            if not isinstance(mime, str) or not mime.startswith("image/") or "\n" in mime or "\r" in mime or not 0 < len(content) <= 8 * 1024 * 1024:
                raise ValueError
            return content, mime
        except (KeyError, TypeError, ValueError):
            raise APIError("Profile picture unavailable.", 404, "avatar_unavailable") from None

    def save_browser_auth(self, platform, headers):
        with self.lock:
            services.save_auth(platform, headers, method="auto")
            self.invalidate_creators(platform)

    @staticmethod
    def browser_login_available():
        return sys.platform == "win32" and not services._manual_only()

    def begin_browser_login(self, platform):
        with self.lock:
            if not self.browser_login_available():
                raise APIError("Browser login is available on Windows desktop only. Use manual paste on macOS, Linux, and servers.", 400, "manual_login_required")
            self.assert_idle()
            if any(item["status"] == "loading" for item in self.discovery.values()):
                raise APIError("Cancel creator loading before connecting your browser.", 409, "busy")
            return self.browser_bridge.begin(platform)

    def start_browser_auth(self, platform, browser="auto", switch_account=False):
        if services._manual_only():
            raise APIError("Browser login is available on Windows desktop only. Use manual paste on macOS, Linux, and servers.", 400, "manual_login_required")
        if not isinstance(browser, str) or browser.lower() not in {"auto", "chrome", "edge", "brave"}:
            raise APIError("Choose an available login browser.")
        if not isinstance(switch_account, bool):
            raise APIError("Choose whether to switch accounts.")
        browser = browser.lower()
        available = services.browser_status()
        if not available.get("playwright_installed"):
            raise APIError("Install browser support from Tools before using browser login.", 409, "browser_support_required")
        if not available.get("autoLoginAvailable") or not any(browser == "auto" or item["id"] == browser for item in available.get("available", [])):
            raise APIError("The selected browser is unavailable. Install Chrome, Edge or Brave, or paste headers manually.", 409, "browser_unavailable")

        def capture(job, event):
            payload = {"action": "auth", "platform": platform, "browser": browser}
            if switch_account:
                payload["switchAccount"] = True
            result = self.run_worker(payload, event, job=job, timeout=240)
            with self.lock:
                if event.is_set() or result.get("status") == "cancelled":
                    event.set()
                    return
                if result.get("status") != "completed":
                    raise APIError("Browser login ended before a session was saved. Try again or paste headers manually.", 502, "worker_failed")
                self.invalidate_creators(platform)

        with self.lock:
            if self.active and self.active["status"] in ACTIVE_STATES:
                raise APIError("Another operation is running. Stop it or wait for it to finish.", 409, "busy")
            if any(item["status"] == "loading" for item in self.discovery.values()):
                raise APIError("Cancel creator loading before opening the login browser.", 409, "busy")
            # A request made by the retired helper UI must not block this flow.
            # Cancellation also invalidates its ticket before a new login starts.
            self.browser_bridge.cancel()
            return self.start_job("auth", platform, capture)

    def creator_avatar(self, platform, identifier):
        with self.lock:
            creator = next((copy.deepcopy(item) for item in self.discovery[platform]["creators"] if str(item.get("id")) == identifier), None)
        if creator is None:
            raise APIError("Profile picture not found.", 404, "not_found")
        try:
            return self.avatars.get(platform, creator)
        except AvatarError:
            raise APIError("Profile picture unavailable.", 404, "avatar_unavailable") from None

    @staticmethod
    def empty_discovery():
        return {"status": "idle", "creators": [], "error": None, "errorCode": None, "startedAt": None, "timeoutSeconds": CREATOR_LOAD_TIMEOUT}

    def auth_status(self, platform):
        saved = services.auth_status(platform)
        path = SITE / "Configs" / PLATFORMS[platform] / "Auth.json"
        try:
            stat = path.stat()
            revision = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            revision = None
        revision = (saved.get("configured"), saved.get("updated_at"), revision)
        with self.lock:
            if self.auth_versions.get(platform) != revision:
                # A CLI/browser helper can replace Auth.json while discovery
                # is running. Its old response must not verify the new file.
                if platform in self.auth_versions:
                    self.invalidate_creators(platform)
                self.auth_versions[platform] = revision
                self.auth_health.pop(platform, None)
            health = self.auth_health.get(platform, {
                "status": "unverified" if saved.get("configured") else "missing",
                "message": "Session saved but not checked. Load creators to verify it." if saved.get("configured") else "Save a session in Connections before loading creators.",
                "errorCode": None, "checkedAt": None,
            })
            return {**saved, **copy.deepcopy(health), "connected": health["status"] == "valid"}

    def set_auth_health(self, platform, status, message, code=None):
        with self.lock:
            self.auth_status(platform)  # Notice externally replaced credentials first.
            self.auth_health[platform] = {"status": status, "message": clean_message(message), "errorCode": code, "checkedAt": now() if status in {"valid", "expired", "error", "verification_required"} else None}

    def auth_failure(self, platform, exc):
        code = getattr(exc, "code", "worker_failed")
        status = "expired" if code == "auth_expired" else "error"
        if platform == "onlyfans" and code == "verification_required":
            status = "verification_required"
        self.set_auth_health(platform, status, self.exception_message(exc), code)

    def tools(self, refresh=False):
        with self.lock:
            if refresh or self.cached_tools is None or time.monotonic() - self.cached_at > 60:
                items = services.tool_status(refresh=refresh)
                self.cached_tools = {"items": items, "ready": all(item.get("state") in {"ready", "installed", "ok"} for item in items if item.get("required", True))}
                self.cached_at = time.monotonic()
            return copy.deepcopy(self.cached_tools)

    def snapshot(self):
        browsers = services.browser_status()
        with self.lock:
            auth = {key: self.auth_status(key) for key in PLATFORMS}
            jobs = {"active": copy.deepcopy(self.active), "history": copy.deepcopy(self.history)}
            discovery = {key: {**{field: value.get(field) for field in ("status", "error", "errorCode", "startedAt", "timeoutSeconds")}, "count": len(value["creators"])} for key, value in self.discovery.items()}
        for job in ([jobs["active"]] if jobs["active"] else []) + jobs["history"]:
            for folder in job.get("folders", []):
                try:
                    paths.checked_creator_folder(job.get("downloadRoot"), folder["path"])
                    folder["available"] = True
                except paths.PathError:
                    folder["available"] = False
        return {
            "token": self.token, "activePlatform": "onlyfans", "app": {"name": "OnlySnap", "version": APP_VERSION, "local": True},
            "os": sys.platform, "isMac": sys.platform == "darwin",
            "platforms": {key: {"auth": auth[key], "settings": read_settings(key), "creators": discovery[key], "downloadDirectory": paths.directory_info(key, SITE)} for key in PLATFORMS},
            "jobs": jobs, "tools": self.tools(), "dependencies": dependency_status(), "browsers": browsers,
            "autoLoginAvailable": bool(browsers.get("autoLoginAvailable", False)),
            "browserLogin": self.browser_bridge.snapshot(),
            "browserLoginAvailable": self.browser_login_available(),
            "outputPath": str(ROOT / "Profiles"),
            "folderPickerAvailable": paths.picker_available(),
            "folderOpenAvailable": paths.folder_open_available(),
        }

    def append_log(self, job, message, level="info"):
        if job.get("kind") == "download" and str(message).strip().upper() == "SYNC COMPLETED.":
            return
        with self.lock:
            job["logs"].append({"time": now(), "level": level, "message": clean_message(message)})
            del job["logs"][:-400]

    def assert_idle(self):
        if self.browser_bridge.snapshot()["status"] in BROWSER_ACTIVE_STATES:
            raise APIError("Finish or cancel the current browser connection first.", 409, "browser_busy")
        if self.active and self.active["status"] in ACTIVE_STATES:
            raise APIError("Another operation is running. Stop it or wait for it to finish.", 409, "busy")

    def start_job(self, kind, platform, target, total=0):
        with self.lock:
            self.assert_idle()
            if self.closing:
                raise APIError("OnlySnap is shutting down.", 503, "shutting_down")
            event = threading.Event()
            job = {"id": secrets.token_hex(8), "kind": kind, "platform": platform, "status": "queued", "createdAt": now(), "startedAt": None, "finishedAt": None, "current": 0, "total": total, "progress": 0, "creator": None, "message": "Waiting to start", "logs": [], "error": None, "errorCode": None, "folders": []}
            self.active = job
            self.cancel = event
            result = copy.deepcopy(job)

        def execute():
            try:
                with self.lock:
                    if event.is_set():
                        raise APIError("Stopped by user.", 409, "cancelled")
                    job.update(status="running", startedAt=now(), message="Starting")
                target(job, event)
                with self.lock:
                    job["status"] = "cancelled" if event.is_set() else "completed"
                    if not event.is_set():
                        job["progress"] = 100
                    job["message"] = "Stopped by user" if event.is_set() else "Download completed." if kind == "download" else job.get("manualSetup", "Completed")
                    if kind == "download" and not event.is_set():
                        self.append_log(job, "Download completed.", "success")
            except Exception as exc:
                with self.lock:
                    job["status"] = "cancelled" if event.is_set() else "failed"
                    job["error"] = None if event.is_set() else self.exception_message(exc)
                    job["errorCode"] = None if event.is_set() else getattr(exc, "code", "worker_failed")
                    job["message"] = "Stopped by user" if event.is_set() else job["error"]
                    if not event.is_set() and platform and kind == "download" and job["errorCode"] in {"auth_expired", "verification_required", "access_denied", "request_rejected", "timeout", "network_error", "invalid_response"}:
                        self.auth_failure(platform, exc)
                if not event.is_set():
                    self.append_log(job, job["error"], "error")
            finally:
                with self.lock:
                    job["finishedAt"] = now()
                    self.history.insert(0, copy.deepcopy(job))
                    del self.history[20:]
                    if self.active is job:
                        self.active = None
                        self.cancel = None

        threading.Thread(target=execute, daemon=True, name=f"onlysnap-{kind}").start()
        return result

    @staticmethod
    def exception_message(exc):
        if isinstance(exc, (APIError, services.ServiceError)):
            return clean_message(str(exc))
        return f"{type(exc).__name__}: the operation failed. Check the activity log and try again."

    def stop_job(self):
        with self.lock:
            if not self.active or not self.cancel:
                raise APIError("There is no running operation to stop.", 409, "not_running")
            self.cancel.set()
            self.active["status"] = "stopping"
            self.active["message"] = "Stopping active work…"
            return copy.deepcopy(self.active)

    def invalidate_creators(self, platform):
        with self.lock:
            if platform in self.discovery_cancel:
                self.discovery_cancel[platform].set()
            self.discovery[platform] = self.empty_discovery()
            self.auth_health.pop(platform, None)

    def get_creators(self, platform, refresh=False):
        with self.lock:
            state = self.discovery[platform]
            if state["status"] == "loading":
                return copy.deepcopy(state)
            if not refresh:
                return copy.deepcopy(state)
            self.assert_idle()
            auth = self.auth_status(platform)
            if not auth.get("configured"):
                raise APIError("Save a session in Connections before loading creators.", 409, "auth_required")
            if not dependency_status()["ready"]:
                raise APIError("Install scraper dependencies from Tools first.", 409, "dependencies_required")
            # Ensure engine-required defaults are present, without altering custom settings.
            write_settings(platform, {})
            state = {**self.empty_discovery(), "status": "loading", "startedAt": now()}
            self.discovery[platform] = state
            event = threading.Event()
            finished = threading.Event()
            self.discovery_cancel[platform] = event
            self.set_auth_health(platform, "checking", "Checking your saved session with the platform…")

        def expire():
            if finished.wait(CREATOR_LOAD_TIMEOUT):
                return
            with self.lock:
                self.auth_status(platform)
                if self.discovery[platform] is state and state["status"] == "loading":
                    exc = APIError("Loading creators timed out. Check your connection and retry.", 504, "timeout")
                    state.update(status="error", error=str(exc), errorCode=exc.code)
                    self.auth_failure(platform, exc)
                    event.set()

        def discover():
            try:
                result = self.run_worker({"action": "creators", "platform": platform}, event, timeout=CREATOR_LOAD_TIMEOUT)
                with self.lock:
                    self.auth_status(platform)
                    if self.discovery[platform] is state and state["status"] == "loading":
                        if event.is_set() or result.get("status") == "cancelled":
                            state.update(status="cancelled", error=None, errorCode=None)
                            if self.auth_status(platform)["status"] == "checking":
                                self.set_auth_health(platform, "unverified", "Session check stopped. Load creators to try again.")
                            return
                        if result.get("status") != "completed" or not isinstance(result.get("creators"), list):
                            raise APIError("The scraper stopped before returning a creator list. Retry loading creators.", 500, "worker_failed")
                        state.update(status="ready", creators=result["creators"], error=None, errorCode=None)
                        self.set_auth_health(platform, "valid", "Session verified. Your account is connected.")
            except Exception as exc:
                with self.lock:
                    self.auth_status(platform)
                    if self.discovery[platform] is state and state["status"] == "loading":
                        state.update(status="error", error=self.exception_message(exc), errorCode=getattr(exc, "code", "worker_failed"))
                        self.auth_failure(platform, exc)
            finally:
                finished.set()

        threading.Thread(target=expire, daemon=True, name="onlysnap-creators-timeout").start()
        threading.Thread(target=discover, daemon=True, name="onlysnap-creators").start()
        return copy.deepcopy(state)

    def stop_creators(self, platform):
        with self.lock:
            state = self.discovery[platform]
            if state["status"] == "loading":
                event = self.discovery_cancel.get(platform)
                if event:
                    event.set()
                state.update(status="cancelled", error=None, errorCode=None)
                if self.auth_status(platform)["status"] == "checking":
                    self.set_auth_health(platform, "unverified", "Session check stopped. Load creators to try again.")
            return copy.deepcopy(state)

    def run_worker(self, payload, event, job=None, timeout=None):
        options = {"cwd": str(SITE), "stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL, "text": True, "encoding": "utf-8", "errors": "replace", "bufsize": 1}
        if os.name == "nt":
            options["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            options["start_new_session"] = True
        process = subprocess.Popen([sys.executable, "-u", str(SITE / "OnlySnapWorker.py")], **options)
        with self.lock:
            self.processes.add(process)
        result = None
        error = None
        deadline = time.monotonic() + timeout if timeout else None
        monitor_done = threading.Event()

        def monitor():
            while not monitor_done.wait(0.2):
                expired = deadline is not None and time.monotonic() > deadline
                if event.is_set() or expired:
                    try:
                        process.stdin.write('{"command":"stop"}\n')
                        process.stdin.flush()
                    except (OSError, ValueError):
                        pass
                    if not monitor_done.wait(3):
                        terminate_tree(process)
                    return

        try:
            process.stdin.write(json.dumps(payload) + "\n")
            process.stdin.flush()
            threading.Thread(target=monitor, daemon=True).start()
            for line in process.stdout:
                try:
                    entry = json.loads(line)
                except ValueError:
                    # Never forward raw child stdout: engine output may include secrets.
                    continue
                if not isinstance(entry, dict):
                    continue
                kind = entry.get("event")
                if kind == "result":
                    result = entry
                    break
                elif kind == "error":
                    code = entry.get("code") or "worker_failed"
                    status = 401 if code == "auth_expired" else 409 if code == "verification_required" and payload["platform"] == "onlyfans" else 502
                    error = APIError(clean_message(entry.get("message", "The scraper failed.")), status, code)
                    break
                elif kind == "auth" and entry.get("status") == "valid":
                    with self.lock:
                        self.auth_status(payload["platform"])
                        if not event.is_set():
                            self.set_auth_health(payload["platform"], "valid", "Session verified. Your account is connected.")
                elif job is not None:
                    with self.lock:
                        if kind == "log":
                            self.append_log(job, entry.get("message", ""), entry.get("level", "info"))
                        elif kind == "creator":
                            job.update(current=entry.get("index", 0), total=entry.get("total", 0), creator=entry.get("creator"), progress=0)
                        elif kind == "creator_done":
                            job["current"] = entry.get("current", 0)
                        elif kind == "folder" and job.get("kind") == "download":
                            self.record_folder(job, entry)
                        elif kind == "progress":
                            current, total = entry.get("current", 0), entry.get("total", 0)
                            ceiling = 99 if current < total or entry.get("message") == "Incomplete" else 100
                            job["progress"] = min(ceiling, max(0, round(current * 100 / total))) if total else 0
                            job["message"] = clean_message(entry.get("message", "Downloading"))
                            job["filesCurrent"], job["filesTotal"] = current, total
            # A terminal protocol event is sufficient. Imports, background
            # threads or a grandchild holding stdout must not delay the UI.
            if event.is_set():
                return {"status": "cancelled"}
            if error:
                raise error
            if result and result.get("status") == "completed":
                return result
            if deadline and time.monotonic() > deadline:
                label = "Browser login" if payload["action"] == "auth" else "Loading creators"
                raise APIError(f"{label} timed out. Check your connection and session, then retry.", 504, "timeout")
            raise APIError("The scraper stopped before completing the operation.", 500, "worker_failed")
        finally:
            monitor_done.set()
            if process.poll() is None:
                terminate_tree(process)
            process.wait(timeout=3)
            if os.name != "nt":
                # A tool may outlive a worker that exited cooperatively. Every
                # worker owns a separate session, so this cannot reach the UI.
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            for stream in (process.stdin, process.stdout):
                if stream:
                    stream.close()
            with self.lock:
                self.processes.discard(process)

    def start_download(self, platform, identifiers, force_full_scan=False):
        if not isinstance(force_full_scan, bool) or (force_full_scan and platform != "onlyfans"):
            raise APIError("Rescan all posts is a boolean option for OnlyFans downloads.")
        if not isinstance(identifiers, list) or not identifiers or len(identifiers) > 500 or any(not isinstance(value, str) for value in identifiers):
            raise APIError("Select one or more creators to download.")
        with self.lock:
            auth = self.auth_status(platform)
            if platform == "onlyfans" and auth["status"] == "verification_required":
                raise APIError(auth["message"], 409, "verification_required")
            known = self.discovery[platform]
            if known["status"] != "ready":
                raise APIError("Load creators before starting a download.", 409, "creators_required")
            by_id = {str(item["id"]): item for item in known["creators"]}
            by_id.update({str(item["username"]): item for item in known["creators"]})
            if any(value not in by_id for value in identifiers):
                raise APIError("One of these creators is no longer in the loaded list. Refresh and try again.")
            selected = list({by_id[value]["id"]: by_id[value] for value in identifiers}.values())
            download_root = str(paths.download_directory(platform, SITE).resolve())

        def download(job, event):
            with self.lock:
                job["downloadRoot"] = download_root
                job["creatorIds"] = [str(creator["id"]) for creator in selected]
            payload = {"action": "download", "platform": platform, "creators": selected, "downloadRoot": download_root}
            if force_full_scan:
                payload["forceFullScan"] = True
            result = self.run_worker(payload, event, job=job)
            if result.get("status") == "cancelled":
                event.set()
            elif result.get("status") != "completed":
                raise APIError("The download stopped before it completed. Review the activity log and retry.", 500, "worker_failed")

        return self.start_job("download", platform, download, total=len(selected))

    def record_folder(self, job, entry):
        identifier = str(entry.get("creatorId", ""))
        if identifier not in job.get("creatorIds", []):
            raise APIError("The download returned an unknown creator folder.", 502, "invalid_download_folder")
        try:
            folder = paths.checked_creator_folder(job.get("downloadRoot"), entry.get("path"), require_exists=False)
        except paths.PathError as exc:
            raise APIError(str(exc), 502, "invalid_download_folder") from None
        item = {"creatorId": identifier, "name": clean_message(entry.get("name") or identifier), "path": str(folder), "available": folder.is_dir()}
        with self.lock:
            job["folders"] = [previous for previous in job.get("folders", []) if previous["creatorId"] != identifier] + [item]

    def open_download_folder(self, job_id, creator_id):
        if not isinstance(job_id, str) or not isinstance(creator_id, str):
            raise APIError("Choose a creator folder from a download job.")
        with self.lock:
            jobs = ([self.active] if self.active else []) + self.history
            job = next((item for item in jobs if item["id"] == job_id and item["kind"] == "download"), None)
            folder = next((item for item in (job or {}).get("folders", []) if item["creatorId"] == creator_id), None)
            if not folder:
                raise APIError("This creator folder is no longer in the download history.", 404, "folder_not_found")
            root, recorded_path = job.get("downloadRoot"), folder["path"]
        try:
            target = paths.checked_creator_folder(root, recorded_path)
            return paths.open_folder(target)
        except paths.PathError as exc:
            raise APIError(str(exc), 409, "folder_unavailable") from None

    def service_callback(self, job):
        def callback(entry=None, **kwargs):
            if isinstance(entry, dict):
                message = entry.get("message") or entry.get("status") or "Working…"
                level = entry.get("level", "info")
                pct = entry.get("progress")
            else:
                message, level, pct = str(entry or kwargs.get("message") or "Working…"), "info", None
            self.append_log(job, message, level)
            with self.lock:
                job["message"] = clean_message(message)
                if isinstance(pct, (int, float)):
                    job["progress"] = min(100, max(0, pct))
        return callback

    def install_dependencies(self, job, event, group="all"):
        missing = [item["id"] for item in dependency_status()["items"] if not item["installed"] and (group != "scraper" or not item["optional"]) and (group != "browser" or item["optional"])]
        if not missing:
            self.append_log(job, "All requested Python dependencies are already installed.")
            return
        self.append_log(job, "Installing missing Python packages: " + ", ".join(missing))
        kwargs = {"cwd": str(ROOT), "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "text": True, "encoding": "utf-8", "errors": "replace"}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        else:
            kwargs["start_new_session"] = True
        process = subprocess.Popen([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", *missing], **kwargs)
        with self.lock:
            self.processes.add(process)
        def monitor():
            while process.poll() is None:
                if event.wait(0.25):
                    terminate_tree(process)
                    return
        threading.Thread(target=monitor, daemon=True).start()
        try:
            for line in process.stdout:
                self.append_log(job, line.strip())
            code = process.wait(timeout=10)
            if code and not event.is_set():
                raise APIError("Dependency installation failed. Check the activity log and Python installation.", 500, "install_failed")
            importlib.invalidate_caches()
        finally:
            process.stdout.close()
            with self.lock:
                self.processes.discard(process)

    def close(self):
        with self.lock:
            self.closing = True
            if self.cancel:
                self.cancel.set()
            for event in self.discovery_cancel.values():
                event.set()
            processes = list(self.processes)
        self.trials.close()
        for process in processes:
            try:
                terminate_tree(process)
            except (OSError, subprocess.SubprocessError):
                pass


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        # Windows SO_REUSEADDR can let two launchers bind the same endpoint,
        # leaving the browser attached to a stale version of the app.
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, address, state):
        self.state = state
        super().__init__(address, RequestHandler)


class RequestHandler(BaseHTTPRequestHandler):
    server_version = "OnlySnap"
    sys_version = ""

    def log_message(self, *_):
        pass

    def _check_request(self, post=False, browser_bridge=False):
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host = self.headers.get("Host", "").lower()
        if host not in hosts:
            raise APIError("This server only accepts local browser requests.", 403, "invalid_host")
        if browser_bridge:
            BrowserBridge.validate_origin(self.headers.get("Origin"))
            return
        origin = self.headers.get("Origin")
        if origin and origin != f"http://{host}":
            raise APIError("Cross-origin requests are not allowed.", 403, "invalid_origin")
        if self.headers.get("Sec-Fetch-Site", "") == "cross-site":
            raise APIError("Cross-site requests are not allowed.", 403, "invalid_origin")
        if post and not secrets.compare_digest(self.headers.get("X-OnlySnap-Token", ""), self.server.state.token):
            raise APIError("Refresh the page and try again.", 403, "invalid_token")

    def _reply(self, data, status=200, mime="application/json; charset=utf-8", extra_headers=None):
        try:
            body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            cache_control = (extra_headers or {}).get("Cache-Control", "no-store")
            self.send_header("Cache-Control", cache_control)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            if urlsplit(self.path).path.startswith("/api/browser-bridge/") and self.headers.get("Origin") == EXTENSION_ORIGIN:
                self.send_header("Access-Control-Allow-Origin", EXTENSION_ORIGIN)
                self.send_header("Vary", "Origin")
            for key, value in (extra_headers or {}).items():
                if key.lower() != "cache-control":
                    self.send_header(key, value)
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, ConnectionError):
            pass

    def _error(self, exc):
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, ConnectionError)):
            return
        if isinstance(exc, (APIError, BridgeError)):
            self._reply({"error": exc.code, "message": str(exc)}, exc.status)
        elif isinstance(exc, services.ServiceError):
            self._reply({"error": "service_error", "message": clean_message(str(exc))}, 400)
        else:
            self._reply({"error": "internal_error", "message": "The local operation failed. Check your settings and try again."}, 500)

    def do_GET(self):
        try:
            self._check_request()
            parsed = urlsplit(self.path)
            if parsed.path == "/api/state":
                self._reply(self.server.state.snapshot())
            elif parsed.path == "/api/trials/catalog":
                args = parse_qs(parsed.query)
                status, data = self.server.state.trials_request("catalog", {"search": args.get("search", [""])[0], "page": args.get("page", ["1"])[0]})
                self._reply(data, status)
            elif parsed.path == "/api/trials/avatar":
                args = parse_qs(parsed.query)
                content, mime = self.server.state.trial_avatar(args.get("username", [""])[0])
                self._reply(content, mime=mime, extra_headers={"Cache-Control": "public, max-age=86400"})
            elif parsed.path == "/api/creators":
                args = parse_qs(parsed.query)
                platform = platform_value(args.get("platform", [""])[0])
                data = self.server.state.get_creators(platform, args.get("refresh", [""])[0] == "1")
                for creator in data.get("creators", []):
                    if creator.get("avatar"):
                        creator["avatarVersion"] = avatar_version(creator)
                        creator["avatar"] = True
                self._reply(data)
            elif parsed.path == "/api/avatar":
                args = parse_qs(parsed.query)
                platform = platform_value(args.get("platform", [""])[0])
                body, mime = self.server.state.creator_avatar(platform, args.get("id", [""])[0])
                self._reply(body, mime=mime, extra_headers={"Cache-Control": "public, max-age=86400"})
            elif parsed.path == "/browser-extension.zip":
                archive = io.BytesIO()
                with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
                    for name in EXTENSION_FILES:
                        bundle.writestr(name, (EXTENSION / name).read_bytes())
                self._reply(archive.getvalue(), mime="application/zip", extra_headers={"Content-Disposition": 'attachment; filename="OnlySnap-browser-helper.zip"'})
            else:
                static_files = {"/": "index.html", "/index.html": "index.html", "/app.css": "app.css", "/app.js": "app.js", "/favicon.svg": "favicon.svg"}
                filename = static_files.get(parsed.path)
                if not filename or not (WEB / filename).is_file():
                    raise APIError("Page not found.", 404, "not_found")
                mime = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml"}[Path(filename).suffix]
                self._reply((WEB / filename).read_bytes(), mime=mime + "; charset=utf-8")
        except Exception as exc:
            self._error(exc)

    def do_POST(self):
        try:
            path = urlsplit(self.path).path
            is_bridge = path.startswith("/api/browser-bridge/")
            self._check_request(post=True, browser_bridge=is_bridge)
            if self.headers.get("Content-Type", "").split(";", 1)[0].strip() != "application/json":
                raise APIError("Use application/json for this request.", 415, "invalid_content_type")
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise APIError("Invalid request length.") from None
            if not 0 < length <= MAX_BODY:
                raise APIError("The request is empty or too large.", 413, "invalid_body")
            self.connection.settimeout(10)
            try:
                body = json.loads(self.rfile.read(length))
            except (ValueError, UnicodeDecodeError):
                raise APIError("The request contains invalid JSON.") from None
            if not isinstance(body, dict):
                raise APIError("The request must be a JSON object.")
            state = self.server.state
            if path in {"/api/trials/reload", "/api/trials/profiles", "/api/trials/check", "/api/trials/claim"}:
                status, data = state.trials_request(path.rsplit("/", 1)[-1], body)
                self._reply(data, status)
                return
            if path == "/api/folders/open":
                if set(body) != {"jobId", "creatorId"}:
                    raise APIError("Choose a creator folder from a download job.")
                self._reply(state.open_download_folder(body.get("jobId"), body.get("creatorId")))
                return
            if is_bridge:
                result = state.browser_bridge.handle(path.removeprefix("/api/browser-bridge/"), body, self.headers.get("Origin"))
                self._reply(result)
                return
            if path == "/api/auth/browser/cancel":
                self._reply(state.browser_bridge.cancel(body.get("requestId")))
                return
            if path == "/api/auth/browser":
                self._reply(state.begin_browser_login(platform_value(body.get("platform"))), 202)
                return
            platform = platform_value(body.get("platform")) if path in {"/api/auth/manual", "/api/auth/auto", "/api/auth/disconnect", "/api/settings", "/api/jobs", "/api/creators/stop", "/api/folders/pick"} else None
            if path == "/api/folders/pick":
                with state.lock:
                    state.assert_idle()
                initial = body.get("initialPath") or paths.directory_info(platform, SITE)["path"]
                try:
                    self._reply(paths.pick_directory(initial))
                except paths.PathError as exc:
                    raise APIError(str(exc), 400, "folder_picker_unavailable") from None
                return
            if path == "/api/creators/stop":
                self._reply(state.stop_creators(platform))
                return
            if path == "/api/jobs/stop":
                self._reply({"job": state.stop_job()})
                return
            if path == "/api/jobs":
                self._reply({"job": state.start_download(platform, body.get("creators"), body.get("forceFullScan", False))}, 202)
                return
            if path == "/api/auth/auto":
                self._reply({"job": state.start_browser_auth(platform, body.get("browser", "auto"), body.get("switchAccount", False))}, 202)
                return
            if path == "/api/tools/install":
                tool = body.get("tool", "missing")
                if not isinstance(tool, str):
                    raise APIError("Choose a valid tool.")
                def install(job, event):
                    try:
                        results = services.install_tools(tool=tool, callback=state.service_callback(job), cancel_event=event)
                        if event.is_set():
                            return
                        pending = [item for item in results if item.get("state") != "ready" or item.get("success") is False]
                        if pending and tool in ("missing", "all") and all(item.get("action") == "unsupported" for item in pending):
                            names = ", ".join(item.get("name") or item["id"] for item in pending)
                            with state.lock:
                                job["manualSetup"] = f"Manual setup still needed for {names}. See Tools & setup."
                            state.append_log(job, job["manualSetup"], "warning")
                        elif pending:
                            raise APIError("Some tools could not be installed. Review the activity log and retry the missing tools.", 500, "install_failed")
                    finally:
                        state.tools(refresh=True)
                self._reply({"job": state.start_job("tools", None, install)}, 202)
                return
            if path == "/api/dependencies/install":
                group = body.get("group", "all")
                if not isinstance(group, str) or group not in {"all", "scraper", "browser"}:
                    raise APIError("Choose all, scraper, or browser dependencies.")
                self._reply({"job": state.start_job("dependencies", None, lambda job, event: state.install_dependencies(job, event, group))}, 202)
                return
            with state.lock:
                state.assert_idle()
                if path == "/api/tools/check":
                    self._reply({"tools": state.tools(refresh=True)})
                elif path == "/api/auth/manual":
                    raw = body.get("raw")
                    if not isinstance(raw, (str, dict)):
                        raise APIError("Paste request headers or an authentication JSON object.")
                    services.save_auth(platform, raw)
                    state.invalidate_creators(platform)
                    self._reply({"auth": state.auth_status(platform)})
                elif path == "/api/auth/disconnect":
                    services.disconnect_auth(platform)
                    state.invalidate_creators(platform)
                    self._reply({"auth": state.auth_status(platform)})
                elif path == "/api/settings":
                    self._reply({"settings": write_settings(platform, body.get("settings"))})
                else:
                    raise APIError("Endpoint not found.", 404, "not_found")
        except Exception as exc:
            self._error(exc)

    def do_OPTIONS(self):
        try:
            if not urlsplit(self.path).path.startswith("/api/browser-bridge/"):
                raise APIError("Cross-origin access is not supported.", 405, "not_allowed")
            self._check_request(browser_bridge=True)
            if self.headers.get("Access-Control-Request-Method") != "POST":
                raise APIError("Only browser helper POST requests are allowed.", 405, "not_allowed")
            requested = {item.strip().lower() for item in self.headers.get("Access-Control-Request-Headers", "").split(",") if item.strip()}
            if not requested.issubset({"content-type"}):
                raise APIError("Unsupported browser helper headers.", 403, "invalid_headers")
            self._reply(b"", 204, extra_headers={"Access-Control-Allow-Methods": "POST", "Access-Control-Allow-Headers": "Content-Type"})
        except Exception as exc:
            self._error(exc)


def create_server(port=8765, state=None):
    return LocalServer(("127.0.0.1", port), state or AppState())


def main(port=8765, open_browser=True):
    state = AppState()
    try:
        try:
            server = create_server(port, state)
        except OSError:
            if port != 8765:
                raise
            server = create_server(0, state)
    except OSError as exc:
        print(f"Could not start OnlySnap on the requested local port: {exc}")
        return 1
    # Prepare the desktop bridge while the dashboard loads, not on a folder click.
    paths.prewarm_folder_opener()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    print(f"OnlySnap {APP_VERSION} is running locally at {url}", flush=True)
    print("Keep this window open. Press Ctrl+C to stop OnlySnap.", flush=True)
    if open_browser:
        try:
            webbrowser.open(url)
        except webbrowser.Error:
            print("Open the local address above in your preferred browser.", flush=True)
    try:
        server.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        pass
    finally:
        state.close()
        server.server_close()
        paths.close_folder_opener()
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="OnlySnap local browser interface")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    raise SystemExit(main(port=args.port, open_browser=not args.no_browser))
