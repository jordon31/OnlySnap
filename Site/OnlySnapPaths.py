"""Download destinations shared by the desktop dashboard and CLI engines."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading

try:
    from .OnlySnapFolderBridge import FolderBridge, FolderBridgeError
except ImportError:
    from OnlySnapFolderBridge import FolderBridge, FolderBridgeError

SITE = Path(__file__).resolve().parent
PLATFORMS = {"onlyfans": "OnlyFans", "patreon": "Patreon"}
_picker_lock = threading.Lock()
_folder_opener_lock = threading.Lock()
_folder_opener = None


class PathError(ValueError):
    pass


def default_directory(platform, site=None):
    return Path(site or SITE).parent / "Profiles" / PLATFORMS[platform]


def normalize_directory(value):
    if not isinstance(value, str):
        raise PathError("Enter an absolute download folder path.")
    value = value.strip()
    if not value:
        return ""
    if any(ord(character) < 32 for character in value):
        raise PathError("The download folder contains invalid characters.")
    try:
        path = Path(value).expanduser()
    except (OSError, RuntimeError):
        raise PathError("Cannot find that home folder. Enter an absolute download folder path.") from None
    if not path.is_absolute():
        raise PathError("Enter an absolute folder path, such as C:\\Downloads or /home/user/Downloads.")
    if os.name == "nt":
        if value.startswith(("\\\\?\\", "\\\\.\\")) or any(re.search(r'[<>:"|?*]', part) or part.rstrip(" .") != part for part in path.parts[1:]):
            raise PathError("Choose a normal folder path without invalid filename characters.")
        reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
        if any(part.split(".")[0].upper() in reserved for part in path.parts[1:]):
            raise PathError("The download folder contains a reserved Windows name.")
    try:
        return str(path.resolve())
    except (OSError, RuntimeError):
        raise PathError("Cannot resolve the download folder. Check the path and permissions.") from None


def validate_directory(value):
    """Create the explicitly selected folder and verify writes without retaining a file."""
    normalized = normalize_directory(value)
    if not normalized:
        return ""
    path = Path(normalized)
    try:
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(prefix=".onlysnap-write-check-", dir=path) as probe:
            probe.write(b"ok")
            probe.flush()
    except (OSError, ValueError):
        raise PathError("OnlySnap cannot write to that folder. Choose an accessible folder and try again.") from None
    return normalized


def download_directory(platform, site=None):
    site = Path(site or SITE)
    try:
        config = json.loads((site / "Configs" / PLATFORMS[platform] / "Config.json").read_text(encoding="utf-8"))
        value = config.get("settings", {}).get("download_directory", "")
    except (OSError, ValueError, AttributeError):
        value = ""
    normalized = normalize_directory(value)
    return Path(normalized) if normalized else default_directory(platform, site)


def directory_info(platform, site=None):
    default = default_directory(platform, site)
    try:
        chosen = download_directory(platform, site)
        error = None
    except PathError as exc:
        chosen, error = default, str(exc)
    return {"path": str(chosen), "defaultPath": str(default), "custom": chosen != default, "error": error}


def creator_directory(platform, creator, site=None):
    return creator_directory_in(download_directory(platform, site), creator)


def creator_directory_in(root, creator):
    # API display names and vanities must always remain one child directory.
    component = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(creator)).strip(" .")[:120]
    if not component or component in {".", ".."}:
        component = "creator"
    if re.match(r"^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", component, re.I):
        component = "_" + component
    return Path(root) / component


def checked_creator_folder(root, candidate, require_exists=True):
    """Keep recorded folders within their original job destination, including symlinks."""
    try:
        # root was resolved when the job began. Resolving it again here would
        # accept a directory subsequently replaced with an escaping symlink.
        base = Path(root)
        if not base.is_absolute() or ".." in base.parts:
            raise ValueError
        folder = Path(candidate)
        if not folder.is_absolute() or ".." in folder.parts:
            raise ValueError
        resolved = folder.resolve(strict=False)
        if not resolved.is_relative_to(base) or resolved == base:
            raise ValueError
        if require_exists and not resolved.is_dir():
            raise PathError("This creator folder is not available. It may have been moved or deleted, or no files were saved yet.")
        return resolved
    except PathError:
        raise
    except (OSError, ValueError, TypeError, RuntimeError):
        raise PathError("This creator folder is outside the download location recorded for this job.") from None


def folder_open_available():
    if sys.platform == "win32":
        return True
    if sys.platform == "darwin":
        # Finder belongs to the Mac desktop, not the remote SSH terminal.
        return not any(os.environ.get(key) for key in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY"))
    return bool((os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) and shutil.which("xdg-open"))


def _windows_folder_opener():
    global _folder_opener
    with _folder_opener_lock:
        if _folder_opener is None:
            _folder_opener = FolderBridge()
        return _folder_opener


def prewarm_folder_opener():
    if sys.platform == "win32":
        _windows_folder_opener().prewarm()


def close_folder_opener():
    global _folder_opener
    with _folder_opener_lock:
        opener, _folder_opener = _folder_opener, None
    if opener is not None:
        opener.close()


def open_folder(folder):
    """Open a validated existing directory. Desktop focus is requested, never forced."""
    folder = Path(folder)
    if not folder.is_dir():
        raise PathError("This creator folder is no longer available. It may have been moved or deleted.")
    if not folder_open_available():
        raise PathError("Opening folders requires a desktop session. Use the displayed folder path on this server.")
    try:
        if sys.platform == "win32":
            details = _windows_folder_opener().open(folder)
            if not isinstance(details, dict) or type(details.get("opened")) is not bool or type(details.get("foreground")) is not bool:
                raise PathError("The file manager returned an invalid folder result. Open the displayed path manually and try again.")
            if not details["opened"]:
                if details.get("error") == "window_not_found":
                    raise PathError("Could not find the Explorer window for this folder. Open the displayed path manually and try again.")
                raise PathError("Could not open the file manager. Open the displayed folder path manually and try again.")
            response = {"opened": True, "foreground": details["foreground"], "foregroundRequested": True}
            if not details["foreground"]:
                response["message"] = "The folder is open, but Windows kept it in the background. Select its Explorer window from the taskbar."
            return response
        elif sys.platform == "darwin":
            # open activates Finder by default; a list of arguments preserves
            # quotes and other legitimate characters in the directory name.
            subprocess.run(["open", "-a", "Finder", str(folder)], capture_output=True, timeout=10, check=True)
        else:
            subprocess.run(["xdg-open", str(folder)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=True)
    except FolderBridgeError as exc:
        raise PathError(str(exc)) from None
    except (OSError, subprocess.SubprocessError):
        raise PathError("Could not open the file manager. Open the displayed folder path manually and try again.") from None
    return {"opened": True, "foregroundRequested": True}


def picker_available():
    return os.name == "nt" and importlib.util.find_spec("tkinter") is not None


def pick_directory(initial_path=""):
    if not picker_available():
        raise PathError("The folder picker is unavailable here. Enter the absolute folder path manually.")
    if not _picker_lock.acquire(blocking=False):
        raise PathError("A folder picker is already open. Choose a folder or cancel it first.")
    try:
        initial = normalize_directory(initial_path) if initial_path else ""
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--pick", initial],
            capture_output=True, text=True, encoding="utf-8", timeout=180,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode:
            raise PathError("Could not open the folder picker. Enter the folder path manually.")
        selected = json.loads(result.stdout).get("path", "")
        return {"cancelled": not bool(selected), "path": normalize_directory(selected)}
    except subprocess.TimeoutExpired:
        raise PathError("The folder picker timed out. Try again or enter the folder path manually.") from None
    except (OSError, ValueError) as exc:
        if isinstance(exc, PathError):
            raise
        raise PathError("Could not open the folder picker. Enter the folder path manually.") from None
    finally:
        _picker_lock.release()


def _show_picker(initial):
    # Tk owns the main thread of this short-lived process; the web server keeps serving.
    import tkinter as tk
    from tkinter import filedialog
    app = tk.Tk()
    app.withdraw()
    app.attributes("-topmost", True)
    try:
        selected = filedialog.askdirectory(parent=app, title="Choose an OnlySnap download folder", initialdir=initial or None, mustexist=False)
        print(json.dumps({"path": selected or ""}), flush=True)
    finally:
        app.destroy()


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "--pick":
    _show_picker(sys.argv[2] if len(sys.argv) > 2 else "")
