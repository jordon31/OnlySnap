"""Local bookkeeping for a single creator sync. No remote requests or session data."""

from contextvars import ContextVar
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import tempfile
import threading


POST_GROUPS = ("photos", "videos", "archived", "streams")


class ScanStopped(Exception):
    """A user cancellation, distinct from a failed or incomplete catalog."""


@dataclass(frozen=True)
class SyncRun:
    """Settings and destination shared only by this sync and its worker threads."""

    config: dict
    creator: str
    folder: str

    @property
    def workers(self):
        value = self.config["settings"].get("thread_workers_count")
        return value if type(value) is int and 1 <= value <= 20 else 5


# The UI stays outside the worker context and can save settings for the next run.
active_run = ContextVar("onlysnap_active_run", default=None)


def valid_posts(posts):
    return isinstance(posts, list) and all(
        isinstance(post, dict) and isinstance(post.get("media", []), list)
        and all(isinstance(item, dict) for item in post.get("media", []))
        for post in posts
    )


def read_catalog(path):
    try:
        with open(path, encoding="utf-8") as source:
            data = json.load(source)
        if isinstance(data, dict):
            return data
    except FileNotFoundError:
        return {}
    except ValueError:
        pass
    logging.warning("Invalid local post catalog. Rebuilding it from the next complete scan.")
    return {}


def write_catalog(path, data, *, indent=None, cancelled=None):
    """Keep the last complete JSON file if a scan or a write is interrupted."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    target = tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8",
                                         suffix=".tmp", delete=False)
    try:
        with target:
            json.dump(data, target, ensure_ascii=False, indent=indent,
                      separators=(",", ":") if indent is None else None)
            if indent is not None:
                target.write("\n")
        if cancelled is not None and cancelled():
            raise ScanStopped()
        os.replace(target.name, path)
    finally:
        Path(target.name).unlink(missing_ok=True)


def completed_file(path):
    try:
        return os.path.isfile(path) and os.path.getsize(path) > 0
    except OSError:
        return False


class SyncReport:
    """Only the manager thread records outcomes, also for completed futures."""

    def __init__(self):
        self.existing = self.downloaded = self.failed = self.protected_failed = 0
        self.unread_highlights = 0

    def record(self, outcome, protected=False):
        if outcome is True:
            self.downloaded += 1
        elif outcome is False:
            self.existing += 1
        else:
            self.failed += 1
            if protected:
                self.protected_failed += 1

    @property
    def present(self):
        return self.existing + self.downloaded

    @property
    def failure_summary(self):
        if not self.failed and not self.unread_highlights:
            return ""
        extra = f" {self.unread_highlights} highlight collections unavailable." if self.unread_highlights else ""
        return (f"Sync incomplete. {self.existing} already present, {self.downloaded} new, "
                f"{self.failed} failed ({self.protected_failed} DRM).{extra} See the activity log.")


class MediaFailure(threading.local):
    """Allow only fixed categories and numeric HTTP statuses into the activity log."""

    reason = "unknown"
    refused = False

    def set(self, category, status=None):
        self.reason = category if category in {
            "media_unavailable", "service_unreachable", "service_error",
            "access_denied", "invalid_response", "no_output", "local_error", "upstream_refused",
            "rate_limited",
        } else "unknown"
        self.refused = self.reason in {"access_denied", "rate_limited", "upstream_refused"}
        if type(status) is int and 100 <= status <= 599:
            self.reason += f" http={status}"
            self.refused |= status in (401, 403, 429)

    def service_response(self, response):
        status = response.status_code
        try:
            error = response.json()
        except ValueError:
            error = None
        if isinstance(error, dict) and error.get("error") == "upstream_refused":
            self.set("upstream_refused", error.get("code"))
        elif status in (401, 403):
            self.set("access_denied", status)
        elif status == 429:
            self.set("rate_limited", status)
        else:
            self.set("service_error", status)


media_failure = MediaFailure()
