"""Private subprocess adapter for the existing OnlySnap download engines.

The web server never imports the engines or shares their mutable globals. Input
and output are JSON lines on private pipes; credentials stay in the engine's
existing configuration files and are never included in the protocol.
"""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import logging
import os
from pathlib import Path
import re
import signal
import sys
import threading
from urllib.parse import urlsplit

from OnlySnapServices import ServiceError
from OnlySnapPaths import creator_directory_in, checked_creator_folder
from OnlySnapSubscriptions import SubscriptionError, collect_subscriptions

SITE = Path(__file__).resolve().parent
OUTPUT = sys.stdout
OUTPUT_LOCK = threading.Lock()
CANCELLED = threading.Event()
ENGINE = None
MANAGER = None
ERRORS = []
SECRETS = []
WINDOWS_JOB = None
# Large creators return multi-megabyte post pages that routinely take 10-50+
# seconds to generate server-side. These read-only GETs get a longer deadline
# and bounded retries; every other API call keeps the short deadline.
POST_PAGE_TIMEOUT = 90
POST_PAGE_ATTEMPTS = 3
POST_PAGE_RETRY_DELAYS = (2, 6)
POST_PAGE_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
POST_COLLECTION_PATH = re.compile(
    r"/api2/v2/users/[^/]+/posts(?:/(?:photos|videos|archived|streams))?/?$"
)
YOTI_VERIFICATION_MESSAGE = (
    "OnlyFans requires Yoti age verification. Complete verification on OnlyFans, "
    "then check your session again."
)
ONDATO_VERIFICATION_MESSAGE = (
    "OnlyFans is waiting for Ondato identity verification. Open OnlyFans to "
    "complete verification or check its status, then check your session again."
)


def requires_yoti_verification(payload):
    """Recognize the explicit login scenario, not generic profile flags."""
    if not isinstance(payload, dict) or payload.get("action") != "av":
        return False
    details = payload.get("data")
    return isinstance(details, dict) and str(details.get("provider", "")).casefold() == "yoti"


def login_verification_message(payload):
    """Recognize explicit platform scenarios; never infer from HTTP codes."""
    if requires_yoti_verification(payload):
        return YOTI_VERIFICATION_MESSAGE
    if isinstance(payload, dict) and payload.get("action") == "login_requires_iv_wait_iv":
        details = payload.get("data")
        if isinstance(details, dict) and str(details.get("provider", "")).casefold() == "ondato":
            return ONDATO_VERIFICATION_MESSAGE
    return None


class EngineFailure(RuntimeError):
    def __init__(self, message, code="worker_failed"):
        super().__init__(message)
        self.code = code


def own_process_tree():
    """Have Windows close every media-tool child when this worker exits."""
    global WINDOWS_JOB
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD), ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

    class IOCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount", "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BasicLimits), ("IoInfo", IOCounters), ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    job = kernel.CreateJobObjectW(None, None)
    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
    if not job or not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) or not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
        if job:
            kernel.CloseHandle(job)
        raise EngineFailure("Could not initialize safe download process cleanup. Restart OnlySnap and try again.")
    # Keep the non-inherited handle open until process termination.
    WINDOWS_JOB = job


def redact(value):
    text = str(value)
    text = re.sub(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*\x07)", "", text)
    for secret in SECRETS:
        if len(secret) >= 4:
            text = text.replace(secret, "[redacted]")
    text = re.sub(r"https?://[^\s<>\"']+", "[remote URL]", text)
    text = re.sub(r"(?i)(cookie|sess|session_id|x-bc|authorization|x-csrf-signature|license key|decryption key)\s*[:=]\s*[^\r\n]+", r"\1: [redacted]", text)
    text = re.sub(r"\b[0-9a-fA-F]{32}:[0-9a-fA-F]{32}\b", "[redacted]", text)
    return text[:1800]


def emit(event, **fields):
    with OUTPUT_LOCK:
        OUTPUT.write(json.dumps({"event": event, **fields}, ensure_ascii=True) + "\n")
        OUTPUT.flush()


def log(message, level="info"):
    message = redact(message).strip()
    if not message:
        return
    if re.search(r"(?i)critical error|download error|api error|error api|cookies expired|\[X\] Failed after retry|\[Parse Error\]", message):
        level = "error"
    elif re.search(r"(?i)\[X\]|download crash|failed video", message):
        level = "warning"
    if level == "error":
        ERRORS.append(message)
    emit("log", message=message, level=level)


class LogStream(io.TextIOBase):
    """Translate engine prints without letting unstructured output escape."""
    def __init__(self):
        self.local = threading.local()

    @property
    def encoding(self):
        return "utf-8"

    def write(self, text):
        pending = getattr(self.local, "pending", "") + str(text)
        lines = pending.split("\n")
        self.local.pending = lines.pop()[-4000:]
        for line in lines:
            log(line)
        return len(text)

    def flush(self):
        pending = getattr(self.local, "pending", "")
        if pending:
            self.local.pending = ""
            log(pending)


class EngineLogHandler(logging.Handler):
    def emit(self, record):
        if record.levelno >= logging.ERROR:
            message = record.getMessage()
            final_failure = message.startswith(("Media download failed", "No downloadable URL", "Download worker failed"))
            log(message, "error" if final_failure else "warning")


class RequestGuard:
    """Add bounded timeouts and surface API errors swallowed by old engines."""
    def __init__(self, delegate):
        self.delegate = delegate
        self.failure = None

    def __getattr__(self, name):
        return getattr(self.delegate, name)

    def fail(self, message, code):
        self.failure = EngineFailure(message, code)
        # Some legacy engine paths catch Exception and return an empty list.
        # Notify the parent immediately so those paths cannot hide a failure.
        emit("error", code=code, message=message)
        raise self.failure

    @staticmethod
    def _is_post_page(method, parsed):
        # Only read-only post feeds are heavy enough to justify a longer
        # deadline and retries. Login, session and creator-list calls stay fast.
        return (
            method == "get"
            and parsed.hostname in {"onlyfans.com", "www.onlyfans.com"}
            and bool(POST_COLLECTION_PATH.fullmatch(parsed.path))
        )

    @staticmethod
    def _wait_before_retry(seconds):
        if CANCELLED.wait(seconds):
            raise EngineFailure("Stopped by user.", "cancelled")

    def _request(self, method, url, *args, _allow_login_400=False, **kwargs):
        if CANCELLED.is_set():
            raise EngineFailure("Stopped by user.", "cancelled")
        if self.failure:
            raise self.failure
        parsed = urlsplit(str(url))
        is_api = parsed.hostname in {"onlyfans.com", "www.onlyfans.com", "patreon.com", "www.patreon.com"} and parsed.path.startswith("/api")
        post_page = is_api and self._is_post_page(method, parsed)
        # Existing engine calls often supply 30 seconds. Cap that value too,
        # otherwise setdefault would leave the long timeout unchanged.
        if is_api:
            if post_page:
                kwargs["timeout"] = POST_PAGE_TIMEOUT
            else:
                requested_timeout = kwargs.get("timeout")
                kwargs["timeout"] = min(requested_timeout, 20) if isinstance(requested_timeout, (int, float)) and requested_timeout > 0 else 20
        else:
            kwargs.setdefault("timeout", 35)
        attempts = POST_PAGE_ATTEMPTS if post_page else 1
        response = None
        for attempt in range(1, attempts + 1):
            if CANCELLED.is_set():
                raise EngineFailure("Stopped by user.", "cancelled")
            if self.failure:
                raise self.failure
            try:
                response = getattr(self.delegate, method)(url, *args, **kwargs)
            except Exception as exc:
                if not is_api:
                    raise
                error_name = type(exc).__name__.lower()
                timed_out = isinstance(exc, TimeoutError) or "timeout" in error_name
                if post_page and attempt < attempts:
                    reason = "timed out" if timed_out else "was interrupted"
                    log(f"Post page request {reason}. Retrying ({attempt + 1}/{attempts}).", "warning")
                    self._wait_before_retry(POST_PAGE_RETRY_DELAYS[attempt - 1])
                    continue
                if timed_out:
                    self.fail("The platform did not respond in time. Check your connection and retry.", "timeout")
                self.fail("Could not reach the platform. Check your connection and retry.", "network_error")
            if post_page and attempt < attempts and response.status_code in POST_PAGE_RETRY_STATUSES:
                close = getattr(response, "close", None)
                if callable(close):
                    close()
                log(f"The platform temporarily rejected a post page (HTTP {response.status_code}). Retrying ({attempt + 1}/{attempts}).", "warning")
                self._wait_before_retry(POST_PAGE_RETRY_DELAYS[attempt - 1])
                continue
            break
        if is_api:
            try:
                data = response.json()
            except Exception:
                data = None
            error_payload = (data.get("error") or data.get("errors")) if isinstance(data, dict) else None
            # A generic 403 can be a signature or access check, not expired
            # cookies. Require an explicit authentication signal for expiry.
            error_text = json.dumps(error_payload or {}, ensure_ascii=True).lower()
            error_code = str(error_payload.get("code", "")) if isinstance(error_payload, dict) else ""
            wrong_user = (
                response.status_code == 400
                and parsed.hostname in {"onlyfans.com", "www.onlyfans.com"}
                and (error_code == "301" or "wrong user" in error_text)
            )
            expired = response.status_code == 401 or re.search(r"session (?:has )?expired|expired (?:session|cookie)|not authenticated|authentication required|not logged in|invalid session|unauthori[sz]ed|please log ?in", error_text)
            if expired or wrong_user:
                if wrong_user:
                    self.fail("OnlyFans no longer recognizes this session (wrong user). Sign in again and save fresh request headers in Connections, or use Switch account for the intended account.", "auth_expired")
                self.fail("Your session has expired or is no longer accepted. Reconnect your account in Connections.", "auth_expired")
            if parsed.hostname in {"onlyfans.com", "www.onlyfans.com"} and parsed.path == "/api2/v2/issues/login":
                verification_message = login_verification_message(data)
                if verification_message:
                    self.fail(verification_message, "verification_required")
            # The login-scenario endpoint is advisory after /users/me has
            # authenticated the account. A generic rejection is not evidence
            # of an expired session or a verification requirement. Keep the
            # guard usable so the actual subscriptions endpoint decides access.
            if (_allow_login_400 and method == "post" and response.status_code == 400
                    and parsed.hostname in {"onlyfans.com", "www.onlyfans.com"}
                    and parsed.path == "/api2/v2/issues/login"
                    and isinstance(data, dict) and data.get("action") != "av"):
                log("OnlyFans did not provide a login verification scenario (HTTP 400). Checking account access through the requested operation.", "warning")
                return response
            if response.status_code == 403:
                self.fail("The platform denied this request (HTTP 403). Verify your browser access and refresh the saved headers in Connections.", "access_denied")
            if response.status_code >= 400:
                if response.status_code == 400 and parsed.hostname in {"onlyfans.com", "www.onlyfans.com"}:
                    stage = {"/api2/v2/users/me": "account check", "/api2/v2/issues/login": "verification-status check", "/api2/v2/subscriptions/subscribes": "creator list request"}.get(parsed.path, "API request")
                    self.fail(f"OnlyFans rejected the {stage} (HTTP 400). In Connections, use Switch account to sign in to the intended account, or paste fresh request headers.", "request_rejected")
                self.fail(f"The platform rejected this request (HTTP {response.status_code}). Try again later.", "request_rejected")
            if data is None:
                self.fail("The platform returned an invalid API response. Try again later.", "invalid_response")
            if isinstance(data, dict) and (data.get("error") or data.get("errors")):
                self.fail("The platform rejected this request. Verify your browser access and saved headers.", "request_rejected")
        return response

    def get(self, url, *args, **kwargs):
        return self._request("get", url, *args, **kwargs)

    def post(self, url, *args, **kwargs):
        return self._request("post", url, *args, **kwargs)

    def probe_onlyfans_login(self, url, **kwargs):
        return self._request("post", url, _allow_login_400=True, **kwargs)


def stop(*_):
    CANCELLED.set()
    if ENGINE is not None:
        ENGINE._global_stop = True
        if hasattr(ENGINE, "log_manager"):
            ENGINE.log_manager.stop_requested = True
    if MANAGER is not None:
        MANAGER.stop_requested = True


def listen_for_stop():
    for line in sys.stdin:
        try:
            if json.loads(line).get("command") == "stop":
                stop()
                return
        except (ValueError, AttributeError):
            continue


def progress(current, total, message):
    emit("progress", current=max(0, int(current)), total=max(0, int(total)), message=redact(message))


def validate_onlyfans_session(engine):
    me = engine.api_request("/users/me")
    if not isinstance(me, dict):
        raise EngineFailure("OnlyFans returned an invalid account response. Try again later.", "invalid_response")
    if not str(me.get("id") or "").isdigit() or int(me["id"]) <= 0 or me.get("isAuth") is False:
        raise EngineFailure("Your OnlyFans session is no longer logged in. Reconnect your account in Connections.", "auth_expired")
    expected_id = str(getattr(engine, "API_HEADER", {}).get("user-id") or "")
    if expected_id and str(me["id"]) != expected_id:
        raise EngineFailure("The saved headers and signed-in OnlyFans account do not match. Use Switch account in Connections or paste one complete request from the intended account.", "auth_mismatch")
    # /users/me may report isAuth=true and ageVerificationRequired=false while
    # the separate login scenario requires Yoti. Mirror the site's empty JSON
    # check; do not start verification or follow a provider/session URL.
    endpoint = "/issues/login"
    probe = engine.requests.probe_onlyfans_login if isinstance(engine.requests, RequestGuard) else engine.requests.post
    response = probe(
        engine.URL + engine.API_URL + endpoint,
        headers=engine.build_signed_headers(endpoint, {}),
        json={},
        timeout=20,
    )
    # RequestGuard normally raises first. Keep this check for callers using
    # the validator with an unwrapped request adapter as well.
    verification_message = login_verification_message(response.json())
    if verification_message:
        raise EngineFailure(verification_message, "verification_required")
    emit("auth", status="valid")


def load_engine(platform):
    global ENGINE
    module_name = {"onlyfans": "OnlyFans", "patreon": "Patreon"}[platform]
    # Register session values only as redactions, never as event fields.
    auth_path = SITE / "Configs" / module_name / "Auth.json"
    with auth_path.open(encoding="utf-8") as source:
        auth = json.load(source)
    for key, value in auth.items():
        if isinstance(value, str) and key.lower() not in {"user-agent", "user-id"}:
            SECRETS.append(value)
            if "cookie" in key.lower():
                SECRETS.extend(part.partition("=")[2].strip() for part in value.split(";"))
    ENGINE = importlib.import_module(module_name)
    return ENGINE


def setup_engine(platform, engine=None):
    global ENGINE
    ENGINE = engine if engine is not None else load_engine(platform)
    ENGINE.DEBUG_MODE = False
    ENGINE.ENABLE_LOG_FILE = False
    root_logger = logging.getLogger()
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)
        handler.close()
    root_logger.addHandler(EngineLogHandler())
    root_logger.setLevel(logging.ERROR)
    ENGINE.requests = RequestGuard(ENGINE.requests)
    # Both engines use one shared tool directory in web mode.
    try:
        from OnlySnapServices import tool_status
        tools = {item["id"]: item for item in tool_status()}
        for key, attr in (("ffmpeg", "FFMPEG_EXE"), ("N_m3u8DL-RE", "DOWNLOADER_EXE"), ("mp4decrypt", "MP4DECRYPT_EXE")):
            if tools.get(key, {}).get("path"):
                setattr(ENGINE, attr, tools[key]["path"])
    except ImportError:
        pass
    ENGINE.DMR_DIR = str(SITE.parent / "dmr")
    Path(ENGINE.DMR_DIR).mkdir(exist_ok=True)
    if platform == "onlyfans":
        ENGINE.API_HEADER = ENGINE.create_auth()
        ENGINE.dynamic_rules = ENGINE.load_dynamic_rules()
        # Validate explicitly: discovery must not report empty on expired auth.
        validate_onlyfans_session(ENGINE)
        if hasattr(ENGINE, "check_and_clear_cache_if_user_id_changed"):
            ENGINE.check_and_clear_cache_if_user_id_changed()
    else:
        ENGINE.log_manager.callback = log
        ENGINE.log_manager.progress_callback = progress
    return ENGINE


def safe_component(value, fallback):
    value = re.sub(r"[^\w. -]", "_", str(value or ""), flags=re.UNICODE).strip(" .")
    return value[:120] or fallback


def onlyfans_creators(engine):
    def fetch(params):
        return engine.api_request("/subscriptions/subscribes", getparams=params)

    try:
        collected = collect_subscriptions(fetch, CANCELLED.is_set)
        engine.save_to_cache(collected)
    except SubscriptionError as exc:
        raise EngineFailure(str(exc), exc.code) from None
    return collected


def creators_for(platform, engine):
    raw = onlyfans_creators(engine) if platform == "onlyfans" else engine.get_memberships()
    if not isinstance(raw, list):
        raise EngineFailure("Unexpected creator list returned by the platform.")
    result = []
    for item in raw:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        identifier = str(item["id"])
        username = str(item.get("username") or item.get("vanity") or identifier)
        thumbs = item.get("avatarThumbs")
        thumbs = thumbs if isinstance(thumbs, dict) else {}
        avatar = thumbs.get("c144") or thumbs.get("c50") or item.get("avatar") or ""
        if not isinstance(avatar, str) or not avatar.startswith("https://"):
            avatar = ""
        result.append({"id": identifier, "username": username, "name": str(item.get("name") or username), "avatar": avatar, "type": str(item.get("type") or item.get("tier") or "Member"), "totalPosts": int(item.get("total_posts") or 0), "tierKey": str(item.get("tier_key") or item.get("tier") or "")})
    if ERRORS:
        raise EngineFailure(ERRORS[-1])
    return result


def download(platform, engine, creators, download_root=None, force_full_scan=False):
    global MANAGER
    # Freeze the destination for this job. CLI/settings changes in another
    # process cannot move later files or change the folder shown in history.
    root = Path(download_root or engine.download_root()).resolve()
    engine.download_directory = lambda *_args, **_kwargs: root
    engine.creator_directory = lambda _platform, creator, *_args, **_kwargs: creator_directory_in(root, creator)
    original_profile_directory = engine.profile_directory
    for index, creator in enumerate(creators):
        if CANCELLED.is_set():
            break
        last_folder = None

        def record_profile_directory(*args, **kwargs):
            nonlocal last_folder
            folder = checked_creator_folder(root, original_profile_directory(*args, **kwargs), require_exists=False)
            if str(folder) != last_folder:
                last_folder = str(folder)
                emit("folder", creatorId=str(creator["id"]), name=str(creator["name"]), path=str(folder))
            return str(folder)

        engine.profile_directory = record_profile_directory
        emit("creator", index=index, total=len(creators), creator={key: creator.get(key, "") for key in ("id", "username", "name")})
        log(f"Starting {creator['name']} ({index + 1}/{len(creators)}).")
        errors_before = len(ERRORS)
        if platform == "onlyfans":
            MANAGER = engine.DownloadManager(log)
            if force_full_scan is True:
                MANAGER.force_full_scan = True
            # The manager catches its own exceptions. Captured error logs below
            # convert those failures into a failed job instead of false success.
            MANAGER.run_mass_download(creator["username"], progress)
        else:
            seen = set()
            vanity = safe_component(creator["username"], creator["id"])
            engine.download_collections(creator["id"], vanity, creator.get("type", "Member"), creator.get("tierKey"), seen)
            if not CANCELLED.is_set():
                engine.download_creator_feed(creator["id"], vanity, creator.get("totalPosts", 0), creator.get("type", "Member"), creator.get("tierKey"), seen)
        if CANCELLED.is_set():
            break
        if platform == "onlyfans" and getattr(MANAGER, "failure_summary", ""):
            raise EngineFailure(MANAGER.failure_summary)
        if len(ERRORS) > errors_before:
            raise EngineFailure("One or more items could not be downloaded. Review the activity log and retry.")
        if not CANCELLED.is_set():
            emit("creator_done", current=index + 1, total=len(creators))
    if CANCELLED.is_set():
        emit("result", status="cancelled")
    else:
        emit("result", status="completed")


def capture_auth(payload):
    """Browser login has its own process lifetime, independent of the engines."""
    from OnlySnapServices import capture_browser_auth
    def callback(entry):
        log(entry.get("message", "Waiting for browser login…"), entry.get("level", "info"))
        emit("progress", current=0, total=0, message=redact(entry.get("message", "Waiting for browser login…")))
    capture_browser_auth(payload["platform"], browser=payload.get("browser", "auto"), callback=callback, cancel_event=CANCELLED, switch_account=payload.get("switchAccount", False))
    emit("result", status="cancelled" if CANCELLED.is_set() else "completed")


def main():
    os.chdir(SITE)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        own_process_tree()
        payload = json.loads(sys.stdin.readline())
        stream = LogStream()
        with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            if payload["action"] == "auth":
                threading.Thread(target=listen_for_stop, daemon=True).start()
                capture_auth(payload)
            else:
                # Native dependency initialization (notably NumPy through
                # pywidevine on Windows) can deadlock against a concurrent
                # blocking stdin reader. Complete imports before starting
                # that reader. The parent's timeout/cancel monitor still
                # terminates the process if an import itself stalls.
                engine = load_engine(payload["platform"])
                threading.Thread(target=listen_for_stop, daemon=True).start()
                engine = setup_engine(payload["platform"], engine=engine)
                if payload["action"] == "creators":
                    emit("result", status="completed", creators=creators_for(payload["platform"], engine))
                elif payload["action"] == "download":
                    download(payload["platform"], engine, payload["creators"], payload.get("downloadRoot"),
                             force_full_scan=payload.get("forceFullScan", False))
                else:
                    raise EngineFailure("Unsupported worker action.")
        return 0
    except ModuleNotFoundError:
        emit("error", code="dependencies_required", message="A scraper dependency is missing. Install the dependencies from Tools and try again.")
    except FileNotFoundError:
        emit("error", code="configuration_required", message="A required configuration or tool is missing. Check Connections and Tools.")
    except Exception as exc:
        message = str(exc) if isinstance(exc, (EngineFailure, ServiceError)) else f"{type(exc).__name__}: the operation failed. Check your session and settings."
        emit("error", code=getattr(exc, "code", "worker_failed"), message=redact(message))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
