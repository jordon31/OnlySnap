"""Use the production sync functions with fake data and an isolated destination."""

import ast
from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime as dt
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlparse


SITE = Path(__file__).resolve().parents[1] / "Site"
sys.path.insert(0, str(SITE))
from OnlySnapLocalMedia import LocalPostIndex
from OnlySnapSync import POST_GROUPS, SyncReport, SyncRun, ScanStopped, active_run, completed_file, media_failure, read_catalog, valid_posts, write_catalog


# Importing the complete engine accesses real configuration. Select only sync code.
NAMES = {
    "DownloadManager", "load_post_catalog", "_fetch_all_post_pages", "_payload_list",
    "download_media", "download_public_files", "download_extra", "collect_highlight_tasks",
    "get_direct_media_url", "get_media_dedupe_keys", "claim_unique_media",
    "dedupe_container_media", "is_paid_post", "clean_filename",
}
TREE = ast.parse((SITE / "OnlyFans.py").read_text(encoding="utf-8"))
CODE = compile(ast.Module(body=[
    n for n in TREE.body if isinstance(n, (ast.ClassDef, ast.FunctionDef)) and n.name in NAMES
], type_ignores=[]), "OnlyFans.py", "exec")


def sample(mid, kind="photo"):
    return {"id": mid, "canView": True, "type": kind,
            "files": {"full": {"url": f"https://example.invalid/{mid}"}}}


class SyncTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        self.creator = root / "example"
        self.cache = root / "cache" / "profile_1" / "cache_1.json"
        self.settings = {"disable_download_post_with_txt": True, "download_tagged_posts": False,
                         "merge_tagged_media": False, "disable_cover_highlights": False,
                         "disable_folder_highlights": False}
        self.posts = {group: [] for group in POST_GROUPS}
        self.count = 1
        self.writes = []
        self.logs = []
        self.progress = []

        def fake_api(path, **kwargs):
            if path == "/users/1":
                return {"mediasCount": self.count}
            return self.posts[path.rsplit("/", 1)[-1]]

        def fake_file(source, dest, *args, **kwargs):
            self.writes.append(Path(dest).name)
            Path(dest).parent.mkdir(parents=True, exist_ok=True)
            Path(dest).write_bytes(b"fixture")
            return 200

        self.ns = dict(globals(), CACHE_DIR=str(root / "cache"), _profile_cache_lock=threading.RLock(),
                       api_request=Mock(side_effect=fake_api), NUM_THREADS=4, _global_stop=False,
                       validate_directory=lambda *a: None, download_root=lambda: str(root),
                       get_user_info=lambda _: {"id": 1, "name": "Example", "username": "example"},
                       profile_directory=lambda: str(self.creator), load_config=lambda: {"settings": self.settings},
                       get_year_folder=lambda *a: "2026", apply_text_watermark=lambda *a: None,
                       assure_dir=lambda path: Path(path).mkdir(parents=True, exist_ok=True),
                       cleanup_stale_download_temps=lambda *a: {"files": 0, "dirs": 0},
                       get_all_stories=list, get_all_highlights=list, get_all_chats=list,
                       get_fresh_media_data=Mock(return_value=None), download_file=fake_file,
                       download_drm_video=Mock(return_value=False), print=self.logs.append)
        exec(CODE, self.ns)

    def sync(self):
        self.logs.clear()
        self.progress.clear()
        self.writes.clear()
        manager = self.ns["DownloadManager"](self.logs.append)
        manager.run_mass_download("example", lambda *event: self.progress.append(event))
        return manager

    def test_returning_to_account_checks_disk_and_only_replaces_deleted_file(self):
        self.posts["photos"] = [{"id": 3, "media": [sample(1), sample(2)]}]
        self.assertFalse(self.sync().failure_summary)
        self.assertCountEqual(self.writes, ["1.jpg", "2.jpg"])
        self.assertEqual(self.ns["api_request"].call_count, 5)
        self.ns["api_request"].reset_mock()
        self.settings["custom_filename_prefix"] = "new"
        self.assertFalse(self.sync().failure_summary)
        self.assertEqual(self.ns["api_request"].call_count, 1)
        self.assertEqual(self.writes, [])
        self.assertIn("- Already present: 2", self.logs)
        (self.creator / "Media/!Photos/2026/1.jpg").unlink()
        self.assertFalse(self.sync().failure_summary)
        self.assertEqual(self.writes, ["new_1.jpg"])
        self.assertIn("- Already present: 1", self.logs)
        self.assertIn("- New files downloaded: 1", self.logs)

    def test_existing_files_share_config_and_destination_only_for_one_run(self):
        from OnlySnapPaths import creator_directory, download_directory
        site = self.creator.parent / "Site"
        config_path = site / "Configs/OnlyFans/Config.json"
        config_path.parent.mkdir(parents=True)
        settings = dict(self.settings, download_directory=str(self.creator.parent),
                        use_month_numbers=False, use_month_names=False, no_year_folders=False,
                        thread_workers_count=2)
        config_path.write_text(json.dumps({"settings": settings}), encoding="utf-8")
        self.ns.update(BASE_DIR=str(site), creator_directory=creator_directory,
                       download_directory=download_directory)
        names = {"load_config", "download_root", "profile_directory", "get_year_folder", "save_config"}
        exec(compile(ast.Module(body=[node for node in TREE.body
                                     if isinstance(node, ast.FunctionDef) and node.name in names],
                                type_ignores=[]), "OnlyFans.py", "exec"), self.ns)
        self.count = 100
        self.posts["photos"] = [{"id": 5, "postedAtPrecise": "1654000000",
                                 "media": [sample(n) for n in range(1, 101)]}]
        folder = self.creator / "Media/!Photos/2022"
        folder.mkdir(parents=True)
        for n in range(1, 101):
            (folder / f"{n}.jpg").write_bytes(b"existing")

        calls = []
        original_open, original_read = open, Path.read_text
        def watch_open(path, *args, **kwargs):
            if isinstance(path, (str, Path)) and Path(path) == config_path:
                calls.append("open")
            return original_open(path, *args, **kwargs)
        def watch_read(path, *args, **kwargs):
            if path == config_path:
                calls.append("read_text")
            return original_read(path, *args, **kwargs)
        pools = self.ns["ThreadPoolExecutor"] = Mock(wraps=ThreadPoolExecutor)
        with patch("builtins.open", watch_open), patch.object(Path, "read_text", watch_read):
            self.assertFalse(self.sync().failure_summary)
        self.assertIn("- Already present: 100", self.logs)
        self.assertEqual(self.writes, [])
        self.assertEqual(len(calls), 2)
        self.assertEqual(pools.call_args.kwargs["max_workers"], 2)
        self.assertIsNone(active_run.get())
        settings["thread_workers_count"] = 4
        self.ns["save_config"]({"settings": settings})
        self.assertFalse(self.sync().failure_summary)
        self.assertEqual(pools.call_args.kwargs["max_workers"], 4)
        self.assertTrue(any("cached catalog" in msg for msg in self.logs))
        self.assertIsNone(active_run.get())

    def test_thread_limit_handles_old_invalid_settings(self):
        for value in (0, -1, 21, True, None, "20"):
            self.assertEqual(SyncRun({"settings": {"thread_workers_count": value}}, "", "").workers, 5)

    def test_stop_on_first_or_last_page_never_publishes_or_starts_followup_work(self):
        self.count = 101
        saved = {"post_count": 1, **self.posts}
        write_catalog(self.cache, saved)
        original = self.cache.read_bytes()
        for stop_at in ("photos", "streams"):
            manager = self.ns["DownloadManager"](self.logs.append)
            manager.force_full_scan = True
            seen = []
            def fetch(endpoint, **kwargs):
                if endpoint == "/users/1":
                    return {"mediasCount": self.count}
                group = endpoint.rsplit("/", 1)[-1]
                seen.append(group)
                if group == stop_at:
                    manager.stop_requested = True
                if group == "photos" and len(seen) == 1:
                    return {"list": [{"id": 5}], "hasMore": True, "tailMarker": "old"}
                if group == "photos":
                    return {"list": [{"id": 4}], "hasMore": False}
                return []
            self.ns["api_request"] = fetch
            self.ns["download_public_files"] = Mock(return_value=[])
            manager.run_mass_download("example", lambda *event: self.progress.append(event))
            self.assertEqual(seen[-1], stop_at)
            self.assertEqual(seen.count(stop_at), 1)
            self.assertFalse(manager.failure_summary)
            self.assertFalse(manager.force_full_scan)
            self.assertEqual(self.progress[-1][-1], "Stopped")
            self.assertEqual(self.cache.read_bytes(), original)
            self.ns["download_public_files"].assert_not_called()
            self.assertIsNone(active_run.get())

    def test_cancel_before_file_replace_leaves_no_temporary_file(self):
        write_catalog(self.cache, {"post_count": 1})
        with self.assertRaises(ScanStopped):
            write_catalog(self.cache, {"post_count": 2}, cancelled=lambda: True)
        self.assertEqual(read_catalog(self.cache), {"post_count": 1})
        self.assertEqual(list(self.cache.parent.iterdir()), [self.cache])

    def test_failed_protected_post_does_not_replace_story_or_claim_completion(self):
        post = sample(10, "video")
        post["files"] = {"drm": {"manifest": {"dash": "https://example.invalid/synthetic.mpd"}}}
        self.posts["videos"] = [{"id": 3, "media": [post]}]
        self.ns["get_all_stories"] = lambda: [{"media": [sample(10, "video")]}]
        with self.assertLogs(level="ERROR") as captured:
            manager = self.sync()
        self.assertNotIn("example.invalid", str(captured.output))
        self.assertEqual(self.writes, ["10.mp4"])
        self.assertTrue((self.creator / "Media/Stories/10.mp4").exists())
        self.assertIn("1 failed (1 DRM)", manager.failure_summary)
        self.assertEqual(self.progress[-1], (1, 2, "Incomplete"))
        with self.assertLogs(level="ERROR"):
            self.assertTrue(self.sync().failure_summary)
        self.assertEqual(self.writes, [])
        self.assertIn("- Already present: 1", self.logs)
        self.assertIn("- Failed: 1 (1 DRM)", self.logs)
        self.assertFalse(any("up to date" in line for line in self.logs))
        self.assertEqual(self.ns["api_request"].call_count, 6)

    def test_existing_post_does_not_call_any_remote_media_handler(self):
        post = sample(42, "video")
        post["files"] = {"drm": {"manifest": {"dash": "https://example.invalid/a.mpd"}}}
        self.posts["videos"] = [{"id": 3, "media": [post]}]
        target = self.creator / "Media/!Videos/2024/01/old_42.mp4"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"local")
        self.assertFalse(self.sync().failure_summary)
        self.ns["get_fresh_media_data"].assert_not_called()
        self.ns["download_drm_video"].assert_not_called()
        self.assertIn("- Already present: 1", self.logs)
        self.assertEqual(self.progress[-1], (1, 1, "Completed"))

    def test_incremental_update_keeps_existing_protected_file_in_cached_tail_local(self):
        videos = [{"id": n, "media": [sample(n, "video")]} for n in range(6, 0, -1)]
        videos[-1]["media"][0]["files"] = {"drm": {"manifest": {"dash": "https://example.invalid/a.mpd"}}}
        folder = self.creator / "Media/!Videos/2026"
        folder.mkdir(parents=True)
        for post in videos:
            (folder / f'{post["id"]}.mp4').write_bytes(b"existing")
        write_catalog(self.cache, {**self.posts, "videos": videos, "post_count": 6})
        self.count = 7
        self.posts["photos"] = [{"id": 7, "media": [sample(7)]}]
        self.posts["videos"] = {"list": videos[:5], "hasMore": True, "tailMarker": "older"}

        self.assertFalse(self.sync().failure_summary)
        self.assertTrue(any("Incremental scan" in line for line in self.logs))
        self.assertEqual(self.writes, ["7.jpg"])
        self.assertIn("- Already present: 6", self.logs)
        self.assertEqual(read_catalog(self.cache)["videos"], videos)
        self.assertEqual((folder / "1.mp4").read_bytes(), b"existing")
        self.ns["get_fresh_media_data"].assert_not_called()
        self.ns["download_drm_video"].assert_not_called()

    def test_count_change_and_bad_page_preserve_previous_catalog_until_complete(self):
        load = self.ns["load_post_catalog"]
        old = load("1")
        self.count = 2
        self.posts["photos"] = [{"id": 4}]
        self.posts["streams"] = {"error": 500}
        with self.assertRaises(ValueError):
            load("1")
        self.assertEqual(read_catalog(self.cache), old)
        self.posts["streams"] = []
        self.assertEqual(load("1")["photos"], [{"id": 4}])
        self.assertEqual(read_catalog(self.cache)["post_count"], 2)
        self.cache.write_text("{", encoding="utf-8")
        with self.assertLogs(level="WARNING"):
            self.assertEqual(load("1")["photos"], [{"id": 4}])
        self.assertEqual(read_catalog(self.cache)["post_count"], 2)

    def test_failed_write_preserves_old_catalog_and_removes_temporary_file(self):
        write_catalog(self.cache, {"post_count": 1})
        with patch("OnlySnapSync.os.replace", side_effect=OSError):
            with self.assertRaises(OSError):
                write_catalog(self.cache, {"post_count": 2})
        self.assertEqual(read_catalog(self.cache), {"post_count": 1})
        self.assertEqual(list(self.cache.parent.iterdir()), [self.cache])

    def test_broken_pagination_cannot_publish_half_a_catalog(self):
        page = {"list": [{"id": 8}], "hasMore": True, "tailMarker": "same"}
        for bad in (object(), page, {"list": [], "hasMore": True}, [None], [{"media": None}]):
            self.ns["_api_request_once"] = Mock(side_effect=[page, bad])
            with self.assertRaises(ValueError):
                self.ns["_fetch_all_post_pages"]("fake", {})

    def test_existing_file_without_a_source_still_counts_as_local(self):
        post = sample(10, "video")
        post["files"] = {"full": None}
        self.posts["videos"] = [{"id": 3, "media": [post]}]
        target = self.creator / "Media/!Videos/2026/10.mp4"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"fixture")
        self.assertFalse(self.sync().failure_summary)
        self.assertEqual(self.writes, [])
        self.assertIn("- Already present: 1", self.logs)
        target.unlink()
        with self.assertLogs(level="ERROR"):
            self.assertTrue(self.sync().failure_summary)
        self.assertEqual(self.writes, [])

    def test_malformed_highlights_do_not_block_regular_posts(self):
        self.ns["get_all_highlights"] = lambda: [{"id": 1}, {"id": 2}, {"id": 3}]
        item = sample(5)
        item["files"]["source"] = None
        self.ns["get_highlight_details_API"] = Mock(side_effect=[
            {}, TimeoutError(), {"stories": [{"media": [item]}]}])
        self.posts["photos"] = [{"id": 1, "media": [sample(6)]}]
        with self.assertLogs(level="ERROR"):
            manager = self.sync()
        self.assertCountEqual(self.writes, ["5.jpg", "6.jpg"])
        self.assertIn("2 highlight collections unavailable", manager.failure_summary)
        self.assertEqual(self.progress[-1][-1], "Incomplete")

    def test_public_and_highlight_tasks_are_counted_once_including_existing_files(self):
        self.ns["get_user_info"] = lambda _: {"id": 1, "username": "example", "name": "Example",
                                               "avatar": "https://example.invalid/avatar.jpg"}
        self.ns["get_all_highlights"] = lambda: [{"id": i, "cover": "cover"} for i in [3, 4]]
        details = self.ns["get_highlight_details_API"] = Mock(return_value={
            "stories": [{"media": [sample(4), {**sample(5), "canView": False}]}]})
        self.assertFalse(self.sync().failure_summary)
        self.assertEqual(details.call_count, 2)
        self.assertCountEqual(self.writes, ["avatar.jpg", "!cover.jpg", "4.jpg"])
        self.assertIn("- New files downloaded: 3", self.logs)
        self.assertFalse(self.sync().failure_summary)
        self.assertEqual(self.writes, [])
        self.assertIn("- Already present: 3", self.logs)
        self.assertEqual(self.progress[-1], (3, 3, "Completed"))

    def test_explicit_refusal_is_not_retried_or_logged_verbatim(self):
        post = sample(10, "video")
        post["files"] = {"drm": {"manifest": {"dash": "https://example.invalid/synthetic.mpd"}}}
        self.posts["videos"] = [{"id": 3, "media": [post]}]
        response = Mock(status_code=400)
        response.json.return_value = {"error": "upstream_refused", "code": 403, "info": "do-not-log"}
        def denied(*args):
            media_failure.service_response(response)
            return False
        self.ns["download_drm_video"].side_effect = denied
        with self.assertLogs(level="ERROR") as captured:
            self.assertTrue(self.sync().failure_summary)
        self.ns["download_drm_video"].assert_called_once()
        self.assertIn("reason=upstream_refused http=403", str(captured.output))
        self.assertNotIn("do-not-log", str(captured.output))

    def test_service_response_keeps_only_safe_status_and_category(self):
        for status, expected, refused in [(401, "access_denied", True), (429, "rate_limited", True),
                                           (503, "service_error", False)]:
            with self.subTest(status=status):
                response = Mock(status_code=status)
                response.json.side_effect = ValueError("private message")
                media_failure.service_response(response)
                self.assertEqual(media_failure.refused, refused)
                self.assertEqual(media_failure.reason, f"{expected} http={status}")

    def test_safe_diagnostics_do_not_mix_threads_or_accept_untrusted_text(self):
        media_failure.set("access_denied", 403)
        def another_file():
            initial = media_failure.reason
            media_failure.set("untrusted string", "fake-private-value")
            return initial, media_failure.reason
        with ThreadPoolExecutor(max_workers=1) as pool:
            self.assertEqual(pool.submit(another_file).result(), ("unknown", "unknown"))
        self.assertEqual(media_failure.reason, "access_denied http=403")


if __name__ == "__main__":
    unittest.main()
