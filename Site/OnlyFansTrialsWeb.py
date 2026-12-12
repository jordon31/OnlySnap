from __future__ import annotations

import hashlib
import json
import math
import os
import secrets
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

if __package__:
    from .OnlySnapServices import APP_VERSION
else:
    from OnlySnapServices import APP_VERSION


class FreeTrialsWebBackend:
    """Thread-safe adapter around OnlySnap's existing OnlyFans trial functions."""

    PAGE_SIZE = 24
    PROFILE_REFRESH_SECONDS = 6 * 60 * 60
    PROFILE_RETRY_SECONDS = 5 * 60
    AVATAR_MEMORY_TTL = 30 * 60
    AVATAR_DISK_TTL = 6 * 60 * 60

    def __init__(self, callbacks, subscriptions=None):
        self.callbacks = callbacks
        self.lock = threading.RLock()
        self.records = {}
        self.groups = []
        self.code_to_url = {}
        self.code_to_token = {}
        self.token_to_code = {}
        self._next_token_id = 0
        self.total_txt_links = 0
        self.subscribed_usernames = set()
        self.subscribed_ids = set()
        self.claimed_creators = set()
        self.profile_attempted = {}
        self.avatar_cache = {}
        self.avatar_inflight = {}
        self.avatar_cache_dir = Path(__file__).with_name("Cache") / "trial_avatars"
        self.avatar_cache_dir.mkdir(parents=True, exist_ok=True)
        self.update_subscriptions(subscriptions or [], reload_catalog=False)
        self.reload()

    def update_subscriptions(self, subscriptions, reload_catalog=True):
        subscriptions = subscriptions or []
        with self.lock:
            self.subscribed_usernames = {
                str(item.get("username") or "").lower()
                for item in subscriptions
                if item.get("username")
            }
            self.subscribed_ids = {
                str(item.get("id"))
                for item in subscriptions
                if item.get("id")
            }
            if not reload_catalog:
                self._rebuild_locked()
        if reload_catalog:
            self.reload()

    def _profile_is_fresh(self, item):
        try:
            checked_at = float(item.get("profile_checked_at") or 0)
        except (TypeError, ValueError):
            checked_at = 0
        return bool(
            item.get("user_id")
            and item.get("avatar")
            and checked_at > 0
            and time.time() - checked_at < self.PROFILE_REFRESH_SECONDS
        )

    def reload(self):
        urls = self.callbacks["load_urls"]()
        cached = self.callbacks["load_cache"]() or {}
        metadata_loader = self.callbacks.get("load_metadata")
        scraped_metadata = metadata_loader() if metadata_loader else {}
        records = {}
        for url in urls:
            parsed = self.callbacks["parse_url"](url)
            code = str(parsed.get("code") or "")
            username_from_url = str(parsed.get("username") or "").lower()
            if not code or not username_from_url:
                continue
            old = cached.get(url)
            old = old if isinstance(old, dict) else {}
            scraped = scraped_metadata.get(url)
            scraped = scraped if isinstance(scraped, dict) else {}
            try:
                profile_checked_at = float(old.get("profile_checked_at") or 0)
            except (TypeError, ValueError):
                profile_checked_at = 0
            username = str(
                old.get("username")
                or username_from_url
                or scraped.get("username")
            ).lower()
            old_avatar = str(old.get("avatar") or "")
            scraped_avatar = str(
                scraped.get("avatar")
                or scraped.get("linkPhoto")
                or ""
            )
            old_profile_fresh = self._profile_is_fresh(
                {
                    "user_id": old.get("user_id"),
                    "avatar": old_avatar,
                    "profile_checked_at": profile_checked_at,
                }
            )
            avatar = (
                old_avatar or scraped_avatar
                if old_profile_fresh
                else scraped_avatar or old_avatar
            )
            fallback_avatar = next(
                (
                    candidate
                    for candidate in (
                        old_avatar,
                        str(scraped.get("avatar") or ""),
                        str(scraped.get("linkPhoto") or ""),
                    )
                    if candidate and candidate != avatar
                ),
                "",
            )
            records[url] = {
                "url": url,
                "code": code,
                "days": 0,
                "checked": False,
                "user_id": str(old.get("user_id") or ""),
                "username": username,
                "name": str(old.get("name") or scraped.get("name") or username),
                "avatar": avatar,
                "avatar_fallback": fallback_avatar,
                "profile_checked_at": profile_checked_at,
                "profile_complete": old_profile_fresh,
                "already_subscribed": False,
            }
        with self.lock:
            self.total_txt_links = len(records)
            self.records = records
            self.profile_attempted.clear()
            self._next_token_id = 0
            self.code_to_token.clear()
            self.token_to_code.clear()
            self._rebuild_locked()
        return self.stats()

    def _rebuild_locked(self):
        grouped = {}
        self.code_to_url = {}
        for url, record in self.records.items():
            username = str(record.get("username") or "").lower()
            user_id = str(record.get("user_id") or "")
            key = username or user_id
            if not key:
                continue
            is_subscribed = bool(
                (username and username in self.subscribed_usernames)
                or (user_id and user_id in self.subscribed_ids)
                or (key in self.claimed_creators)
                or (username and username in self.claimed_creators)
            )
            record["already_subscribed"] = is_subscribed
            self.code_to_url[str(record.get("code") or "")] = url
            if is_subscribed:
                continue
            group = grouped.setdefault(
                key,
                {
                    "key": key,
                    "username": username,
                    "name": record.get("name") or username,
                    "user_id": user_id,
                    "avatar": record.get("avatar") or "",
                    "avatar_fallback": record.get("avatar_fallback") or "",
                    "avatar_candidates": [],
                    "profile_checked_at": float(record.get("profile_checked_at") or 0),
                    "profile_complete": bool(record.get("profile_complete")),
                    "trials": [],
                },
            )
            group["trials"].append(record)
            for candidate in (
                record.get("avatar") or "",
                record.get("avatar_fallback") or "",
            ):
                if candidate and candidate not in group["avatar_candidates"]:
                    group["avatar_candidates"].append(candidate)
            self.code_to_url[str(record.get("code") or "")] = url
            if user_id:
                group["user_id"] = user_id
            if record.get("name"):
                group["name"] = record["name"]
            if record.get("avatar") and not group.get("avatar"):
                group["avatar"] = record["avatar"]
            if record.get("avatar_fallback") and not group.get("avatar_fallback"):
                group["avatar_fallback"] = record["avatar_fallback"]
            group["profile_checked_at"] = max(
                float(group.get("profile_checked_at") or 0),
                float(record.get("profile_checked_at") or 0),
            )
            if record.get("profile_complete"):
                group["profile_complete"] = True

        for group in grouped.values():
            group["trials"].sort(
                key=lambda item: (
                    -int(item.get("days") or 0),
                    str(item.get("code") or ""),
                )
            )
            known = [
                int(item.get("days") or 0)
                for item in group["trials"]
                if int(item.get("days") or 0) > 0
            ]
            group["known_days"] = sum(known)
            group["known_durations"] = len(known)

        self.groups = sorted(
            grouped.values(),
            # Names arrive asynchronously. Username is URL-derived and stable,
            # so profile/avatar hydration can never move cards between pages.
            key=lambda item: (
                str(item.get("username") or ""),
                str(item.get("key") or ""),
            ),
        )

        active_codes = set()
        for group in self.groups:
            for record in group["trials"]:
                real_code = str(record.get("code") or "")
                if real_code:
                    active_codes.add(real_code)
                    if real_code not in self.code_to_token:
                        self._next_token_id += 1
                        token = f"t_{self._next_token_id}"
                        self.code_to_token[real_code] = token
                        self.token_to_code[token] = real_code

        stale_codes = [c for c in self.code_to_token if c not in active_codes]
        for c in stale_codes:
            tok = self.code_to_token.pop(c, None)
            if tok:
                self.token_to_code.pop(tok, None)

    def _group_public(self, group):
        trials = []
        for record in group.get("trials", []):
            days = int(record.get("days") or 0)
            real_code = str(record.get("code") or "")
            token = self.code_to_token.get(real_code, real_code)
            trials.append(
                {
                    "id": token,
                    "code": token,
                    "days": days,
                    "checked": bool(record.get("checked")),
                }
            )
        known_count = int(group.get("known_durations") or 0)
        total_count = len(trials)
        avatar_url = str(group.get("avatar") or "")
        avatar_stamp = str(group.get("profile_checked_at") or 0)
        avatar_version = (
            hashlib.sha256(f"{avatar_url}|{avatar_stamp}".encode("utf-8"))
            .hexdigest()[:12]
            if avatar_url
            else ""
        )
        return {
            "key": str(group.get("key") or ""),
            "username": str(group.get("username") or ""),
            "name": str(group.get("name") or group.get("username") or ""),
            "userId": str(group.get("user_id") or ""),
            "hasAvatar": bool(avatar_url),
            "avatarVersion": avatar_version,
            "profileComplete": self._profile_is_fresh(group),
            "trialCount": total_count,
            "knownDays": int(group.get("known_days") or 0),
            "knownDurations": known_count,
            "allDurationsKnown": bool(total_count and known_count == total_count),
            "trials": trials,
        }

    def stats(self):
        with self.lock:
            visible_links = sum(len(group["trials"]) for group in self.groups)
            return {
                "totalTxtLinks": self.total_txt_links,
                "visibleLinks": visible_links,
                "creatorCount": len(self.groups),
                "claimedCount": len(self.claimed_creators),
                "hiddenSubscribedLinks": max(
                    0, self.total_txt_links - visible_links
                ),
            }

    def catalog(self, search="", page=1, page_size=None):
        page_size = max(1, min(int(page_size or self.PAGE_SIZE), 60))
        page = max(1, int(page or 1))
        needle = str(search or "").strip().lower()
        with self.lock:
            if needle:
                groups = [
                    group
                    for group in self.groups
                    if needle in str(group.get("username") or "").lower()
                    or needle in str(group.get("name") or "").lower()
                    or needle in str(group.get("user_id") or "").lower()
                ]
            else:
                groups = list(self.groups)
            page_count = max(1, math.ceil(len(groups) / page_size))
            page = min(page, page_count)
            start = (page - 1) * page_size
            selected = groups[start : start + page_size]
            payload = [self._group_public(group) for group in selected]
            stats = self.stats()
        return {
            "groups": payload,
            "page": page,
            "pageCount": page_count,
            "filteredCreators": len(groups),
            **stats,
        }

    def hydrate_profiles(self, usernames):
        requested = []
        with self.lock:
            known = {
                str(group.get("username") or "").lower(): group
                for group in self.groups
            }
            for username in usernames or []:
                username = str(username or "").lower()
                group = known.get(username)
                if (
                    not username
                    or not group
                    or (
                        username in self.profile_attempted
                        and time.time() - self.profile_attempted[username]
                        < self.PROFILE_RETRY_SECONDS
                    )
                    or self._profile_is_fresh(group)
                ):
                    continue
                self.profile_attempted[username] = time.time()
                first_url = group.get("trials", [{}])[0].get("url")
                requested.append((username, first_url))

        updates = []
        worker_count = min(8, max(1, len(requested)))
        if requested:
            with ThreadPoolExecutor(max_workers=worker_count) as executor:
                futures = {
                    executor.submit(
                        self.callbacks["get_profile"], username, referer
                    ): username
                    for username, referer in requested
                }
                for future in as_completed(futures):
                    username = futures[future]
                    try:
                        status, profile = future.result()
                    except Exception:
                        continue
                    if status == 200 and isinstance(profile, dict):
                        updates.append((username, profile))

        if not updates:
            return {"updated": 0, **self.stats()}

        with self.lock:
            for username, profile in updates:
                if (
                    profile.get("subscribedBy")
                    and not profile.get("subscribedByExpire", False)
                ):
                    self.subscribed_usernames.add(username)
                    if profile.get("id"):
                        self.subscribed_ids.add(str(profile.get("id")))
                thumbs = profile.get("avatarThumbs")
                thumbs = thumbs if isinstance(thumbs, dict) else {}
                refreshed_at = time.time()
                profile_avatar = str(
                    thumbs.get("c144")
                    or profile.get("avatar")
                    or thumbs.get("c50")
                    or ""
                )
                for record in self.records.values():
                    if str(record.get("username") or "").lower() != username:
                        continue
                    record["user_id"] = str(
                        profile.get("id") or record.get("user_id") or ""
                    )
                    record["name"] = str(
                        profile.get("name")
                        or profile.get("displayName")
                        or record.get("name")
                        or username
                    )
                    if profile_avatar:
                        record["avatar"] = profile_avatar
                    record["profile_checked_at"] = refreshed_at
                    record["profile_complete"] = bool(
                        record.get("user_id") and record.get("avatar")
                    )
            for username, _profile in updates:
                self.profile_attempted.pop(username, None)
            self._rebuild_locked()
            cache_snapshot = dict(self.records)
        try:
            self.callbacks["save_cache"](cache_snapshot)
        except Exception:
            pass
        return {"updated": len(updates), **self.stats()}

    def _find_group_locked(self, username):
        username = str(username or "").lower()
        return next(
            (
                group
                for group in self.groups
                if str(group.get("username") or "").lower() == username
            ),
            None,
        )

    def _avatar_disk_paths(self, avatar_url):
        digest = hashlib.sha256(avatar_url.encode("utf-8")).hexdigest()
        return (
            self.avatar_cache_dir / f"{digest}.image",
            self.avatar_cache_dir / f"{digest}.json",
        )

    def _cached_avatar(self, avatar_url):
        with self.lock:
            cached = self.avatar_cache.get(avatar_url)
            if cached and time.time() - cached[0] < self.AVATAR_MEMORY_TTL:
                return cached[1], cached[2]
        image_path, metadata_path = self._avatar_disk_paths(avatar_url)
        try:
            if (
                image_path.is_file()
                and metadata_path.is_file()
                and time.time() - image_path.stat().st_mtime < self.AVATAR_DISK_TTL
            ):
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                content_type = str(metadata.get("contentType") or "image/jpeg")
                content = image_path.read_bytes()
                if content and content_type.startswith("image/"):
                    with self.lock:
                        self.avatar_cache[avatar_url] = (
                            time.time(), content_type, content
                        )
                    return content_type, content
        except Exception:
            pass
        return None, None

    def _store_avatar(self, avatar_url, content_type, content):
        with self.lock:
            self.avatar_cache[avatar_url] = (
                time.time(), content_type, content
            )
        image_path, metadata_path = self._avatar_disk_paths(avatar_url)
        try:
            image_temp = image_path.with_suffix(".image.tmp")
            metadata_temp = metadata_path.with_suffix(".json.tmp")
            image_temp.write_bytes(content)
            metadata_temp.write_text(
                json.dumps({"contentType": content_type}),
                encoding="utf-8",
            )
            os.replace(image_temp, image_path)
            os.replace(metadata_temp, metadata_path)
        except Exception:
            pass

    def _fetch_avatar_url(self, avatar_url):
        if not avatar_url:
            return None, None
        cached_type, cached_content = self._cached_avatar(avatar_url)
        if cached_content:
            return cached_type, cached_content
        with self.lock:
            inflight = self.avatar_inflight.get(avatar_url)
            owns_download = inflight is None
            if owns_download:
                inflight = threading.Event()
                self.avatar_inflight[avatar_url] = inflight
        if not owns_download:
            inflight.wait(6)
            return self._cached_avatar(avatar_url)
        try:
            parsed = urlparse(avatar_url)
            if parsed.scheme not in ("http", "https"):
                return None, None
            try:
                status, content_type, content = self.callbacks["fetch_avatar"](
                    avatar_url
                )
            except Exception:
                return None, None
            if status != 200 or not content or len(content) > 8 * 1024 * 1024:
                return None, None
            content_type = str(content_type or "image/jpeg").split(";", 1)[0]
            if not content_type.startswith("image/"):
                return None, None
            self._store_avatar(avatar_url, content_type, content)
            return content_type, content
        finally:
            with self.lock:
                self.avatar_inflight.pop(avatar_url, None)
                inflight.set()

    def avatar(self, username):
        with self.lock:
            group = self._find_group_locked(username)
            candidates = []
            if group:
                candidates = [
                    str(item or "")
                    for item in group.get("avatar_candidates", [])
                ]
                candidates.extend(
                    [
                        str(group.get("avatar") or ""),
                        str(group.get("avatar_fallback") or ""),
                    ]
                )
        for avatar_url in dict.fromkeys(item for item in candidates if item):
            content_type, content = self._fetch_avatar_url(avatar_url)
            if content:
                return content_type, content
        return None, None
    def _classify_400(self, status, payload, error):
        classifier = self.callbacks.get("classify_400")
        if classifier:
            try:
                return str(classifier(status, payload, error) or "unknown")
            except Exception:
                pass
        fallback = self.callbacks.get("is_definitive_invalid")
        if fallback:
            try:
                if fallback(status, payload, error):
                    return "invalid"
            except Exception:
                pass
        return "unknown"

    def _format_400_message(self, error, payload, fallback):
        formatter = self.callbacks.get("format_400_message")
        if formatter:
            try:
                return str(formatter(error, payload) or fallback)
            except Exception:
                pass
        return fallback

    def check_trial(self, code):
        code = str(code or "").strip()
        with self.lock:
            real_code = self.token_to_code.get(code, code)
            url = self.code_to_url.get(real_code)
        if not url:
            return 404, {"ok": False, "message": "Trial not found"}

        status, payload, error = self.callbacks["check_url"](url)
        if status == 200:
            record = self.callbacks["record_from_check"](url, payload)
            username = str(record.get("username") or "").lower()
            creator_key = username or str(record.get("user_id") or "")
            with self.lock:
                self.records[url] = {
                    **self.records.get(url, {}),
                    **record,
                    "checked": True,
                    "profile_complete": True,
                }
                self._rebuild_locked()
                token = self.code_to_token.get(real_code, code)
            return 200, {
                "ok": True,
                "trial": {
                    "id": token,
                    "code": token,
                    "days": int(record.get("days") or 0),
                    "username": username,
                    "name": str(record.get("name") or username),
                    "userId": str(record.get("user_id") or ""),
                },
                "stats": self.stats(),
            }

        if status in (400, 404, 410, 429) or (error and "too many requests" in str(error).lower()):
            category = self._classify_400(status, payload, error)
            if category == "invalid":
                self._remove_url(url)
                return 410, {
                    "ok": False,
                    "invalid": True,
                    "message": "Invalid trial removed from catalog",
                    "stats": self.stats(),
                }
            fallback = (
                "Too many requests. Wait 10 seconds between subscription requests."
                if category == "rate_limited"
                else "A payment card is required on your OnlyFans account to claim free trials. Add a payment card on OnlyFans and try again."
                if category == "card_required"
                else "OnlyFans explicitly requested account/age verification."
                if category == "verification"
                else "OnlyFans returned an unrecognized HTTP 400."
            )
            return (428 if category == "verification" else 422), {
                "ok": False,
                "inconclusive": True,
                "category": category,
                "kept": True,
                "message": self._format_400_message(error, payload, fallback),
                "stats": self.stats(),
            }
        return 502, {
            "ok": False,
            "upstreamStatus": int(status or 0),
            "message": error or "Trial check failed",
        }

    def claim_trial(self, code):
        code = str(code or "").strip()
        with self.lock:
            real_code = self.token_to_code.get(code, code)
            url = self.code_to_url.get(real_code)
            record = dict(self.records.get(url, {})) if url else {}
        if not url:
            return 404, {"ok": False, "message": "Trial not found"}

        status, payload, error = self.callbacks["claim_url"](url)
        if status == 200:
            creator_key = str(
                record.get("username") or record.get("user_id") or ""
            ).lower()
            username = str(record.get("username") or "").lower()
            user_id = str(record.get("user_id") or "")
            with self.lock:
                if creator_key:
                    self.claimed_creators.add(creator_key)
                if username:
                    self.subscribed_usernames.add(username)
                if user_id:
                    self.subscribed_ids.add(user_id)
                if url in self.records:
                    self.records[url]["already_subscribed"] = True
                self._rebuild_locked()
            user = payload.get("user") if isinstance(payload, dict) else {}
            user = user if isinstance(user, dict) else {}
            return 200, {
                "ok": True,
                "message": "Subscribed successfully",
                "expiresAt": user.get("subscribedByExpireDate"),
                "stats": self.stats(),
            }
        if status in (400, 404, 410, 429) or (error and "too many requests" in str(error).lower()):
            category = self._classify_400(status, payload, error)
            if category == "invalid":
                self._remove_url(url)
                return 410, {
                    "ok": False,
                    "invalid": True,
                    "message": "Invalid trial removed from catalog",
                    "stats": self.stats(),
                }
            fallback = (
                "Too many requests. Wait 10 seconds between subscription requests."
                if category == "rate_limited"
                else "A payment card is required on your OnlyFans account to claim free trials. Add a payment card on OnlyFans and try again."
                if category == "card_required"
                else "OnlyFans explicitly requested account/age verification."
                if category == "verification"
                else "OnlyFans returned an unrecognized HTTP 400."
            )
            return (428 if category == "verification" else 422), {
                "ok": False,
                "inconclusive": True,
                "category": category,
                "kept": True,
                "message": self._format_400_message(error, payload, fallback),
                "stats": self.stats(),
            }
        return 502, {
            "ok": False,
            "upstreamStatus": int(status or 0),
            "message": error or "Subscription failed",
        }

    def _remove_url(self, url):
        try:
            self.callbacks["remove_url"](url)
        finally:
            try:
                self.callbacks["delete_cached_url"](url)
            except Exception:
                pass
        with self.lock:
            record = self.records.pop(url, None)
            if record is not None:
                self.total_txt_links = max(0, self.total_txt_links - 1)
                real_code = str(record.get("code") or "")
                tok = self.code_to_token.pop(real_code, None)
                if tok:
                    self.token_to_code.pop(tok, None)
            self._rebuild_locked()


class _TrialsHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, backend, token, html):
        super().__init__(address, handler)
        self.backend = backend
        self.token = token
        self.html = html


class _TrialsHandler(BaseHTTPRequestHandler):
    server_version = f"OnlySnapTrials/{APP_VERSION}"

    def log_message(self, _format, *_args):
        return

    def _queries(self):
        return parse_qs(urlparse(self.path).query)

    def _authorized(self):
        query_token = self._queries().get("token", [""])[0]
        header_token = self.headers.get("X-OnlySnap-Token", "")
        return secrets.compare_digest(
            str(query_token or header_token),
            str(self.server.token),
        )

    def _security_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")

    def _json(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self._security_headers()
        self.end_headers()
        self.wfile.write(data)

    def _body_json(self):
        try:
            length = min(int(self.headers.get("Content-Length", "0")), 1_000_000)
            raw = self.rfile.read(length)
            value = json.loads(raw.decode("utf-8")) if raw else {}
            return value if isinstance(value, dict) else {}
        except Exception:
            return {}

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/":
            if not self._authorized():
                return self._json(403, {"ok": False, "message": "Forbidden"})
            data = self.server.html.replace(
                "__ONLYSNAP_TOKEN__", self.server.token
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; "
                "style-src 'self' 'unsafe-inline'; "
                "script-src 'self' 'unsafe-inline' blob:; worker-src 'self' blob:",
            )
            self._security_headers()
            self.end_headers()
            self.wfile.write(data)
            return

        if not self._authorized():
            return self._json(403, {"ok": False, "message": "Forbidden"})

        if parsed.path == "/api/catalog":
            query = self._queries()
            try:
                page = int(query.get("page", ["1"])[0])
            except ValueError:
                page = 1
            search = query.get("search", [""])[0]
            return self._json(
                200,
                self.server.backend.catalog(search=search, page=page),
            )

        if parsed.path.startswith("/api/avatar/"):
            username = unquote(parsed.path[len("/api/avatar/") :])
            content_type, content = self.server.backend.avatar(username)
            if not content:
                return self._json(404, {"ok": False, "message": "No avatar"})
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "private, max-age=21600, immutable")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(content)
            return

        return self._json(404, {"ok": False, "message": "Not found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        if not self._authorized():
            return self._json(403, {"ok": False, "message": "Forbidden"})
        body = self._body_json()

        if parsed.path == "/api/reload":
            return self._json(200, {"ok": True, **self.server.backend.reload()})
        if parsed.path == "/api/profiles":
            result = self.server.backend.hydrate_profiles(
                body.get("usernames") or []
            )
            return self._json(200, {"ok": True, **result})
        if parsed.path == "/api/trials/check":
            status, payload = self.server.backend.check_trial(body.get("code"))
            return self._json(status, payload)
        if parsed.path == "/api/trials/claim":
            status, payload = self.server.backend.claim_trial(body.get("code"))
            return self._json(status, payload)
        return self._json(404, {"ok": False, "message": "Not found"})


class FreeTrialsWebHandle:
    def __init__(self, server, backend, url):
        self.server = server
        self.backend = backend
        self.url = url
        self.thread = threading.Thread(
            target=server.serve_forever,
            name="OnlySnapFreeTrialsWeb",
            daemon=True,
        )
        self.thread.start()

    def open_browser(self):
        return bool(webbrowser.open(self.url, new=2, autoraise=True))

    def update_subscriptions(self, subscriptions):
        self.backend.update_subscriptions(subscriptions or [])

    def shutdown(self):
        self.server.shutdown()
        self.server.server_close()


_ACTIVE_HANDLE = None
_ACTIVE_LOCK = threading.Lock()


def launch_free_trials_web(callbacks, subscriptions=None, open_browser=True):
    """Start or reuse a localhost-only browser UI."""
    global _ACTIVE_HANDLE
    with _ACTIVE_LOCK:
        if _ACTIVE_HANDLE is None or not _ACTIVE_HANDLE.thread.is_alive():
            html_path = Path(__file__).with_name("OnlyFansTrialsWebUI.html")
            html = html_path.read_text(encoding="utf-8")
            token = secrets.token_urlsafe(32)
            backend = FreeTrialsWebBackend(callbacks, subscriptions or [])
            server = _TrialsHTTPServer(
                ("127.0.0.1", 0),
                _TrialsHandler,
                backend,
                token,
                html,
            )
            port = int(server.server_address[1])
            url = f"http://127.0.0.1:{port}/?token={quote(token)}"
            _ACTIVE_HANDLE = FreeTrialsWebHandle(server, backend, url)
        else:
            _ACTIVE_HANDLE.update_subscriptions(subscriptions or [])
        opened = _ACTIVE_HANDLE.open_browser() if open_browser else False
        return _ACTIVE_HANDLE, opened


def graphical_session_available():
    if os.name == "nt" or sys_platform() == "darwin":
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def sys_platform():
    import sys

    return sys.platform
