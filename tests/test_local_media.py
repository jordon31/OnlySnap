"""Use fictional files in temporary folders. No media or network access."""
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Site"))
from OnlySnapLocalMedia import LocalPostIndex


class LocalPostIndexTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.profile = Path(temp.name) / "creator"

    def fixture(self, relative, data=b"fixture"):
        path = self.profile / "Media" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_categories_dates_prefixes_and_extensions(self):
        for i, folder in enumerate(("", "Today", "Yesterday", "Last Week", "2024",
                                    "2024/03", "2024/March", "2024/Marzo"), 1):
            self.fixture(f"!Videos/{folder}/my_old_prefix_{i}.MP4")
        self.fixture("!Photos/2022/42.jpg")
        with patch("io.open", side_effect=AssertionError("unexpected file read")):
            index = LocalPostIndex(self.profile)
            for i in range(1, 9):
                self.assertTrue(index.contains("!Videos", i, ".mp4"))
            self.assertTrue(index.contains("!Photos", "42", ".JPG"))
            self.assertFalse(index.contains("!Videos", "42", ".jpg"))
            self.assertFalse(index.contains("!Photos", "42", ".png"))
            self.assertFalse(index.contains("!Photos", "2", ".jpg"))

    def test_same_id_elsewhere_does_not_replace_deleted_post(self):
        for folder in ("Stories", "Highlights", "Chat", "Paid/Video", "Archived/Videos",
                       "Streams", "!Videos/Stories", "!Videos/2025/work"):
            self.fixture(f"{folder}/123.mp4")
        post = self.fixture("!Videos/Yesterday/123.mp4")
        index = LocalPostIndex(self.profile)
        self.assertTrue(index.contains("!Videos", 123, ".mp4"))
        post.unlink()
        self.assertFalse(index.contains("!Videos", 123, ".mp4"))
        self.assertFalse(LocalPostIndex(self.profile).contains("!Videos", 123, ".mp4"))

    def test_partials_work_files_and_empty_files(self):
        for name in ("1.mp4.part", "1.part.mp4", "1.mp4.tmp", "temp_mux_1.mp4",
                     "temp_dl_1/1.mp4", "2024/temp_mux_1/1.mp4", ".hidden_1.mp4",
                     "2023/10/tmp_1.mp4", "a1.mp4", "11.mp4"):
            self.fixture("!Videos/" + name)
        self.fixture("!Videos/1.mp4", b"")
        index = LocalPostIndex(self.profile)
        self.assertFalse(index.contains("!Videos", 1, ".mp4"))
        self.assertFalse(index.contains("!Videos", 1, ".part"))

    def test_rechecks_all_copies_without_rescanning(self):
        one = self.fixture("!Videos/2022/123.mp4")
        two = self.fixture("!Videos/2023/new_123.mp4")
        index = LocalPostIndex(self.profile)
        with patch.object(Path, "iterdir", side_effect=AssertionError("unexpected rescan")):
            one.unlink()
            self.assertTrue(index.contains("!Videos", 123, ".mp4"))
            two.write_bytes(b"")
            self.assertFalse(index.contains("!Videos", 123, ".mp4"))

    def test_missing_folder_not_created(self):
        self.assertFalse(LocalPostIndex(self.profile).contains("!Videos", 1, ".mp4"))
        self.assertFalse(self.profile.exists())

    def test_reparse_points_rejected_during_scan_and_lookup(self):
        path = self.fixture("!Videos/2023/10/123.mp4")
        index = LocalPostIndex(self.profile)
        real_lstat = Path.lstat

        def fake_lstat(item):
            if item == marked:
                return type("Reparse", (), {"st_file_attributes": stat.FILE_ATTRIBUTE_REPARSE_POINT})()
            return real_lstat(item)

        for marked in (path, path.parent, self.profile / "Media", self.profile):
            with self.subTest(marked=marked), patch.object(Path, "lstat", fake_lstat):
                self.assertFalse(index.contains("!Videos", 123, ".mp4"))
                self.assertFalse(LocalPostIndex(self.profile).contains("!Videos", 123, ".mp4"))

    def test_links_outside_post_folders(self):
        source = self.fixture("Stories/1.mp4")
        dest = self.profile / "Media" / "!Videos"
        dest.mkdir()
        try:
            os.link(source, dest / "1.mp4")
        except OSError as exc:
            self.skipTest(str(exc))
        self.assertFalse(LocalPostIndex(self.profile).contains("!Videos", 1, ".mp4"))


if __name__ == "__main__":
    unittest.main()
