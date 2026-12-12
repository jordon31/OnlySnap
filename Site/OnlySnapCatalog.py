"""Incremental, per-account post catalogs. The caller supplies the page reader."""

import time

from OnlySnapSync import POST_GROUPS, valid_posts


PAGE_SIZE = 100
OVERLAP = 5
RECHECK_SECONDS = 15 * 60
DEFAULT_FULL_SCAN_DAYS = 7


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


def post_pages(fetch, params=None):
    """Yield (distinct posts, more pages) for both array and infinite feeds."""
    query = dict(params or {}, limit=str(PAGE_SIZE))
    seen_ids, seen_markers = set(), set()
    promised_more = False
    while True:
        payload = fetch(query.copy())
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
        if (more is False or (not envelope and len(batch) < PAGE_SIZE)
                or (more is None and not marker and len(batch) < PAGE_SIZE)):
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
                 full_scan_days=DEFAULT_FULL_SCAN_DAYS, log=print):
    """Return the input on a hit, or one complete replacement ready for atomic publication."""
    now = time.time()
    if type(full_scan_days) is not int or not 1 <= full_scan_days <= 365:
        full_scan_days = DEFAULT_FULL_SCAN_DAYS
    reason = _scan_reason(cached, count, force_full, now, full_scan_days)
    previous = cached.get("post_count")
    if reason:
        log(f"[Catalog] Full scan ({reason}). Profile reports {count} media.")
    elif previous == count and "last_checked" in cached and now - cached["last_checked"] < RECHECK_SECONDS:
        log(f"[Catalog] Using this account's cached catalog ({count} media). Checking local files.")
        return cached
    else:
        log(f"[Catalog] Checking recent posts ({previous} -> {count} media).")

    updated = {"post_count": count, "last_checked": now}
    paused = {}
    requests = 0

    def fetch(group, query):
        nonlocal requests
        requests += 1
        return fetch_page(group, query)

    for group in POST_GROUPS:
        pages = post_pages(lambda query, group=group: fetch(group, query))
        fresh = updated[group] = []
        positions = None
        for page, more in pages:
            fresh.extend(page)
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
        log(f"[Catalog] Full catalog read in {requests} pages.")
    return updated
