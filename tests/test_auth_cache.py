"""OnlyFans account-cache isolation without importing a real user session."""

import ast
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / "Site" / "OnlyFans.py"
sys.path.insert(0, str(SOURCE.parent))
import OnlySnapAccountCache as account_cache

TREE = ast.parse(SOURCE.read_text(encoding="utf-8"))
FUNCTION = next(node for node in TREE.body if isinstance(node, ast.FunctionDef) and node.name == "check_and_clear_cache_if_user_id_changed")


class AccountCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="onlysnap-cache-test-")
        self.site = Path(self.temp.name) / "Site"
        self.config = self.site / "Configs" / "OnlyFans"
        self.config.mkdir(parents=True)
        self.cache = self.site / "Cache"
        self.cache.mkdir()
        self.marker = self.config / "user_id_cache.txt"
        self.marker.write_text("111")
        for name in ("profile_42", "profile_patreon_42", "trial_avatars", "unrelated"):
            folder = self.cache / name
            folder.mkdir()
            (folder / "data.json").write_text("{}")
        (self.cache / "profile_42" / "cache_42.json").write_text('{"post_count": 12}')
        (self.cache / "subs_cache.json").write_text('[{"username": "creator_a"}]')
        for name in ("subs_count.json", "unrelated.json"):
            (self.cache / name).write_text("{}")
        self.engine = {"__file__": str(self.site / "OnlyFans.py"), "os": os}
        exec(compile(ast.Module(body=[FUNCTION], type_ignores=[]), str(SOURCE), "exec"), self.engine)
        self.check = self.engine["check_and_clear_cache_if_user_id_changed"]

    def tearDown(self):
        self.temp.cleanup()

    def save_auth(self, value):
        (self.config / "Auth.json").write_text(json.dumps(value))

    def select(self, owner):
        self.save_auth({"user-id": owner, "sess": "fictional", "user-agent": "fictional", "x-bc": "fictional"})
        self.check()
        selected = Path(self.engine["CACHE_DIR"])
        self.assertEqual(selected, self.cache / "OnlyFans" / f"account_{owner}")
        self.assertEqual(Path(self.engine["CACHE_FILE"]), selected / "subs_cache.json")
        return selected

    def test_missing_auth_leaves_cache_and_marker_untouched(self):
        self.check()
        self.assertEqual(self.marker.read_text(), "111")
        self.assertTrue((self.cache / "profile_42" / "data.json").is_file())
        self.assertFalse(Path(self.engine["CACHE_DIR"]).exists())
        self.assertFalse((self.cache / "OnlyFans").exists())

    def test_invalid_or_incomplete_auth_does_not_invalidate_cache(self):
        for value in ({}, [], {"user-id": "222"}, {"user-id": "bad", "sess": "fake", "user-agent": "fake", "x-bc": "fake"}):
            with self.subTest(value=value):
                self.save_auth(value)
                self.check()
                self.assertEqual(self.marker.read_text(), "111")
                self.assertTrue((self.cache / "profile_42").is_dir())
                self.assertFalse(Path(self.engine["CACHE_DIR"]).exists())

    def test_switch_before_migration_preserves_original_ownership(self):
        other = self.select("222")
        self.assertEqual(list(other.iterdir()), [])
        self.assertEqual(self.marker.read_text(), "111")
        original = self.select("111")
        for name in ("profile_42/cache_42.json", "subs_cache.json", "subs_count.json"):
            self.assertEqual((self.cache / name).read_bytes(), (original / name).read_bytes())
        for name in ("profile_patreon_42", "trial_avatars", "unrelated", "unrelated.json"):
            self.assertTrue((self.cache / name).exists())
            self.assertFalse((original / name).exists())
        self.assertFalse((original / "profile_42" / "data.json").exists())

    def test_switch_back_reuses_both_catalogs_without_reimporting_legacy_data(self):
        for owner in ("111", "222"):
            selected = self.select(owner)
            (selected / "profile_42").mkdir(exist_ok=True)
            (selected / "profile_42" / "cache_42.json").write_text(json.dumps({"post_count": int(owner)}))
            Path(self.engine["CACHE_FILE"]).write_text(json.dumps([owner]))
        for owner in ("111", "222", "111"):
            selected = self.select(owner)
            self.assertEqual(json.loads((selected / "profile_42" / "cache_42.json").read_text())["post_count"], int(owner))
            self.assertEqual(json.loads(Path(self.engine["CACHE_FILE"]).read_text()), [owner])
        self.assertEqual((self.cache / "profile_42" / "cache_42.json").read_text(), '{"post_count": 12}')

    def test_missing_or_unreadable_owner_never_adopts_legacy_files(self):
        self.marker.unlink()
        self.assertEqual(list(self.select("111").iterdir()), [])
        self.assertFalse(self.marker.exists())
        self.marker.write_bytes(b"\xff")
        self.assertEqual(list(self.select("222").iterdir()), [])
        self.assertEqual(self.marker.read_bytes(), b"\xff")

    def test_incomplete_or_mismatched_session_drops_prior_cache_binding(self):
        self.select("111")
        self.engine["API_HEADER"] = {"user-id": "222"}
        self.check()
        self.assertFalse(Path(self.engine["CACHE_DIR"]).exists())
        self.engine["API_HEADER"] = {"user-id": "111"}
        self.select("111")
        self.save_auth({"user-id": "111"})
        self.check()
        self.assertFalse(Path(self.engine["CACHE_DIR"]).exists())

    def test_failed_migration_can_retry_without_partial_files(self):
        with patch.object(account_cache.shutil, "copyfile", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.select("111")
        self.assertEqual(list((self.cache / "OnlyFans").iterdir()), [])
        self.assertTrue((self.select("111") / "profile_42" / "cache_42.json").is_file())

    def test_concurrent_first_workers_see_a_complete_catalog(self):
        self.save_auth({"user-id": "111", "sess": "fictional", "user-agent": "fictional", "x-bc": "fictional"})

        def read_copy(_):
            folder = account_cache.catalog_directory(self.site)
            return (folder / "profile_42" / "cache_42.json").read_text()

        with ThreadPoolExecutor(max_workers=4) as executor:
            self.assertEqual(list(executor.map(read_copy, range(8))), ['{"post_count": 12}'] * 8)
        self.assertEqual([item.name for item in (self.cache / "OnlyFans").iterdir()], ["account_111"])


if __name__ == "__main__":
    unittest.main()
