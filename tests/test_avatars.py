"""Offline profile-picture validation, caching, and creator mapping tests."""
import ast
import base64
import importlib
import io
from pathlib import Path
import socket
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Site"))
avatars = importlib.import_module("OnlySnapAvatars")
worker = importlib.import_module("OnlySnapWorker")
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2nWQAAAAASUVORK5CYII=")
CREATOR = {"id": "8", "avatar": "https://public.onlyfans.com/files/photo.jpg?signature=private-value"}


class Response(io.BytesIO):
    def __init__(self, data=PNG, status=200, headers=None):
        super().__init__(data)
        self.status = status
        self.headers = {"Content-Type": "image/png", **(headers or {})}

    def getheader(self, name, default=None):
        return self.headers.get(name, default)


class AvatarTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.service = avatars.AvatarService(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def network(self, responses):
        connections = []
        for response in responses:
            connection = Mock()
            connection.getresponse.return_value = response
            connections.append(connection)
        return patch.object(avatars, "_PinnedHTTPSConnection", side_effect=connections), connections

    def test_rejects_arbitrary_hosts_credentials_protocols_and_ports(self):
        for url in ("http://public.onlyfans.com/a.png", "https://onlyfans.com.evil.example/a.png",
                    "https://localhost/a.png", "https://127.0.0.1/a.png", "https://onlyfans.com:444/a.png",
                    "https://secret@onlyfans.com/a.png", "https://onlyfans.com/a.png#fragment",
                    "https://public.onlyfans.com/a\r\nX-Test:1", "https://c10.patreonusercontent.com/a.png"):
            with self.subTest(url=url), self.assertRaises(avatars.AvatarError):
                avatars.validate_url("onlyfans", url)
        avatars.validate_url("onlyfans", CREATOR["avatar"])
        avatars.validate_url("patreon", "https://c10.patreonusercontent.com/a.png")

    def test_dns_rejects_private_or_mixed_address_answers(self):
        for addresses in (("127.0.0.1",), ("10.0.0.1",), ("169.254.169.254",), ("::1",), ("224.0.0.1",), ("ff02::1",), ("1.1.1.1", "192.168.1.1")):
            answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443)) for address in addresses]
            with patch.object(socket, "getaddrinfo", return_value=answers), self.assertRaises(avatars.AvatarError):
                avatars.public_addresses("public.onlyfans.com")

    def test_fetches_image_without_credentials_and_reuses_memory_and_disk(self):
        network, connections = self.network([Response()])
        with network as connect, patch.object(avatars, "public_addresses", return_value=["1.1.1.1"]):
            self.assertEqual(self.service.get("onlyfans", CREATOR), (PNG, "image/png"))
            self.assertEqual(self.service.get("onlyfans", CREATOR), (PNG, "image/png"))
            fresh_service = avatars.AvatarService(self.temp.name)
            self.assertEqual(fresh_service.get("onlyfans", CREATOR), (PNG, "image/png"))
            self.assertEqual(connect.call_count, 1)
        headers = connections[0].request.call_args.kwargs["headers"]
        self.assertNotIn("Cookie", headers)
        self.assertNotIn("Authorization", headers)
        files = list(Path(self.temp.name).iterdir())
        self.assertEqual(len(files), 1)
        self.assertNotIn("signature", files[0].name)
        self.assertEqual(files[0].read_bytes(), PNG)

    def test_redirect_cannot_leave_platform_allowlist(self):
        network, connections = self.network([Response(status=302, headers={"Location": "https://attacker.example/p.png"})])
        with network as connect, patch.object(avatars, "public_addresses", return_value=["1.1.1.1"]), self.assertRaises(avatars.AvatarError):
            self.service.get("onlyfans", CREATOR)
        self.assertEqual(connect.call_count, 1)
        connections[0].close.assert_called_once()

    def test_safe_redirects_have_a_fixed_limit(self):
        responses = [Response(status=302, headers={"Location": "/next.png"}) for _ in range(4)]
        network, _ = self.network(responses)
        with network as connect, patch.object(avatars, "public_addresses", return_value=["1.1.1.1"]), self.assertRaises(avatars.AvatarError):
            self.service.get("onlyfans", CREATOR)
        self.assertEqual(connect.call_count, 4)

    def test_rejects_svg_html_and_oversized_images(self):
        bad_responses = [Response(b"<svg></svg>", headers={"Content-Type": "image/svg+xml"}),
                         Response(b"<html>error</html>"),
                         Response(headers={"Content-Length": str(avatars.MAX_IMAGE_BYTES + 1)}),
                         Response(PNG + b"x" * avatars.MAX_IMAGE_BYTES)]
        for response in bad_responses:
            service = avatars.AvatarService(self.temp.name)
            network, _ = self.network([response])
            with network, patch.object(avatars, "public_addresses", return_value=["1.1.1.1"]), self.assertRaises(avatars.AvatarError):
                service.get("onlyfans", CREATOR)
        self.assertEqual(list(Path(self.temp.name).iterdir()), [])

    def test_failure_has_short_negative_cache_and_never_exposes_url(self):
        with patch.object(self.service, "_download", side_effect=OSError(CREATOR["avatar"])) as download:
            for _ in range(2):
                with self.assertRaises(avatars.AvatarError) as caught:
                    self.service.get("onlyfans", CREATOR)
                self.assertNotIn("private-value", str(caught.exception))
            self.assertEqual(download.call_count, 1)

    def test_url_change_changes_cache_identity(self):
        updated = {**CREATOR, "avatar": CREATOR["avatar"] + "2"}
        self.assertNotEqual(avatars.avatar_version(CREATOR), avatars.avatar_version(updated))
        with patch.object(self.service, "_download", return_value=(PNG, "image/png")) as download:
            self.service.get("onlyfans", CREATOR)
            self.service.get("onlyfans", updated)
            self.assertEqual(download.call_count, 2)

    def test_creator_mapping_prefers_small_photo_and_preserves_missing_fallback(self):
        raw = [{"id": "1", "username": "demo", "avatar": CREATOR["avatar"],
                "avatarThumbs": {"c144": "https://public.onlyfans.com/small.jpg"}},
               {"id": "2", "username": "no-photo", "avatar": "javascript:void(0)"}]
        with patch.object(worker, "onlyfans_creators", return_value=raw), patch.object(worker, "ERRORS", []):
            result = worker.creators_for("onlyfans", None)
        self.assertEqual(result[0]["avatar"], raw[0]["avatarThumbs"]["c144"])
        self.assertEqual(result[1]["avatar"], "")

    def test_patreon_membership_request_and_mapping_include_campaign_photo(self):
        # Execute the real standalone mapper without importing scraper startup.
        tree = ast.parse((ROOT / "Site" / "Patreon.py").read_text(encoding="utf-8-sig"))
        function = next(item for item in tree.body if isinstance(item, ast.FunctionDef) and item.name == "get_memberships")
        photo = "https://c10.patreonusercontent.com/photo.png"
        response = Mock(status_code=200)
        response.json.return_value = {"included": [{"type": "campaign", "id": "9", "attributes": {"name": "Demo", "image_small_url": photo}}]}
        request = Mock(return_value=response)
        scope = {"requests": types.SimpleNamespace(get=request), "HEADERS": {}, "print": lambda *_: None}
        exec(compile(ast.Module(body=[function], type_ignores=[]), "Patreon.py", "exec"), scope)
        result = scope["get_memberships"]()
        self.assertEqual(result[0]["avatar"], photo)
        self.assertIn("image_small_url,image_url", request.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
