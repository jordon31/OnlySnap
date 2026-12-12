"""Account-specific OnlyFans catalogs. Download folders remain creator-specific."""

import json
from pathlib import Path
import re
import shutil
import tempfile
import uuid


def _saved_owner(config):
    try:
        auth = json.loads((config / "Auth.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(auth, dict) or not all(
        isinstance(auth.get(key), str) and auth[key].strip()
        for key in ("sess", "user-agent", "x-bc")
    ):
        return None
    owner = str(auth.get("user-id", "")).strip()
    return owner if re.fullmatch(r"[0-9]+", owner) else None


def _legacy_owner(marker):
    # This marker belongs to the old, shared cache. Never assign it to the
    # current user when ownership is unknown, or on an account switch.
    try:
        if marker.is_file() and not marker.is_symlink():
            return marker.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        pass
    return None


def _legacy_files(root):
    for name in ("subs_cache.json", "subs_count.json"):
        yield root / name
    for folder in root.iterdir():
        match = re.fullmatch(r"profile_([0-9]+)", folder.name)
        if match and folder.is_dir() and folder.resolve() == root / folder.name:
            yield folder / f"cache_{match[1]}.json"


def catalog_directory(site, header=None):
    site = Path(site)
    config = site / "Configs" / "OnlyFans"
    root = (site / "Cache").resolve()
    catalogs = root / "OnlyFans"
    owner = _saved_owner(config)
    if not owner or (header is not None and str(header.get("user-id", "")).strip() != owner):
        # A logged-out CLI or a worker caught mid-switch must never fall back
        # to a previous account or to the legacy shared files.
        return catalogs / f"unbound_{uuid.uuid4().hex}"

    destination = catalogs / f"account_{owner}"
    if destination.resolve() != destination:
        raise OSError("OnlyFans account cache must not redirect to another folder.")
    if destination.is_dir():
        return destination

    marker = config / "user_id_cache.txt"
    if _legacy_owner(marker) != owner:
        destination.mkdir(parents=True, exist_ok=True)
        return destination

    # Publish a complete copy in one rename. Parallel workers never see a
    # partial migration, and a previous or interrupted copy cannot overwrite
    # newer catalog entries. Only the original account may import old files.
    catalogs.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=catalogs) as work:
        staged = Path(work) / destination.name
        staged.mkdir()
        for source in _legacy_files(root):
            if source.is_file() and not source.is_symlink():
                target = staged / source.relative_to(root)
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile(source, target)
        if _legacy_owner(marker) == owner:
            try:
                staged.rename(destination)
            except OSError:
                if not destination.is_dir():
                    raise
        else:
            destination.mkdir(exist_ok=True)
    return destination
