"""Read-only inventory of a creator's ordinary post files for one sync."""
from __future__ import annotations

import calendar
from pathlib import Path
import re
import stat


_RECENT = {"today", "yesterday", "last week"}
_MONTHS = {f"{i:02}" for i in range(1, 13)}
_MONTHS.update(name.casefold() for name in calendar.month_name[1:])
_MONTHS.update("january february march april may june july august september october november december".split())
_MONTHS.update("gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split())
_EXTENSIONS = {"!Photos": {".jpg", ".jpeg", ".png", ".webp", ".avif", ".gif"}, "!Videos": {".mp4"}}
_TEMPORARY = re.compile(r"(?:^|[._-])(?:temp|tmp|partial|part|download|crdownload)(?:[._-]|$)", re.I)


def _plain(path, *, directory=False):
    """Reject symlinks, Windows junctions and incomplete files without opening them."""
    try:
        info = path.lstat()
    except OSError:
        return False
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    if directory:
        return stat.S_ISDIR(info.st_mode)
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size > 0


class LocalPostIndex:
    """Build once before starting workers. Lookups never mutate the inventory."""

    def __init__(self, profile_directory):
        self._profile = Path(profile_directory)
        self._entries = {}
        media = self._profile / "Media"
        if _plain(self._profile, directory=True) and _plain(media, directory=True):
            for category in _EXTENSIONS:
                self._scan(media / category, category, 0)

    def _scan(self, folder, category, depth):
        if not _plain(folder, directory=True):
            return
        try:
            children = list(folder.iterdir())
        except OSError:
            return
        for path in children:
            name = path.name.casefold()
            if depth == 0 and (name in _RECENT or re.fullmatch(r"[0-9]{4}", name)):
                self._scan(path, category, 1)
            elif depth == 1 and folder.name.isdigit() and name in _MONTHS:
                self._scan(path, category, 2)
            else:
                ext = path.suffix.casefold()
                if ext not in _EXTENSIONS[category] or name.startswith(".") or _TEMPORARY.search(path.stem):
                    continue
                media_id = path.stem.rsplit("_", 1)[-1]
                if re.fullmatch(r"[0-9]+", media_id) and _plain(path):
                    self._entries.setdefault((category, media_id, ext), []).append(path)

    def contains(self, type_folder, media_id, extension):
        """Recheck the file and its parents in case it was removed or redirected."""
        key = (type_folder, str(media_id), extension.casefold())
        for path in self._entries.get(key, ()):
            parent = self._profile
            for part in path.relative_to(self._profile).parts[:-1]:
                if not _plain(parent, directory=True):
                    break
                parent = parent / part
            else:
                if _plain(parent, directory=True) and _plain(path):
                    return True
        return False
