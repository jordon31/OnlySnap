"""One private, prewarmed Windows folder helper over inherited JSON-line pipes."""
from __future__ import annotations

import base64
import contextlib
import json
import os
from pathlib import Path
import queue
import secrets
import subprocess
import threading
import time


class FolderBridgeError(RuntimeError):
    pass


class FolderBridge:
    def __init__(self, helper=None, timeout=12, process_factory=None):
        self.helper = Path(helper or Path(__file__).with_name("OnlySnapFolder.ps1"))
        self.timeout = timeout
        self.process_factory = process_factory or subprocess.Popen
        self._requests = threading.Lock()
        self._state = threading.Lock()
        self._process = None
        self._responses = None
        self._closed = False
        self._warming = None
        self._request_active = False

    def prewarm(self):
        """Compile and initialize in the background, without opening any folder."""
        with self._state:
            if self._closed:
                return None
            if self._warming is not None and self._warming.is_alive():
                return self._warming

            def prepare():
                try:
                    with self._requests:
                        self._ensure_process(time.monotonic() + self.timeout)
                except FolderBridgeError:
                    # A user click can retry startup. Opening is never replayed.
                    pass

            self._warming = threading.Thread(target=prepare, daemon=True, name="onlysnap-folder-prewarm")
            self._warming.start()
            return self._warming

    @staticmethod
    def _read_output(process, responses):
        try:
            while True:
                line = process.stdout.readline(65537)
                if not line:
                    break
                if len(line) > 65536 or not line.endswith("\n"):
                    responses.put(FolderBridgeError("The folder helper returned an invalid response."))
                    return
                responses.put(line)
        except (OSError, ValueError, UnicodeError):
            pass
        finally:
            responses.put(None)

    @staticmethod
    def _message(responses, deadline):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise FolderBridgeError("Opening the folder timed out. Try again.")
        try:
            response = responses.get(timeout=remaining)
        except queue.Empty:
            raise FolderBridgeError("Opening the folder timed out. Try again.") from None
        if response is None:
            raise FolderBridgeError("The folder helper stopped before confirming the folder. Try again.")
        if isinstance(response, FolderBridgeError):
            raise response
        try:
            details = json.loads(response)
        except (ValueError, TypeError):
            raise FolderBridgeError("The folder helper returned an invalid response. Try again.") from None
        if not isinstance(details, dict):
            raise FolderBridgeError("The folder helper returned an invalid response. Try again.")
        return details

    def _ensure_process(self, deadline):
        with self._state:
            if self._closed:
                raise FolderBridgeError("The folder helper is shutting down.")
            process, responses = self._process, self._responses
        if process is not None and process.poll() is None:
            return process, responses
        if process is not None:
            self._discard(process)
        loader = "& ([scriptblock]::Create([System.IO.File]::ReadAllText($env:ONLYSNAP_FOLDER_HELPER))) -Server"
        options = {
            "env": dict(os.environ, ONLYSNAP_FOLDER_HELPER=str(self.helper)),
            "stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL,
            "text": True, "encoding": "utf-8", "errors": "strict", "bufsize": 1,
            "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
        }
        try:
            with self._state:
                if self._closed:
                    raise FolderBridgeError("The folder helper is shutting down.")
                process = self.process_factory(["powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-EncodedCommand", base64.b64encode(loader.encode("utf-16le")).decode("ascii")], **options)
                responses = queue.Queue()
                self._process, self._responses = process, responses
            threading.Thread(target=self._read_output, args=(process, responses), daemon=True, name="onlysnap-folder-responses").start()
            ready = self._message(responses, deadline)
            if ready.get("event") != "ready" or type(ready.get("protocol")) is not int or ready["protocol"] != 1:
                raise FolderBridgeError("The folder helper could not initialize. Try again.")
            return process, responses
        except (OSError, FolderBridgeError) as exc:
            if process is not None:
                self._discard(process)
            if isinstance(exc, FolderBridgeError):
                raise
            raise FolderBridgeError("Could not start the folder helper. Open the displayed path manually and try again.") from None

    @contextlib.contextmanager
    def _request_slot(self):
        deadline = time.monotonic() + self.timeout
        with self._state:
            if self._request_active:
                raise FolderBridgeError("Another folder is opening. Wait for it to finish, then try again.")
            self._request_active = True
        try:
            # Waiting for startup is allowed, but clicks never accumulate in
            # a queue that could steal focus long after they were requested.
            if not self._requests.acquire(timeout=max(0, deadline - time.monotonic())):
                raise FolderBridgeError("The folder helper is still starting. Try again.")
            try:
                yield deadline
            finally:
                self._requests.release()
        finally:
            with self._state:
                self._request_active = False

    def _request(self, action, folder=None):
        with self._request_slot() as deadline:
            process, responses = self._ensure_process(deadline)
            identifier = secrets.token_hex(8)
            payload = {"id": identifier, "action": action}
            if folder is not None:
                payload["folder"] = str(folder)
            try:
                process.stdin.write(json.dumps(payload, ensure_ascii=True) + "\n")
                process.stdin.flush()
                details = self._message(responses, deadline)
                if details.get("id") != identifier or type(details.get("opened")) is not bool or type(details.get("foreground")) is not bool:
                    raise FolderBridgeError("The folder helper returned an invalid result. Try again.")
                if action == "ping" and details.get("pong") is not True:
                    raise FolderBridgeError("The folder helper did not confirm it is ready. Try again.")
                if details["foreground"] and not details["opened"]:
                    raise FolderBridgeError("The folder helper returned an invalid result. Try again.")
                if action == "open" and not details["opened"] and not isinstance(details.get("error"), str):
                    raise FolderBridgeError("The folder helper returned an invalid result. Try again.")
                return details
            except (OSError, ValueError, FolderBridgeError) as exc:
                # Never retry an open: it might already have opened a window.
                # Killing this owned helper prevents a delayed focus attempt.
                self._discard(process)
                if isinstance(exc, FolderBridgeError):
                    raise
                raise FolderBridgeError("The folder helper stopped before confirming the folder. Try again.") from None

    def open(self, folder):
        return self._request("open", folder)

    def ping(self):
        return self._request("ping")

    def _discard(self, process):
        with self._state:
            if self._process is process:
                self._process, self._responses = None, None
        try:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=1)
        except (OSError, subprocess.SubprocessError):
            pass
        for stream in (process.stdin, process.stdout):
            try:
                if stream is not None:
                    stream.close()
            except (OSError, ValueError):
                pass

    def close(self):
        with self._state:
            self._closed = True
            process = self._process
        if process is not None:
            self._discard(process)
