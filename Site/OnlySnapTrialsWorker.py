"""Private, persistent adapter for the existing OnlyFans Free Trials backend."""
from __future__ import annotations

import base64
import contextlib
from concurrent.futures import ThreadPoolExecutor
import importlib
import io
import json
import logging
import os
from pathlib import Path
import re
import sys
import threading
import time

from OnlyFansTrialsWeb import FreeTrialsWebBackend

OUTPUT = sys.stdout
OUTPUT_LOCK = threading.Lock()
CALLBACKS = {
    "load_urls": "trial_load_urls", "load_cache": "trial_load_cache",
    "load_metadata": "trial_load_scraped_metadata", "save_cache": "trial_save_cache",
    "parse_url": "trial_parse_url", "get_profile": "trial_get_profile",
    "check_url": "trial_check_url", "claim_url": "trial_claim_url",
    "is_definitive_invalid": "trial_response_is_definitive_invalid",
    "classify_400": "trial_classify_400", "format_400_message": "trial_inconclusive_400_message",
    "record_from_check": "trial_record_from_check", "remove_url": "trial_remove_url",
    "delete_cached_url": "trial_delete_cached_url", "fetch_avatar": "trial_fetch_avatar_bytes",
}


def emit(payload):
    with OUTPUT_LOCK:
        OUTPUT.write(json.dumps(payload, ensure_ascii=True) + "\n")
        OUTPUT.flush()


class TrialsSession:
    """Keep catalog state and single-use confirmations in this isolated process."""
    def __init__(self, backend, prepare_network=lambda: None, load_subscriptions=lambda: None):
        self.backend = backend
        self.prepare_network = prepare_network
        self.load_subscriptions = load_subscriptions
        self.subscriptions_key = None
        self.subscriptions_cache_revision = None
        self.lock = threading.Lock()
        self.checked = {}

    def sync_subscriptions(self, subscriptions, cache_revision):
        cache_changed = cache_revision != self.subscriptions_cache_revision
        self.subscriptions_cache_revision = cache_revision
        if subscriptions is None:
            # Discovery sends no snapshot while refreshing. Keep the last one
            # unless the on-disk cache actually changed.
            if not cache_changed:
                return
            subscriptions = self.load_subscriptions()
            if subscriptions is None:
                return
        key = json.dumps(subscriptions, sort_keys=True)
        if key != self.subscriptions_key:
            self.backend.update_subscriptions(subscriptions, reload_catalog=False)
            self.subscriptions_key = key

    def handle(self, action, body):
        if action == "catalog":
            return 200, self.backend.catalog(search=body.get("search", ""), page=body.get("page", 1))
        if action == "reload":
            with self.lock:
                self.checked.clear()
            return 200, {"ok": True, **self.backend.reload()}
        if action == "avatar":
            mime, image = self.backend.avatar(body["username"])
            if not image:
                return 404, {"ok": False, "message": "No avatar"}
            return 200, {"mime": mime, "image": base64.b64encode(image).decode("ascii")}
        if action == "profiles":
            self.prepare_network()
            return 200, {"ok": True, **self.backend.hydrate_profiles(body["usernames"])}
        if action == "check":
            self.prepare_network()
            code = body["code"]
            with self.lock:
                self.checked.pop(code, None)
            status, payload = self.backend.check_trial(code)
            if status == 200 and payload.get("ok"):
                with self.lock:
                    self.checked[code] = time.monotonic() + 300
            return status, payload
        if action == "claim":
            code = body["code"]
            with self.lock:
                allowed_until = self.checked.pop(code, 0)
            if allowed_until <= time.monotonic():
                return 409, {"ok": False, "error": "trial_check_required", "message": "Check this trial again before subscribing."}
            self.prepare_network()
            status, payload = self.backend.claim_trial(code)
            if status == 502 and payload.get("upstreamStatus") == 0:
                # The legacy callback catches network exceptions after sending
                # a claim. Its delivery is uncertain even though IPC succeeded.
                return 502, {"ok": False, "upstreamStatus": 0, "error": "claim_unconfirmed",
                             "message": "The subscription result could not be confirmed. Check your OnlyFans subscriptions before trying again."}
            return status, payload
        return 400, {"ok": False, "message": "Unknown Free Trials action."}


def subscriptions_revision(engine):
    """Track only the file chosen by this worker's active account."""
    try:
        stat = Path(engine.CACHE_FILE).stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def make_session(engine, subscriptions=None):
    # Creating auth headers reads local configuration only. Catalog startup
    # must never fetch subscriptions, validate trials or claim anything.
    try:
        engine.API_HEADER = engine.create_auth()
    except Exception:
        engine.API_HEADER = {}
    engine.check_and_clear_cache_if_user_id_changed()
    callbacks = {key: getattr(engine, function) for key, function in CALLBACKS.items()}
    backend = FreeTrialsWebBackend(callbacks, subscriptions=subscriptions if subscriptions is not None else engine.load_from_cache() or [])
    prepared = False
    prepare_lock = threading.Lock()

    def prepare_network():
        nonlocal prepared
        with prepare_lock:
            if not prepared:
                engine.API_HEADER = engine.create_auth()
                engine.dynamic_rules = engine.load_dynamic_rules()
                prepared = True

    return TrialsSession(backend, prepare_network, engine.load_from_cache)


def safe_payload(value, secrets):
    if isinstance(value, dict):
        return {key: safe_payload(item, secrets) for key, item in value.items()
                if str(key).lower() not in {"cookie", "cookies", "authorization", "sess", "session_id", "x-bc", "headers"}}
    if isinstance(value, list):
        return [safe_payload(item, secrets) for item in value]
    if isinstance(value, str):
        for secret in secrets:
            if len(secret) >= 4:
                value = value.replace(secret, "[redacted]")
        return re.sub(r"(?i)(cookie|sess|session_id|authorization|x-bc)\s*[:=]\s*[^\r\n]+", r"\1: [redacted]", value)
    return value


def main():
    # No concurrent stdin reader is started until native engine imports finish.
    # This avoids the known NumPy/Windows import deadlock in legacy dependencies.
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            initial = json.loads(sys.stdin.readline())
            engine = importlib.import_module("OnlyFans")
            engine.DEBUG_MODE = False
            engine.ENABLE_LOG_FILE = False
            logging.disable(logging.CRITICAL)
            session = make_session(engine, initial.get("subscriptions"))
            try:
                auth = json.loads((Path(__file__).parent / "Configs" / "OnlyFans" / "Auth.json").read_text(encoding="utf-8"))
                secrets = [str(value) for key, value in auth.items() if key.lower() not in {"user-agent", "user-id"} and isinstance(value, str)]
            except (OSError, ValueError, AttributeError):
                secrets = []
        except ModuleNotFoundError:
            emit({"event": "error", "code": "dependencies_required", "message": "Install scraper dependencies in Tools before opening Free Trials."})
            return 1
        except FileNotFoundError:
            emit({"event": "error", "code": "trial_links_required", "message": "Choose your trial links TXT file in Preferences, then reload Free Trials."})
            return 1
        except Exception:
            emit({"event": "error", "code": "trials_unavailable", "message": "Free Trials could not load its local catalog. Check the trial links file in Preferences."})
            return 1
        emit({"event": "ready", "protocol": 1})

        def serve(request):
            try:
                status, payload = session.handle(request["action"], request.get("body") or {})
                # Image content is encoded binary, never an upstream response.
                if request["action"] != "avatar":
                    payload = safe_payload(payload, secrets)
                emit({"id": request["id"], "status": status, "payload": payload})
            except FileNotFoundError:
                emit({"id": request["id"], "status": 404, "payload": {"ok": False, "error": "trial_links_required", "message": "Choose your trial links TXT file in Preferences, then reload Free Trials."}})
            except Exception:
                emit({"id": request["id"], "status": 502, "payload": {"ok": False, "message": "The Free Trials request failed. Check your saved session and try again."}})

        with ThreadPoolExecutor(max_workers=8) as avatars, ThreadPoolExecutor(max_workers=4) as actions:
            for line in sys.stdin:
                try:
                    request = json.loads(line)
                    if not isinstance(request, dict) or not isinstance(request.get("id"), str):
                        continue
                    session.sync_subscriptions(request.get("subscriptions"), subscriptions_revision(engine))
                    if request.get("action") in {"catalog", "reload"}:
                        serve(request)
                    else:
                        (avatars if request.get("action") == "avatar" else actions).submit(serve, request)
                except (ValueError, TypeError):
                    continue
    return 0


if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parent)
    raise SystemExit(main())
