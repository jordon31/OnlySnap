"""Shared creator discovery for the terminal and dashboard, with per-account snapshots."""

import json

from OnlySnapSync import write_catalog


PAGE_LIMIT = 50
MAX_PAGES = 200


class SubscriptionError(RuntimeError):
    """Only fixed messages may reach the interface, never raw page data."""

    def __init__(self, code="invalid_response"):
        self.code = code
        super().__init__({
            "invalid_response": "OnlyFans returned an invalid creator list. Refresh and try again.",
            "cancelled": "Stopped by user.",
            "pagination_stalled": "The creator list could not be completed. Refresh and try again.",
        }[code])


def _creator_type(row):
    if row.get("currentSubscribePrice") != 0:
        return "Paid"
    details = row.get("subscribedByData")
    entries = details.get("subscribes") if isinstance(details, dict) else None
    if isinstance(entries, list) and any(
        isinstance(entry, dict) and entry.get("type") == "trial" for entry in entries
    ):
        return "Trial"
    return "Free"


def _append_rows(rows, result, seen, *, from_api=False):
    if not isinstance(rows, list):
        raise SubscriptionError()
    for row in rows:
        value = row.get("id") if isinstance(row, dict) else None
        if type(value) not in (int, str) or not value or not str(value).strip():
            raise SubscriptionError()
        identifier = str(value).strip()
        if identifier in seen:
            continue
        seen.add(identifier)
        creator = dict(row)
        if not isinstance(row.get("username"), str) or not row["username"].strip():
            creator["username"] = identifier
        if from_api or row.get("type") not in ("Free", "Trial", "Paid"):
            creator["type"] = _creator_type(row)
        result.append(creator)


def collect_subscriptions(fetch, cancelled=None):
    """Collect a complete snapshot before a caller can publish it to disk."""
    result, seen = [], set()
    offset = 0
    promised_more = False
    for _ in range(MAX_PAGES):
        if cancelled and cancelled():
            raise SubscriptionError("cancelled")
        try:
            payload = fetch({
                "type": "active", "sort": "desc", "field": "expire_date",
                "limit": str(PAGE_LIMIT), "offset": str(offset),
            })
        except (OSError, ValueError):
            raise SubscriptionError() from None
        if hasattr(payload, "json"):
            status = getattr(payload, "status_code", None)
            if isinstance(status, int) and not 200 <= status < 300:
                raise SubscriptionError()
            try:
                payload = payload.json()
            except Exception:
                raise SubscriptionError() from None
        if cancelled and cancelled():
            raise SubscriptionError("cancelled")
        more = None
        rows = payload
        if isinstance(payload, dict):
            more = payload.get("hasMore")
            if payload.get("error") or payload.get("errors") or (more is not None and type(more) is not bool):
                raise SubscriptionError()
            rows = payload.get("list")
        previous = len(result)
        _append_rows(rows, result, seen, from_api=True)
        if not rows:
            if promised_more or more:
                raise SubscriptionError()
            return result
        if len(result) == previous:
            raise SubscriptionError("pagination_stalled")
        if more is False:
            return result
        # A server may return a lower page size than requested. Overlapping
        # rows still occupy positions in the remote list.
        offset += len(rows)
        promised_more = more is True
    raise SubscriptionError("pagination_stalled")


def load_subscriptions(path):
    """A missing or invalid local snapshot must never prevent a refresh."""
    result = []
    try:
        with open(path, encoding="utf-8") as source:
            _append_rows(json.load(source), result, set())
    except (OSError, ValueError, SubscriptionError):
        return []
    return result


def save_subscriptions(path, rows):
    """Validate all rows, then replace the previous file in one operation."""
    result = []
    _append_rows(rows, result, set())
    write_catalog(path, result)
