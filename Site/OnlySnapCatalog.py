"""Incremental, per-account post catalogs. The caller supplies the page reader."""

import json
import time
from pathlib import Path

from OnlySnapSync import POST_GROUPS, valid_posts


PAGE_SIZE = 100
HEAVY_MEDIA_THRESHOLD = 5000
HEAVY_PAGE_SIZE = 20
OVERLAP = 5
RECHECK_SECONDS = 15 * 60
DEFAULT_FULL_SCAN_DAYS = 7
PROGRESS_EVERY_PAGES = 5


def _catalog_stamp(cached):
    """Identify the cached catalog a resumable scan was started against."""
    def number(value):
        return value if type(value) in (int, float) else None

    return {
        "post_count": cached.get("post_count") if type(cached.get("post_count")) is int else None,
        "last_checked": number(cached.get("last_checked")),
        "last_full_scan": number(cached.get("last_full_scan")),
        "tracking_since": number(cached.get("tracking_since")),
        "groups": [len(cached.get(group)) if isinstance(cached.get(group), list) else None
                   for group in POST_GROUPS],
    }


class ScanJournal:
    """Append-only progress for a full scan so an interrupted catalog read resumes.

    Large creators need many slow pages. Each validated page is appended as one
    JSON line; a later attempt replays those pages and continues from the cursor
    where the previous attempt stopped. The journal is removed once the complete
    catalog has been published.
    """
    VERSION = 1
    MAX_AGE = 24 * 60 * 60

    def __init__(self, path):
        self.path = Path(path)

    @staticmethod
    def _line(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n"

    def reset(self, cached, count, now):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        header = {"version": self.VERSION, "post_count": count, "started": now,
                  "cached": _catalog_stamp(cached)}
        with self.path.open("w", encoding="utf-8", newline="\n") as target:
            target.write(self._line(header))

    def record(self, group, query, payload):
        with self.path.open("a", encoding="utf-8", newline="\n") as target:
            target.write(self._line({"group": group, "query": query, "payload": payload}))

    def clear(self):
        try:
            self.path.unlink()
        except OSError:
            pass

    def load(self, cached, count, now):
        """Return recorded (query, payload) queues per group, or {} if none apply."""
        good_end = None
        try:
            with self.path.open("rb") as source:
                header = json.loads(source.readline().decode("utf-8"))
                started = header.get("started") if isinstance(header, dict) else None
                if (not isinstance(header, dict) or header.get("version") != self.VERSION
                        or header.get("post_count") != count
                        or header.get("cached") != _catalog_stamp(cached)
                        or type(started) not in (int, float)
                        or not now - self.MAX_AGE <= started <= now + 300):
                    raise ValueError("stale scan journal")
                entries = {}
                good_end = source.tell()
                for line in source:
                    try:
                        item = json.loads(line.decode("utf-8"))
                        group, query, payload = item["group"], item["query"], item["payload"]
                        if group not in POST_GROUPS or not isinstance(query, dict):
                            raise ValueError("invalid scan journal entry")
                        envelope = isinstance(payload, dict)
                        batch = payload.get("list") if envelope else payload
                        more = payload.get("hasMore") if envelope else None
                        invalid_payload = (
                            not isinstance(payload, (dict, list))
                            or not valid_posts(batch)
                            or (envelope and (payload.get("error")
                                or (more is not None and type(more) is not bool)))
                            or not all(_id(post) is not None for post in batch)
                        )
                        if invalid_payload:
                            raise ValueError("invalid scan journal payload")
                    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
                        break
                    entries.setdefault(group, []).append((query, payload))
                    good_end = source.tell()
        except (OSError, ValueError, UnicodeDecodeError):
            self.clear()
            return {}
        if good_end is not None:
            try:
                if self.path.stat().st_size != good_end:
                    # Drop a torn final line from an interrupted append.
                    with self.path.open("r+b") as target:
                        target.truncate(good_end)
            except OSError:
                pass
        return entries


def media_count(profile):
    value = profile.get("mediasCount") if isinstance(profile, dict) else None
    if isinstance(value, str) and value.isdecimal():
        value = int(value)
    return value if type(value) is int and value >= 0 else None


def _id(record):
    value = record.get("id")
    if type(value) in (str, int):
        return str(value).strip() or None
    return None


def post_pages(fetch, params=None, page_size=PAGE_SIZE, on_page=None):
    """Yield (distinct posts, more pages) for both array and infinite feeds."""
    query = dict(params or {}, limit=str(page_size))
    seen_ids, seen_markers = set(), set()
    promised_more = False
    while True:
        request_query = query.copy()
        payload = fetch(request_query)
        envelope = isinstance(payload, dict)
        batch = payload.get("list") if envelope else payload
        if not valid_posts(batch) or (envelope and payload.get("error")):
            raise ValueError("Incomplete post catalog. The previous catalog was kept.")
        more = payload.get("hasMore") if envelope else None
        if more is not None and type(more) is not bool:
            raise ValueError("Invalid post catalog pagination flag.")
        if not batch:
            if more or promised_more:
                raise ValueError("Empty page in an incomplete post catalog.")
            return

        page = []
        for post in batch:
            key = _id(post)
            if key is None:
                raise ValueError("Missing post ID. The previous catalog was kept.")
            if key in seen_ids:
                continue
            seen_ids.add(key)
            page.append(post)

        if not page and promised_more:
            raise ValueError("No new posts on a promised page. The previous catalog was kept.")
        marker = payload.get("tailMarker") if envelope else None
        marker = str(marker or batch[-1].get("postedAtPrecise") or "").strip()
        # A short legacy array is terminal. A server may cap a wrapped feed
        # below our requested limit and provide only a publication timestamp.
        if (more is False or (not envelope and len(batch) < page_size)
                or (more is None and not marker and len(batch) < page_size)):
            if on_page is not None:
                on_page(request_query, payload)
            yield page, False
            return
        if not marker or marker in seen_markers or not page:
            raise ValueError("Post catalog pagination stalled. The previous catalog was kept.")
        promised_more = more is True
        seen_markers.add(marker)
        query["beforePublishTime"] = marker
        for name in ("offset", "headMarker", "tailMarker"):
            query.pop(name, None)
        query["counters"] = "0"
        if on_page is not None:
            on_page(request_query, payload)
        yield page, True


def _positions(posts):
    """Index the cached group once even when many new pages were published."""
    positions = {}
    for index, post in enumerate(posts, 1):
        key = _id(post)
        if key is None or key in positions:
            return {}
        positions[key] = index
    return positions


def _overlap_end(positions, fresh):
    """Join only at an ordered run of known posts, never at one pinned item."""
    if len(fresh) < OVERLAP:
        return None
    end = positions.get(_id(fresh[-1]), 0)
    if not OVERLAP <= end < len(positions):
        return None
    for offset in range(1, OVERLAP):
        if positions.get(_id(fresh[-1 - offset])) != end - offset:
            return None
    # A post moved to the front must not be duplicated in the retained tail.
    if any(positions.get(_id(post), 0) > end for post in fresh):
        return None
    return end


def _unique_media_count(catalog):
    # A post can appear in both photos and videos. An account's visible
    # subset can differ from the profile total, so compare changes in totals.
    ids = set()
    for group in POST_GROUPS:
        for post in catalog[group]:
            for item in post.get("media", []):
                key = _id(item)
                if key is None:
                    return None
                ids.add(key)
    return len(ids)


def _scan_reason(cached, count, force_full, now, days):
    if force_full:
        return "requested"
    previous = cached.get("post_count")
    if type(previous) is not int or previous < 0:
        return "no usable catalog for this account"
    if not all(valid_posts(cached.get(group)) for group in POST_GROUPS):
        return "incomplete local catalog"
    if count < previous:
        return "media count decreased"
    # A pre-upgrade catalog gets its first head check right away. Its
    # weekly deadline starts on adoption and never slides on partial updates.
    legacy = "last_full_scan" not in cached and "tracking_since" not in cached
    if legacy and "last_checked" in cached:
        return "missing scan baseline"
    baseline = cached.get("last_full_scan", cached.get("tracking_since", now))
    checked = cached.get("last_checked", baseline)
    if (type(baseline) not in (int, float) or type(checked) not in (int, float)
            or not 0 <= baseline <= checked <= now):
        return "invalid scan timestamps"
    if now - baseline >= days * 86400:
        return "periodic reconciliation"
    return None


def sync_catalog(cached, count, fetch_page, *, force_full=False,
                 full_scan_days=DEFAULT_FULL_SCAN_DAYS, log=print, journal=None):
    """Return the input on a hit, or one complete replacement ready for atomic publication."""
    now = time.time()
    if type(full_scan_days) is not int or not 1 <= full_scan_days <= 365:
        full_scan_days = DEFAULT_FULL_SCAN_DAYS
    reason = _scan_reason(cached, count, force_full, now, full_scan_days)
    previous = cached.get("post_count")
    # Very large profiles return multi-megabyte pages that can take far longer
    # than the API's normal deadline. Smaller pages keep every request bounded
    # in time and size; the total amount of post data read stays the same.
    page_size = HEAVY_PAGE_SIZE if count >= HEAVY_MEDIA_THRESHOLD else PAGE_SIZE
    large = f" Using smaller {page_size}-post pages for this large profile." if page_size != PAGE_SIZE else ""
    if reason:
        log(f"[Catalog] Full scan ({reason}). Profile reports {count} media.{large}")
    elif previous == count and "last_checked" in cached and now - cached["last_checked"] < RECHECK_SECONDS:
        log(f"[Catalog] Using this account's cached catalog ({count} media). Checking local files.")
        if journal is not None:
            journal.clear()
        return cached
    else:
        log(f"[Catalog] Checking recent posts ({previous} -> {count} media).")

    updated = {"post_count": count, "last_checked": now}
    paused = {}
    requests = 0
    total_pages = 0
    saved_pages = {}
    if journal is not None:
        if reason:
            try:
                saved_pages = journal.load(cached, count, now)
                if not saved_pages:
                    journal.reset(cached, count, now)
            except OSError:
                journal = None
        else:
            journal.clear()

    replayed = False

    def fetch(group, query):
        nonlocal requests, total_pages, journal, replayed
        replayed = False
        total_pages += 1
        saved = saved_pages.get(group) if journal is not None else None
        if saved:
            saved_query, payload = saved[0]
            if saved_query == query:
                saved.pop(0)
                replayed = True
                return payload
            # The remote feed changed under a saved cursor. Re-read this run
            # from the current page and journal it afresh.
            saved_pages.clear()
            if journal is not None:
                try:
                    journal.reset(cached, count, now)
                except OSError:
                    journal = None
        requests += 1
        return fetch_page(group, query)

    def remember(group, query, payload):
        # Only fully validated pages are journaled. Replayed pages are already
        # on disk and must not be appended twice.
        if replayed or not reason or journal is None:
            return
        try:
            journal.record(group, query, payload)
        except OSError:
            pass

    for group in POST_GROUPS:
        pages = post_pages(
            lambda query, group=group: fetch(group, query),
            page_size=page_size,
            on_page=lambda query, payload, group=group: remember(group, query, payload),
        )
        fresh = updated[group] = []
        positions = None
        group_pages = 0
        for page, more in pages:
            fresh.extend(page)
            group_pages += 1
            if group_pages % PROGRESS_EVERY_PAGES == 0:
                log(f"[Catalog] {group}: {len(fresh)} posts read ({total_pages} pages total).")
            if reason or not more:
                continue
            old = cached[group]
            if positions is None:
                positions = _positions(old)
            end = _overlap_end(positions, fresh)
            if end is not None:
                paused[group] = (pages, len(fresh))
                fresh.extend(old[end:])
                break

    if paused:
        before, after = _unique_media_count(cached), _unique_media_count(updated)
        if before is None or after is None or after - before != count - previous:
            # Resume the same cursors. No need to fetch the head pages twice.
            log("[Catalog] Media counts could not be reconciled. Finishing the full scan.")
            for group, (pages, start) in paused.items():
                del updated[group][start:]
                for page, _ in pages:
                    updated[group].extend(page)
            paused.clear()

    if paused:
        if "last_full_scan" in cached:
            updated["last_full_scan"] = cached["last_full_scan"]
        else:
            updated["tracking_since"] = cached.get("tracking_since", now)
        reused = sum(len(updated[group]) - start for group, (_, start) in paused.items())
        log(f"[Catalog] Incremental scan: {requests} pages read, {reused} cached post entries reused.")
    else:
        updated["last_full_scan"] = now
        log(f"[Catalog] Full catalog read in {total_pages} pages.")
        # The caller removes the journal only after the catalog is published.
    return updated
