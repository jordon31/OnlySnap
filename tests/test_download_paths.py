"""Offline destination tests: temporary folders, fake media, and no user sessions."""
import ast
import datetime as dt
import http.client
import json
import logging
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import patch

SITE = Path(__file__).resolve().parents[1] / "Site"
sys.path.insert(0, str(SITE))
import OnlySnapPaths as paths
from OnlySnapSync import completed_file
import OnlySnapWeb as web


def engine_functions(name, functions, namespace):
    tree = ast.parse((SITE / name).read_text(encoding="utf-8"))
    selected = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in functions]
    exec(compile(ast.Module(body=selected, type_ignores=[]), name, "exec"), namespace)
    return namespace


class DownloadDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="onlysnap-destinations-")
        self.folder = Path(self.temp.name)
        self.site = self.folder / "Site"
        self.site.mkdir()
        self.site_patch = patch.object(web, "SITE", self.site)
        self.site_patch.start()

    def tearDown(self):
        self.site_patch.stop()
        self.temp.cleanup()

    def test_defaults_preserve_platform_folders(self):
        for platform, label in paths.PLATFORMS.items():
            expected = self.folder / "Profiles" / label
            self.assertEqual(paths.download_directory(platform, self.site), expected)
            self.assertEqual(web.read_settings(platform)["download_directory"], "")
            self.assertEqual(paths.creator_directory(platform, "someone", self.site), expected / "someone")
        self.assertFalse((self.folder / "Profiles").exists())

    def test_platforms_save_independently_and_reset_without_moving_files(self):
        for platform in paths.PLATFORMS:
            output = self.folder / f"Saved {platform}"
            result = web.write_settings(platform, {"download_directory": str(output)})
            self.assertEqual(result["download_directory"], str(output.resolve()))
            marker = output / "keep.txt"
            marker.write_text("keep")
            self.assertEqual(paths.download_directory(platform, self.site), output)
            self.assertEqual(list(output.iterdir()), [marker])
        web.write_settings("onlyfans", {"download_directory": ""})
        self.assertEqual(paths.download_directory("onlyfans", self.site), self.folder / "Profiles" / "OnlyFans")
        self.assertEqual(paths.download_directory("patreon", self.site), self.folder / "Saved patreon")
        self.assertTrue((self.folder / "Saved onlyfans" / "keep.txt").exists())

    def test_invalid_path_does_not_overwrite_saved_settings(self):
        good = str(self.folder / "good")
        web.write_settings("onlyfans", {"download_directory": good})
        file_path = self.folder / "file.txt"
        file_path.write_text("keep")
        for bad in ("relative/folder", "bad\x00path", str(file_path), 5):
            with self.assertRaises(web.APIError):
                web.write_settings("onlyfans", {"download_directory": bad})
            self.assertEqual(web.read_settings("onlyfans")["download_directory"], good)

    def test_unwritable_folder_is_rejected_without_probe_file(self):
        output = self.folder / "locked"
        with patch.object(paths.tempfile, "TemporaryFile", side_effect=PermissionError):
            with self.assertRaisesRegex(paths.PathError, "cannot write"):
                paths.validate_directory(str(output))
        self.assertEqual(list(output.iterdir()), [])

    def test_unavailable_home_reports_a_path_error(self):
        with patch.object(Path, "expanduser", side_effect=RuntimeError("missing user")):
            with self.assertRaisesRegex(paths.PathError, "home folder"):
                paths.normalize_directory("~missing/downloads")

    def test_unresolvable_directory_reports_a_path_error(self):
        for error in (OSError("cannot read"), RuntimeError("symlink loop")):
            with self.subTest(error=error), patch.object(Path, "resolve", side_effect=error):
                with self.assertRaisesRegex(paths.PathError, "Cannot resolve"):
                    paths.normalize_directory(str(self.folder / "downloads"))

    def test_creator_name_stays_inside_selected_root(self):
        for creator in ("../../escape", "CON", "/outside/thing", "..", "someone"):
            value = paths.creator_directory("patreon", creator, self.site)
            self.assertEqual(value.parent, paths.default_directory("patreon", self.site))
            self.assertNotIn(value.name, {"CON", ".."})

    def test_picker_cancel_does_not_persist(self):
        with patch.object(paths, "picker_available", return_value=True), patch.object(paths.subprocess, "run", return_value=types.SimpleNamespace(returncode=0, stdout='{"path":""}')):
            self.assertEqual(paths.pick_directory(str(self.folder)), {"cancelled": True, "path": ""})
        self.assertFalse((self.site / "Configs").exists())

    def test_picker_failure_allows_next_attempt(self):
        with patch.object(paths, "picker_available", return_value=True), patch.object(paths.subprocess, "run", side_effect=OSError):
            with self.assertRaises(paths.PathError):
                paths.pick_directory()
        self.assertTrue(paths._picker_lock.acquire(blocking=False))
        paths._picker_lock.release()

    def test_headless_picker_explains_manual_path(self):
        with patch.object(paths, "picker_available", return_value=False):
            with self.assertRaisesRegex(paths.PathError, "manually"):
                paths.pick_directory()

    def test_folder_picker_endpoint_requires_token_and_never_saves_on_cancel(self):
        state = web.AppState()
        server = web.create_server(0, state)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def post(token, platform="patreon"):
            connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=3)
            connection.request("POST", "/api/folders/pick", json.dumps({"platform": platform}), {"Content-Type": "application/json", "X-OnlySnap-Token": token})
            response = connection.getresponse()
            result = response.status, json.loads(response.read())
            connection.close()
            return result
        try:
            with patch.object(paths, "pick_directory", return_value={"cancelled": True, "path": ""}) as picker:
                self.assertEqual(post("wrong")[0], 403)
                picker.assert_not_called()
                self.assertEqual(post(state.token, "invalid")[0], 400)
                picker.assert_not_called()
                status, body = post(state.token)
                self.assertEqual(status, 200)
                self.assertEqual(body, {"cancelled": True, "path": ""})
                picker.assert_called_once_with(str(self.folder / "Profiles" / "Patreon"))
            self.assertFalse((self.site / "Configs").exists())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)
            state.close()

    def engine_namespace(self, platform):
        output = self.folder / f"Selected {platform}"
        web.write_settings(platform, {"download_directory": str(output)})
        return output, {
            "BASE_DIR": str(self.site), "download_directory": paths.download_directory,
            "creator_directory": paths.creator_directory, "os": os, "re": re,
            "logging": logging, "PROFILE": "sample", "completed_file": completed_file,
            "assure_dir": lambda value: Path(value).mkdir(parents=True, exist_ok=True),
        }

    def test_onlyfans_media_and_public_images_use_selected_root(self):
        output, namespace = self.engine_namespace("onlyfans")
        recorded = []
        def fake_download(url, target, *args, **kwargs):
            recorded.append(Path(target))
            Path(target).write_bytes(b"fake-media")
            return 200
        namespace.update({
            "load_config": lambda: {"settings": {}}, "download_file": fake_download,
            "get_year_folder": lambda *args: "2026", "apply_text_watermark": lambda *args: None,
            "_global_stop": False, "PROFILE_INFO": {"avatar": "https://example.invalid/avatar.jpg", "header": None},
            "get_id_from_path": lambda _: "1",
        })
        engine_functions("OnlyFans.py", {"download_root", "profile_directory", "get_paid_media_path", "download_media", "download_public_files", "download_extra"}, namespace)
        media = {"id": 42, "type": "photo", "canView": True}
        self.assertTrue(namespace["download_media"](media, False, source_url="https://example.invalid/42.jpg"))
        paid = namespace["get_paid_media_path"]("sample", "photo")
        self.assertTrue(namespace["download_media"]({**media, "id": 43}, False, path=paid, source_url="https://example.invalid/43.jpg"))
        unviewable = {"id": 44, "type": "photo", "canView": False}
        self.assertFalse(namespace["download_media"](unviewable, False, source_url="https://example.invalid/44.jpg"))
        (output / "sample" / "Public").mkdir()
        namespace["download_public_files"]()
        self.assertEqual(recorded, [output / "sample" / "Media" / "!Photos" / "2026" / "42.jpg", output / "sample" / "Media" / "Paid" / "Photo" / "43.jpg", output / "sample" / "Public" / "avatar.jpg"])

    def test_patreon_media_and_links_use_selected_root(self):
        output, namespace = self.engine_namespace("patreon")
        recorded, logs = [], []
        def fake_download(url, target):
            recorded.append(Path(target))
            Path(target).write_bytes(b"fake-media")
            return True
        namespace.update({
            "dt": dt, "log_manager": types.SimpleNamespace(stop_requested=False, progress_callback=lambda *args: None),
            "clean_filename": lambda value: value, "external_links_cache": {}, "safe_print": logs.append,
            "media_dedupe_lock": threading.Lock(), "get_patreon_media_dedupe_keys": lambda item, post: [post],
            "is_url_expired_or_dead": lambda _: False, "download_file": fake_download,
        })
        engine_functions("Patreon.py", {"download_root", "profile_directory", "process_posts_batch"}, namespace)
        post = {"id": "1", "attributes": {"current_user_can_view": True, "title": "Sample", "post_type": "image_file", "post_file": {"url": "https://example.invalid/photo.jpg"}, "content": "https://drive.google.com/example"}}
        namespace["process_posts_batch"]("creator-id", "sample", [post], [], "Feed")
        self.assertFalse(any("Error" in value for value in logs), logs)
        self.assertEqual(recorded, [output / "sample" / "Feed" / "!Single Photos" / "Unknown" / "1_cover.jpg"])
        self.assertEqual((output / "sample" / "external_links.txt").read_text().strip(), "https://drive.google.com/example")

    def test_is_paid_post_and_locked_media_handling(self):
        output, namespace = self.engine_namespace("onlyfans")
        engine_functions("OnlyFans.py", {"is_paid_post", "claim_unique_media", "get_media_dedupe_keys", "get_direct_media_url"}, namespace)

        self.assertFalse(namespace["is_paid_post"]({"price": 0, "canViewMedia": True}))
        self.assertFalse(namespace["is_paid_post"]({"price": 10, "canViewMedia": False}))
        # An unpurchased post (isOpened is None or has locked media) must return False
        self.assertFalse(namespace["is_paid_post"]({
            "price": 9.95, "canViewMedia": True, "isOpened": None,
            "media": [{"id": 1, "canView": True}, {"id": 2, "canView": False}]
        }))
        # A fully purchased post returns True
        self.assertTrue(namespace["is_paid_post"]({
            "price": 9.95, "canViewMedia": True, "isOpened": True,
            "media": [{"id": 1, "canView": True}]
        }))

        post = {
            "id": 123,
            "price": 9.95,
            "canViewMedia": True,
            "isOpened": None,
            "media": [
                {"id": 1, "type": "photo", "canView": True, "files": {"full": {"url": "https://example.invalid/1.jpg"}}},
                {"id": 2, "type": "photo", "canView": False, "files": {"full": {"url": None}}},
                {"id": 3, "type": "video", "canView": False, "files": {"full": {"url": None}}},
            ]
        }
        # Verify the post itself is not classified as a paid post
        self.assertFalse(namespace["is_paid_post"](post))

        seen_keys = set()
        unique_media = []
        for media in post.get("media", []):
            if not media.get("canView", True):
                continue
            if not namespace["claim_unique_media"](media, seen_keys):
                continue
            unique_media.append(media)

        self.assertEqual(len(unique_media), 1)
        self.assertEqual(unique_media[0]["id"], 1)


if __name__ == "__main__":
    unittest.main()
