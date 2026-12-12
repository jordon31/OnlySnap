"""Lazy, multiplexed private-process transport for the Free Trials catalog."""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time


class TrialsError(RuntimeError):
    def __init__(self, message, status=502, code="trials_unavailable"):
        super().__init__(message)
        self.status, self.code = status, code


class TrialsBridge:
    def __init__(self, site=None, timeout=70, process_factory=None):
        self.site = Path(site or Path(__file__).parent)
        self.timeout = timeout
        self.process_factory = process_factory or subprocess.Popen
        self._lock = threading.RLock()
        self._startup = threading.Lock()
        self._write = threading.Lock()
        self._worker = None
        self._closed = False

    @staticmethod
    def _stamp(path):
        try:
            stat = path.stat()
            return stat.st_mtime_ns, stat.st_size
        except OSError:
            return None

    def revision(self):
        try:
            settings = json.loads((self.site / "Configs" / "OnlyFans" / "Config.json").read_text(encoding="utf-8")).get("settings", {})
            links_file = settings.get("trial_links_file", "")
        except (OSError, ValueError, AttributeError):
            links_file = ""
        return (self._stamp(self.site / "Configs" / "OnlyFans" / "Auth.json"), links_file,
                os.environ.get("ONLYSNAP_TRIAL_LINKS_FILE", ""))

    def _reader(self, worker):
        try:
            while True:
                line = worker["process"].stdout.readline(12 * 1024 * 1024 + 1)
                if not line:
                    break
                if len(line) > 12 * 1024 * 1024 or not line.endswith("\n"):
                    raise ValueError
                item = json.loads(line)
                if not isinstance(item, dict):
                    raise ValueError
                with self._lock:
                    if item.get("event") == "ready" and item.get("protocol") == 1:
                        worker["ready"].set()
                    elif item.get("event") == "error":
                        code = item.get("code")
                        messages = {
                            "dependencies_required": "Install scraper dependencies in Tools before opening Free Trials.",
                            "trial_links_required": "Choose your trial links TXT file in Preferences, then reload Free Trials.",
                        }
                        worker["error"] = TrialsError(messages.get(code, "Free Trials could not load its local catalog. Check the trial links file in Preferences."), 409, code if code in messages else "trials_unavailable")
                        worker["ready"].set()
                    elif isinstance(item.get("id"), str) and item["id"] in worker["pending"]:
                        pending = worker["pending"][item["id"]]
                        if type(item.get("status")) is not int or not 200 <= item["status"] < 600 or not isinstance(item.get("payload"), dict):
                            raise ValueError
                        pending["result"] = item["status"], item["payload"]
                        pending["event"].set()
                    else:
                        raise ValueError
        except (OSError, ValueError, UnicodeError):
            pass
        finally:
            self._stop(worker, TrialsError("The Free Trials worker stopped before completing the request. Reload the catalog and try again."))

    def _fail(self, worker, error):
        with self._lock:
            worker["error"] = worker.get("error") or error
            worker["ready"].set()
            for pending in worker["pending"].values():
                if pending.get("result") is None:
                    pending["error"] = worker["error"]
                    pending["event"].set()

    def _stop(self, worker, error=None):
        if worker is None:
            return
        self._fail(worker, error or TrialsError("The saved session or trial settings changed. Reload Free Trials and check the trial again.", 409, "trials_reloaded"))
        with self._lock:
            if self._worker is worker:
                self._worker = None
        process = worker["process"]
        try:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=2)
        except (OSError, subprocess.SubprocessError):
            pass
        for stream in (process.stdin, process.stdout):
            try:
                stream.close()
            except (OSError, ValueError):
                pass

    def _ensure_worker(self, subscriptions, deadline):
        revision = self.revision()
        if not self._startup.acquire(timeout=max(0, deadline - time.monotonic())):
            raise TrialsError("Free Trials is still starting. Try again.", 504, "timeout")
        try:
            with self._lock:
                if self._closed:
                    raise TrialsError("OnlySnap is shutting down.", 503, "shutting_down")
                worker = self._worker
            if worker and (worker["revision"] != revision or worker.get("error") or worker["process"].poll() is not None):
                self._stop(worker)
                worker = None
            if worker is None:
                options = {"cwd": str(self.site), "stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL,
                           "text": True, "encoding": "utf-8", "errors": "strict", "bufsize": 1}
                if os.name == "nt":
                    options["creationflags"] = subprocess.CREATE_NO_WINDOW
                else:
                    options["start_new_session"] = True
                with self._lock:
                    if self._closed:
                        raise TrialsError("OnlySnap is shutting down.", 503, "shutting_down")
                    process = self.process_factory([sys.executable, "-u", str(Path(__file__).with_name("OnlySnapTrialsWorker.py"))], **options)
                    worker = {"process": process, "revision": revision, "ready": threading.Event(), "pending": {}, "error": None}
                    self._worker = worker
                threading.Thread(target=self._reader, args=(worker,), daemon=True, name="onlysnap-trial-responses").start()
                process.stdin.write(json.dumps({"subscriptions": subscriptions}) + "\n")
                process.stdin.flush()
            if not worker["ready"].wait(max(0, deadline - time.monotonic())):
                self._stop(worker)
                raise TrialsError("Free Trials took too long to start. Check the trial links file and retry.", 504, "timeout")
            if worker.get("error"):
                error = worker["error"]
                self._stop(worker)
                raise error
            return worker
        except OSError:
            if worker is not None:
                self._stop(worker)
            raise TrialsError("Could not start Free Trials. Check the local Python installation and try again.") from None
        finally:
            self._startup.release()

    def request(self, action, body, subscriptions=None):
        deadline = time.monotonic() + self.timeout
        worker = self._ensure_worker(subscriptions, deadline)
        identifier = secrets.token_hex(8)
        pending = {"event": threading.Event(), "result": None, "error": None}
        with self._lock:
            if len(worker["pending"]) >= 64:
                raise TrialsError("Free Trials is busy. Wait a moment and try again.", 429, "busy")
            if worker.get("error"):
                raise worker["error"]
            worker["pending"][identifier] = pending
        try:
            with self._write:
                # The worker tracks the catalog file for its own account.
                worker["process"].stdin.write(json.dumps({"id": identifier, "action": action, "body": body,
                    "subscriptions": subscriptions}, ensure_ascii=True) + "\n")
                worker["process"].stdin.flush()
            if not pending["event"].wait(max(0, deadline - time.monotonic())):
                self._stop(worker, TrialsError("The Free Trials request timed out. Try again.", 504, "timeout"))
            if pending["error"]:
                if action == "claim":
                    raise TrialsError("The subscription result could not be confirmed. Check your OnlyFans account before trying again.", 504, "claim_unconfirmed")
                raise pending["error"]
            if pending["result"] is None:
                raise TrialsError("The Free Trials request did not complete.")
            return pending["result"]
        except (OSError, ValueError):
            self._stop(worker)
            if action == "claim":
                raise TrialsError("The subscription result could not be confirmed. Check your OnlyFans account before trying again.", 504, "claim_unconfirmed") from None
            raise TrialsError("The Free Trials worker disconnected. Reload the catalog and try again.") from None
        finally:
            with self._lock:
                worker["pending"].pop(identifier, None)

    def close(self):
        with self._lock:
            self._closed = True
            worker = self._worker
        self._stop(worker, TrialsError("OnlySnap is shutting down.", 503, "shutting_down"))
