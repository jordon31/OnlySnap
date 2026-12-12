"""HTTP regression tests for creator images and the explicit browser handoff.

All session data and mutable paths are fictional and temporary. No platform,
browser, extension, or avatar network requests are made.
"""
import base64
import contextlib
import copy
import http.client
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "Site"))
import OnlySnapWeb as web

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2nWQAAAAASUVORK5CYII=")
CREATOR = {"id": "fictional-creator", "name": "Test Studio", "username": "test_studio", "avatar": "https://public.onlyfans.com/a.jpg?signature=fictional-private-signature"}
AUTH = {"user-agent": "OnlySnap Test", "user-id": "123456", "x-bc": "fictional-old-fingerprint", "sess": "fictional-old-session"}
NEW_AUTH = {**AUTH, "x-bc": "fictional-new-fingerprint", "sess": "fictional-new-session"}
PAIRING = "fictional-private-pairing-value-1234567890"


class WebFeatureTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="onlysnap-web-features-")
        self.root = Path(self.temporary.name)
        self.site = self.root / "Site"
        self.stack = contextlib.ExitStack()
        for target, field, value in ((web, "ROOT", self.root), (web, "SITE", self.site),
                                     (web.services, "ROOT", self.root), (web.services, "SITE_DIR", self.site),
                                     (web.services, "CONFIG_DIR", self.site / "Configs")):
            self.stack.enter_context(patch.object(target, field, value))
        self.stack.enter_context(patch.object(web.services, "browser_status", return_value={"autoLoginAvailable": False}))
        self.stack.enter_context(patch.object(web.services, "tool_status", return_value=[]))
        self.stack.enter_context(patch.object(web, "dependency_status", return_value={"ready": True, "items": []}))
        self.stack.enter_context(patch.object(web.AppState, "browser_login_available", return_value=True))
        self.stack.enter_context(patch.object(web.paths, "picker_available", return_value=False))
        web.services.save_auth("onlyfans", AUTH)
        self.state = web.AppState()
        self.state.auth_status("onlyfans")
        self.state.discovery["onlyfans"].update(status="ready", creators=[copy.deepcopy(CREATOR)])
        self.avatar = self.stack.enter_context(patch.object(self.state.avatars, "get", return_value=(PNG, "image/png")))
        self.server = web.create_server(0, self.state)
        self.thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.01), daemon=True)
        self.thread.start()

    def tearDown(self):
        self.state.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)
        self.stack.close()
        self.temporary.cleanup()

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=3)
        connection.request(method, path, json.dumps(body) if body is not None else None,
                           {"Content-Type": "application/json", **(headers or {})})
        response = connection.getresponse()
        result = {"status": response.status, "headers": dict(response.getheaders()), "body": response.read()}
        if result["body"] and result["headers"].get("Content-Type", "").startswith("application/json"):
            result["json"] = json.loads(result["body"])
        connection.close()
        return result

    def post(self, path, body, headers=None):
        return self.request("POST", path, body, {"X-OnlySnap-Token": self.state.token, **(headers or {})})

    def begin(self, platform="onlyfans"):
        response = self.post("/api/auth/browser", {"platform": platform})
        self.assertEqual(response["status"], 202, response)
        return response["json"]

    def test_second_server_cannot_share_the_active_listener(self):
        with self.assertRaises(OSError):
            web.create_server(self.server.server_address[1], self.state)

    def bridge(self, action, body, origin=web.EXTENSION_ORIGIN):
        return self.request("POST", "/api/browser-bridge/" + action, body, {"Origin": origin} if origin else {})

    def claim(self, platform="onlyfans"):
        attempt = self.begin(platform)
        credentials = {"ticket": attempt["ticket"], "pairing": PAIRING}
        response = self.bridge("claim", credentials)
        self.assertEqual(response["status"], 200, response)
        self.assertEqual(response["json"]["status"], "waiting")
        return credentials

    def test_public_creator_response_hides_signed_avatar_url_without_mutating_cache(self):
        response = self.request("GET", "/api/creators?platform=onlyfans")
        self.assertEqual(response["status"], 200)
        public = response["json"]["creators"][0]
        self.assertIs(public["avatar"], True)
        self.assertEqual(public["avatarVersion"], web.avatar_version(CREATOR))
        self.assertNotIn(b"fictional-private-signature", response["body"])
        self.assertEqual(self.state.discovery["onlyfans"]["creators"][0]["avatar"], CREATOR["avatar"])
        self.avatar.assert_not_called()

    def test_avatar_route_uses_only_a_known_creator_and_ignores_arbitrary_url(self):
        response = self.request("GET", "/api/avatar?platform=onlyfans&id=fictional-creator&url=https://attacker.example/secrets")
        self.assertEqual(response["status"], 200)
        self.assertEqual(response["body"], PNG)
        self.assertEqual(response["headers"]["Content-Type"], "image/png")
        self.assertEqual(response["headers"]["X-Content-Type-Options"], "nosniff")
        self.avatar.assert_called_once_with("onlyfans", CREATOR)
        self.avatar.reset_mock()
        for path in ("/api/avatar?platform=onlyfans&url=https://attacker.example/a.png",
                     "/api/avatar?platform=onlyfans&id=unknown", "/api/avatar?platform=patreon&id=fictional-creator"):
            self.assertEqual(self.request("GET", path)["status"], 404)
        self.avatar.assert_not_called()

    def test_unavailable_avatar_returns_clean_fallback_error(self):
        self.avatar.side_effect = web.AvatarError("unavailable")
        response = self.request("GET", "/api/avatar?platform=onlyfans&id=fictional-creator")
        self.assertEqual(response["status"], 404)
        self.assertEqual(response["json"]["error"], "avatar_unavailable")
        self.assertNotIn(b"signature", response["body"])

    def test_extension_zip_contains_exact_whitelist_and_no_local_files(self):
        if not web.EXTENSION.is_dir():
            self.skipTest("browser-extension directory not present")
        directory = self.root / "extension"
        directory.mkdir()
        for name in web.EXTENSION_FILES:
            (directory / name).write_bytes((web.EXTENSION / name).read_bytes())
        (directory / "Auth.json").write_text("fictional secret not for archive")
        with patch.object(web, "EXTENSION", directory):
            response = self.request("GET", "/browser-extension.zip")
        self.assertEqual(response["status"], 200)
        self.assertEqual(response["headers"]["Content-Type"], "application/zip")
        with zipfile.ZipFile(io.BytesIO(response["body"])) as archive:
            self.assertEqual(set(archive.namelist()), set(web.EXTENSION_FILES))
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["manifest_version"], 3)
        self.assertIn("OnlySnap-browser-helper.zip", response["headers"]["Content-Disposition"])

    def test_browser_start_requires_csrf_and_linux_keeps_manual_login(self):
        response = self.request("POST", "/api/auth/browser", {"platform": "onlyfans"})
        self.assertEqual(response["status"], 403)
        self.assertEqual(response["json"]["error"], "invalid_token")
        self.assertEqual(self.state.browser_bridge.snapshot()["status"], "idle")
        with patch.object(web.AppState, "browser_login_available", return_value=False):
            response = self.post("/api/auth/browser", {"platform": "onlyfans"})
            self.assertEqual(response["status"], 400)
            self.assertEqual(response["json"]["error"], "manual_login_required")

    def test_bridge_requires_exact_extension_origin_ticket_and_private_pairing(self):
        attempt = self.begin()
        credentials = {"ticket": attempt["ticket"], "pairing": PAIRING}
        for origin in (None, "https://onlyfans.com", "chrome-extension://another-extension", web.EXTENSION_ORIGIN + ".evil"):
            self.assertEqual(self.bridge("claim", credentials, origin)["status"], 403)
        self.assertEqual(self.bridge("claim", {**credentials, "ticket": "wrong"})["status"], 403)
        self.assertEqual(self.bridge("claim", {"ticket": attempt["ticket"]})["status"], 403)
        self.assertEqual(self.bridge("claim", credentials)["status"], 200)
        self.assertEqual(self.bridge("status", {**credentials, "pairing": "another-pairing-value-12345678901234"})["status"], 403)
        self.assertEqual(self.bridge("complete", {**credentials, "pairing": "wrong", "headers": NEW_AUTH})["status"], 403)
        self.assertEqual(web.services.auth_status("onlyfans")["method"], "manual")

    def test_preflight_allows_only_extension_post_content_type(self):
        headers = {"Origin": web.EXTENSION_ORIGIN, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"}
        response = self.request("OPTIONS", "/api/browser-bridge/claim", headers=headers)
        self.assertEqual(response["status"], 204)
        self.assertEqual(response["headers"]["Access-Control-Allow-Origin"], web.EXTENSION_ORIGIN)
        self.assertEqual(response["headers"]["Access-Control-Allow-Methods"], "POST")
        for change in ({"Origin": "https://attacker.example"}, {"Access-Control-Request-Method": "GET"}, {"Access-Control-Request-Headers": "authorization"}):
            denied = self.request("OPTIONS", "/api/browser-bridge/claim", headers={**headers, **change})
            self.assertIn(denied["status"], (403, 405))
        for path in ("/api/state", "/api/auth/manual", "/api/avatar?platform=onlyfans&id=fictional-creator"):
            denied = self.request("OPTIONS", path, headers=headers)
            self.assertEqual(denied["status"], 405)
            self.assertNotIn("Access-Control-Allow-Origin", denied["headers"])
            denied = self.request("GET", path, headers={"Origin": web.EXTENSION_ORIGIN})
            self.assertEqual(denied["status"], 403)
            self.assertNotIn("Access-Control-Allow-Origin", denied["headers"])

    def test_successful_handoff_saves_valid_session_once_and_resets_creators(self):
        self.state.auth_health["onlyfans"] = {"status": "expired", "message": "Expired", "errorCode": "auth_expired", "checkedAt": None}
        event = threading.Event()
        self.state.discovery_cancel["onlyfans"] = event
        credentials = self.claim()
        response = self.bridge("complete", {**credentials, "headers": NEW_AUTH})
        self.assertEqual(response["status"], 200, response)
        self.assertIs(response["json"]["saved"], True)
        self.assertEqual(response["json"]["status"], "complete")
        self.assertEqual(self.state.discovery["onlyfans"]["status"], "idle")
        self.assertEqual(self.state.discovery["onlyfans"]["creators"], [])
        self.assertTrue(event.is_set())
        saved = json.loads((self.site / "Configs" / "OnlyFans" / "Auth.json").read_text())
        self.assertEqual(saved["sess"], NEW_AUTH["sess"])
        self.assertEqual(saved["_onlysnap"]["method"], "auto")
        self.assertEqual(self.bridge("complete", {**credentials, "headers": AUTH})["status"], 409)
        snapshot = self.request("GET", "/api/state")
        self.assertEqual(snapshot["json"]["platforms"]["onlyfans"]["auth"]["status"], "unverified")
        for sensitive in (PAIRING, credentials["ticket"], AUTH["sess"], NEW_AUTH["sess"], NEW_AUTH["x-bc"], CREATOR["avatar"]):
            self.assertNotIn(sensitive.encode(), snapshot["body"])
            self.assertNotIn(sensitive.encode(), response["body"])

    def test_incomplete_handoff_preserves_saved_session_and_creator_cache(self):
        credentials = self.claim()
        response = self.bridge("complete", {**credentials, "headers": {"user-agent": "OnlySnap Test", "sess": "incomplete-fictional-session"}})
        self.assertEqual(response["status"], 400)
        self.assertEqual(response["json"]["error"], "invalid_browser_headers")
        saved = json.loads((self.site / "Configs" / "OnlyFans" / "Auth.json").read_text())
        self.assertEqual(saved["sess"], AUTH["sess"])
        self.assertEqual(self.state.discovery["onlyfans"]["creators"], [CREATOR])
        self.assertEqual(self.state.browser_bridge.snapshot()["status"], "error")

    def test_patreon_handoff_does_not_replace_onlyfans_session(self):
        credentials = self.claim("patreon")
        headers = {"user-agent": "OnlySnap Test", "cookie": "session_id=fictional-patreon-session"}
        self.assertEqual(self.bridge("complete", {**credentials, "headers": headers})["status"], 200)
        self.assertEqual(web.services.auth_status("patreon")["method"], "auto")
        self.assertEqual(web.services.auth_status("onlyfans")["method"], "manual")
        self.assertEqual(self.state.discovery["onlyfans"]["creators"], [CREATOR])


if __name__ == "__main__":
    unittest.main()
