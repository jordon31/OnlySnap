"""Exercise the real catalog and pagination code against an offline creator feed."""

import ast
from copy import deepcopy
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch


SITE = Path(__file__).resolve().parents[1] / "Site"
sys.path.insert(0, str(SITE))
from OnlySnapSync import POST_GROUPS, read_catalog, valid_posts, write_catalog


# The engine's module-level setup reads the user's configuration. Select only
# the request preparation, pagination and catalog entry points, as in test_sync.
FUNCTIONS = {
    "_is_post_collection_endpoint", "_prepare_api_params", "_payload_list",
    "_fetch_all_post_pages", "api_request", "load_post_catalog",
}
SOURCE = SITE / "OnlyFans.py"
TREE = ast.parse(SOURCE.read_text(encoding="utf-8"))
CODE = compile(ast.Module(body=[
    node for node in TREE.body if isinstance(node, ast.FunctionDef) and node.name in FUNCTIONS
], type_ignores=[]), str(SOURCE), "exec")


def photo(number):
    return {
        "id": number, "postedAtPrecise": str(1700000000 + number),
        "media": [{"id": 10000 + number, "type": "photo", "canView": True}],
    }


class IncrementalCatalogTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.feed = {group: [] for group in POST_GROUPS}
        self.feed["photos"] = [photo(i) for i in range(350, 0, -1)]
        self.pages = []
        self.profile_requests = 0
        self.legacy_lists = False
        self.bad_pages = {}
        self.fail_pages = set()
        self.ns = dict(globals(), CACHE_DIR=str(self.root / "account_1"),
                       _profile_cache_lock=threading.RLock(),
                       _api_request_once=self.request, print=lambda *args: None)
        exec(CODE, self.ns)

    @property
    def cache(self):
        return Path(self.ns["CACHE_DIR"]) / "profile_42" / "cache_42.json"

    @property
    def journal(self):
        return self.cache.with_suffix(".scan.jsonl")

    def media_count(self):
        return len({item["id"] for posts in self.feed.values()
                    for post in posts for item in post["media"]})

    def request(self, endpoint, params, postdata=None):
        self.assertIsNone(postdata)
        if endpoint == "/users/42":
            self.profile_requests += 1
            return {"mediasCount": self.media_count()}
        group = endpoint.rsplit("/", 1)[-1]
        self.assertEqual(endpoint, f"/users/42/posts/{group}")
        self.assertEqual(int(params["limit"]), 100)
        self.assertEqual(params["order"], "publish_date_desc")
        before = params.get("beforePublishTime")
        posts = self.feed[group]
        offset = 0
        if before is not None:
            offset = next(i + 1 for i, post in enumerate(posts)
                          if post["postedAtPrecise"] == str(before))
        page = (group, offset)
        self.pages.append(page)
        self.assertLess(len(self.pages), 40, "pagination failed to terminate")
        if page in self.fail_pages:
            raise ConnectionError("simulated interrupted scan")
        if page in self.bad_pages:
            return deepcopy(self.bad_pages[page])
        batch = posts[offset:offset + 100]
        if self.legacy_lists:
            return deepcopy(batch)
        return {"list": deepcopy(batch), "hasMore": offset + len(batch) < len(posts),
                "tailMarker": batch[-1]["postedAtPrecise"] if batch else None}

    def load(self, **kwargs):
        self.pages.clear()
        self.profile_requests = 0
        return self.ns["load_post_catalog"]("42", **kwargs)

    def check_feed(self, catalog):
        self.assertEqual(catalog["post_count"], self.media_count())
        for group in POST_GROUPS:
            self.assertEqual(catalog[group], self.feed[group])
        self.assertEqual(read_catalog(self.cache), catalog)

    def test_first_scan_reads_every_page_and_all_groups(self):
        self.check_feed(self.load())
        self.assertEqual([offset for group, offset in self.pages if group == "photos"],
                         [0, 100, 200, 300])
        self.assertEqual({group for group, _ in self.pages}, set(POST_GROUPS))

    def test_only_matching_profile_with_a_valid_count_can_skip_the_profile_request(self):
        self.check_feed(self.load(profile_info={"id": 42, "mediasCount": "350"}))
        self.assertEqual(self.profile_requests, 0)
        for info in ({"id": 42}, {"id": 43, "mediasCount": 350}, {"mediasCount": 350}):
            with self.subTest(profile=info):
                self.check_feed(self.load(profile_info=info))
                self.assertEqual(self.profile_requests, 1)

    def test_legacy_arrays_use_the_last_post_timestamp_as_cursor(self):
        self.legacy_lists = True
        self.check_feed(self.load())
        self.assertIn(("photos", 300), self.pages)
        self.feed["photos"].insert(0, photo(351))
        self.check_feed(self.load())
        self.assertNotIn(("photos", 300), self.pages)

    def test_new_photo_reuses_older_pages_without_duplicates(self):
        self.load()
        self.feed["photos"].insert(0, photo(351))
        self.check_feed(self.load())
        self.assertCountEqual(self.pages, [(group, 0) for group in POST_GROUPS])

    def test_short_wrapped_page_without_flags_continues_using_timestamp(self):
        self.bad_pages[("photos", 0)] = {"list": self.feed["photos"][:50]}
        self.check_feed(self.load())
        self.assertIn(("photos", 50), self.pages)

    def test_exact_multiple_legacy_array_may_end_with_an_empty_page(self):
        self.legacy_lists = True
        self.feed["photos"] = self.feed["photos"][:300]
        self.check_feed(self.load())
        self.assertIn(("photos", 300), self.pages)

    def test_more_than_one_new_page_follows_cursor_until_overlap(self):
        self.load()
        self.feed["photos"][:0] = [photo(i) for i in range(475, 350, -1)]
        self.check_feed(self.load())
        self.assertIn(("photos", 100), self.pages)
        self.assertNotIn(("photos", 300), self.pages)

    def test_one_post_with_several_media_counts_each_new_item(self):
        self.load()
        post = photo(351)
        post["media"].extend(photo(i)["media"][0] for i in (352, 353))
        self.feed["photos"].insert(0, post)
        self.check_feed(self.load())
        self.assertNotIn(("photos", 300), self.pages)

    def test_one_post_listed_in_two_categories_does_not_inflate_the_delta(self):
        self.load()
        mixed = photo(351)
        mixed["media"].append({"id": 10352, "type": "video", "canView": True})
        for group in ("photos", "videos"):
            self.feed[group].insert(0, deepcopy(mixed))
        self.check_feed(self.load())
        self.assertNotIn(("photos", 300), self.pages)

    def test_the_same_creator_has_separate_catalogs_per_account(self):
        self.load()
        original = self.cache.read_bytes()
        first_feed = self.feed["photos"]
        self.ns["CACHE_DIR"] = str(self.root / "account_2")
        self.feed["photos"] = [photo(i) for i in range(850, 500, -1)]
        self.check_feed(self.load())
        self.assertIn(("photos", 300), self.pages)
        self.ns["CACHE_DIR"] = str(self.root / "account_1")
        self.assertEqual(self.cache.read_bytes(), original)
        self.feed["photos"] = first_feed
        self.check_feed(self.load())
        self.assertNotIn(("photos", 300), self.pages)

    def test_deleted_post_is_removed_from_the_catalog(self):
        self.load()
        del self.feed["photos"][278]
        self.check_feed(self.load())

    def test_growth_that_masks_a_deep_deletion_requires_reconciliation(self):
        self.load()
        del self.feed["photos"][320]
        self.feed["photos"][:0] = [photo(352), photo(351)]
        self.check_feed(self.load())
        self.assertIn(("photos", 300), self.pages)
        self.assertEqual(len(self.pages), len(set(self.pages)))

    def test_multiple_partial_groups_resume_their_own_cursors_on_mismatch(self):
        self.feed["videos"] = [photo(i) for i in range(750, 350, -1)]
        self.load()
        del self.feed["videos"][311]
        self.feed["photos"][:0] = [photo(752), photo(751)]
        previous = self.cache.read_bytes()
        self.bad_pages[("videos", 200)] = {"error": 500}
        with self.assertRaises(ValueError):
            self.load()
        self.assertEqual(self.cache.read_bytes(), previous)
        self.bad_pages.clear()
        self.check_feed(self.load())
        self.assertIn(("photos", 300), self.pages)
        self.assertIn(("videos", 300), self.pages)
        self.assertEqual(len(self.pages), len(set(self.pages)))

    def test_moved_post_is_not_duplicated_in_the_retained_tail(self):
        self.load()
        moved = self.feed["photos"].pop(310)
        self.feed["photos"][:0] = [photo(351), moved]
        self.check_feed(self.load())
        self.assertIn(("photos", 300), self.pages)

    def test_first_page_replacement_with_unchanged_count(self):
        original = self.load()
        del self.feed["photos"][5]
        self.feed["photos"].insert(0, photo(351))
        with patch("OnlySnapCatalog.time.time", return_value=original["last_checked"] + 60):
            self.assertEqual(self.load()["photos"], original["photos"])
            self.assertEqual(self.pages, [])
        with patch("OnlySnapCatalog.time.time", return_value=original["last_checked"] + 960):
            self.check_feed(self.load())

    def test_periodic_full_scan_catches_deep_changes_after_recent_updates(self):
        first = self.load()["last_full_scan"]
        self.feed["photos"].insert(0, photo(351))
        with patch("OnlySnapCatalog.time.time", return_value=first + 6 * 86400):
            self.check_feed(self.load())
            self.assertNotIn(("photos", 300), self.pages)
        self.feed["photos"][308]["media"][0]["id"] = 99999
        with patch("OnlySnapCatalog.time.time", return_value=first + 8 * 86400):
            self.check_feed(self.load())
            self.assertIn(("photos", 300), self.pages)

    def test_force_full_picks_up_deep_changes_at_the_same_count(self):
        self.load()
        self.feed["photos"][308]["media"][0]["id"] = 99999
        self.check_feed(self.load(force_full=True))
        self.assertIn(("photos", 300), self.pages)

    def test_configured_full_scan_deadline_applies_to_migrated_catalog(self):
        write_catalog(self.cache, {"post_count": 350, **self.feed})
        first = self.load(full_scan_days=2)
        self.assertNotIn(("photos", 300), self.pages)
        with patch("OnlySnapCatalog.time.time", return_value=first["last_checked"] + 86400):
            self.check_feed(self.load(full_scan_days=2))
            self.assertNotIn(("photos", 300), self.pages)
        with patch("OnlySnapCatalog.time.time", return_value=first["last_checked"] + 2 * 86400):
            self.check_feed(self.load(full_scan_days=2))
            self.assertIn(("photos", 300), self.pages)

    def test_incomplete_page_never_replaces_the_last_complete_catalog(self):
        self.load()
        original = self.cache.read_bytes()
        self.feed["photos"][:0] = [photo(i) for i in range(475, 350, -1)]
        for bad in ({"error": 500}, {"list": [], "hasMore": True}, {"list": [], "hasMore": False},
                    {"list": self.feed["photos"][:100], "hasMore": False},
                    {"list": [{}], "hasMore": False},
                    {"list": [{"media": None}], "hasMore": False}):
            with self.subTest(page=bad):
                self.bad_pages[("photos", 100)] = bad
                with self.assertRaises(ValueError):
                    self.load()
                self.assertEqual(self.cache.read_bytes(), original)
        self.bad_pages.clear()
        self.check_feed(self.load())

    def test_bad_remote_count_keeps_the_last_complete_catalog(self):
        self.load()
        original = self.cache.read_bytes()
        for value in (None, True, -1, "invalid"):
            with self.subTest(value=value), patch.object(self, "media_count", return_value=value):
                with self.assertRaises(ValueError):
                    self.load()
                self.assertEqual(self.pages, [])
                self.assertEqual(self.cache.read_bytes(), original)

    def test_repeated_page_with_stalled_cursor_never_publishes_partial_data(self):
        self.load()
        original = self.cache.read_bytes()
        self.feed["photos"][:0] = [photo(i) for i in range(575, 350, -1)]
        first = self.feed["photos"][:100]
        self.bad_pages[("photos", 100)] = {
            "list": first, "tailMarker": first[-1]["postedAtPrecise"], "hasMore": True,
        }
        with self.assertRaises(ValueError):
            self.load()
        self.assertEqual(self.cache.read_bytes(), original)

    def test_catalog_from_previous_version_survives_an_update(self):
        write_catalog(self.cache, {"post_count": 350, **self.feed})
        self.feed["photos"].insert(0, photo(351))
        self.check_feed(self.load())
        self.assertNotIn(("photos", 300), self.pages)
        self.feed["photos"].insert(0, photo(352))
        self.check_feed(self.load())
        self.assertNotIn(("photos", 300), self.pages)

    def test_interrupted_full_scan_resumes_from_journal(self):
        self.fail_pages.add(("photos", 200))
        with self.assertRaises(ConnectionError):
            self.load()
        self.assertFalse(self.cache.exists())
        self.assertTrue(self.journal.exists())
        self.assertEqual(self.pages[-1], ("photos", 200))
        self.fail_pages.clear()
        self.check_feed(self.load())
        self.assertNotIn(("photos", 0), self.pages)
        self.assertNotIn(("photos", 100), self.pages)
        self.assertIn(("photos", 200), self.pages)
        self.assertFalse(self.journal.exists())

    def test_journal_is_discarded_when_profile_count_changes(self):
        self.fail_pages.add(("photos", 200))
        with self.assertRaises(ConnectionError):
            self.load()
        self.fail_pages.clear()
        self.feed["photos"].insert(0, photo(351))
        self.check_feed(self.load())
        self.assertIn(("photos", 0), self.pages)
        self.assertFalse(self.journal.exists())

    def test_torn_journal_tail_is_dropped_before_resuming(self):
        self.fail_pages.add(("photos", 200))
        with self.assertRaises(ConnectionError):
            self.load()
        self.fail_pages.clear()
        with self.journal.open("a", encoding="utf-8") as target:
            target.write('{"group":"photos","query":')
        self.check_feed(self.load())
        self.assertNotIn(("photos", 0), self.pages)
        self.assertNotIn(("photos", 100), self.pages)
        self.assertIn(("photos", 200), self.pages)
        self.assertFalse(self.journal.exists())

    def test_invalid_page_is_not_saved_in_the_journal(self):
        self.bad_pages[("photos", 200)] = {"error": 500}
        with self.assertRaises(ValueError):
            self.load()
        self.bad_pages.clear()
        self.check_feed(self.load())
        self.assertNotIn(("photos", 0), self.pages)
        self.assertNotIn(("photos", 100), self.pages)
        self.assertIn(("photos", 200), self.pages)
        self.assertFalse(self.journal.exists())

    def test_large_profile_uses_smaller_post_pages(self):
        import OnlySnapCatalog

        seen = []

        def fetch(group, query):
            seen.append((group, query["limit"]))
            return {"list": [], "hasMore": False}

        OnlySnapCatalog.sync_catalog({}, 5000, fetch, log=lambda *_: None)
        self.assertEqual({limit for _, limit in seen}, {str(OnlySnapCatalog.HEAVY_PAGE_SIZE)})
        self.assertEqual({group for group, _ in seen}, set(POST_GROUPS))
        seen.clear()
        OnlySnapCatalog.sync_catalog({}, 4999, fetch, log=lambda *_: None)
        self.assertEqual({limit for _, limit in seen}, {str(OnlySnapCatalog.PAGE_SIZE)})

    def test_journal_survives_until_the_catalog_is_published(self):
        def fail_write(*args, **kwargs):
            raise OSError("simulated disk error")

        original = self.ns["write_catalog"]
        self.ns["write_catalog"] = fail_write
        with self.assertRaises(OSError):
            self.load()
        self.ns["write_catalog"] = original
        self.assertFalse(self.cache.exists())
        self.assertTrue(self.journal.exists())
        self.pages.clear()
        self.check_feed(self.load())
        self.assertEqual({group for group, _ in self.pages}, {"videos", "archived", "streams"})
        self.assertFalse(self.journal.exists())


if __name__ == "__main__":
    unittest.main()
