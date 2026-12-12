"""Offline authorization/lifecycle tests for the local extension handoff."""
import importlib
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Site"))
bridge = importlib.import_module("OnlySnapBrowserBridge")


class BrowserBridgeTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.saved = Mock()
        self.bridge = bridge.BrowserBridge(self.saved, timeout=30, clock=lambda: self.now)
        self.request = self.bridge.begin("onlyfans")
        self.body = {"ticket": self.request["ticket"], "pairing": "a" * 64}

    def call(self, action, **fields):
        return self.bridge.handle(action, {**self.body, **fields}, bridge.EXTENSION_ORIGIN)

    def assert_error(self, callback, code):
        with self.assertRaises(bridge.BridgeError) as context:
            callback()
        self.assertEqual(context.exception.code, code)

    def test_snapshot_never_exposes_ticket_pairing_or_headers(self):
        self.call("claim")
        result = self.bridge.snapshot()
        self.assertEqual(result["status"], "waiting")
        for private in ("ticket", "pairing", "headers"):
            self.assertNotIn(private, result)

    def test_foreign_null_missing_or_lookalike_origins_rejected(self):
        for origin in (None, "null", "https://onlyfans.com", "http://127.0.0.1:8765", bridge.EXTENSION_ORIGIN + ".evil", bridge.EXTENSION_ORIGIN + "/"):
            self.assert_error(lambda: self.bridge.handle("claim", self.body, origin), "invalid_extension_origin")
        self.saved.assert_not_called()

    def test_requires_ticket_and_private_pairing(self):
        self.assert_error(lambda: self.bridge.handle("claim", {**self.body, "ticket": "wrong"}, bridge.EXTENSION_ORIGIN), "invalid_browser_ticket")
        self.assert_error(lambda: self.bridge.handle("claim", {**self.body, "ticket": "é"}, bridge.EXTENSION_ORIGIN), "invalid_browser_ticket")
        self.assert_error(lambda: self.call("complete", headers={}), "invalid_browser_pairing")
        self.call("claim")
        self.assert_error(lambda: self.bridge.handle("complete", {**self.body, "pairing": "b" * 64, "headers": {}}, bridge.EXTENSION_ORIGIN), "invalid_browser_pairing")
        self.saved.assert_not_called()

    def test_claim_and_save_are_one_use(self):
        self.call("claim")
        self.assert_error(lambda: self.call("claim"), "browser_ticket_used")
        headers = {"cookie": "sess=fictional", "user-id": "123", "x-bc": "fictional", "user-agent": "test"}
        result = self.call("complete", headers=headers)
        self.assertTrue(result["saved"])
        self.saved.assert_called_once_with("onlyfans", headers)
        self.assertEqual(self.call("status")["status"], "complete")
        self.assert_error(lambda: self.call("complete", headers=headers), "browser_ticket_used")

    def test_expiry_prevents_save_and_new_request_replaces_ticket(self):
        self.call("claim")
        self.now += 31
        self.assertEqual(self.call("status")["errorCode"], "timeout")
        self.assert_error(lambda: self.call("complete", headers={}), "browser_ticket_used")
        self.bridge.begin("patreon")
        self.assert_error(lambda: self.call("status"), "invalid_browser_ticket")
        self.saved.assert_not_called()

    def test_pending_expiry_and_concurrent_begin(self):
        self.assert_error(lambda: self.bridge.begin("patreon"), "browser_busy")
        self.now += 31
        self.assertEqual(self.bridge.snapshot()["status"], "error")
        self.assert_error(lambda: self.call("claim"), "browser_ticket_used")

    def test_cancel_prevents_late_save(self):
        self.call("claim")
        self.assert_error(lambda: self.bridge.cancel("stale"), "stale_browser_request")
        self.bridge.cancel(self.request["requestId"])
        self.assertEqual(self.call("status")["status"], "cancelled")
        self.assert_error(lambda: self.call("complete", headers={}), "browser_ticket_used")
        self.saved.assert_not_called()

    def test_fail_messages_are_selected_locally_not_reflected(self):
        self.call("claim")
        result = self.call("fail", errorCode="cookie=sensitive content")
        self.assertEqual(result["errorCode"], "browser_error")
        self.assertNotIn("sensitive", result["message"])

    def test_headers_bounded_and_save_errors_redacted(self):
        self.call("claim")
        for headers in ({"cookie": "x" * 65537}, {"cookie": []}, "not an object"):
            self.assert_error(lambda: self.call("complete", headers=headers), "invalid_browser_headers")
        self.saved.side_effect = ValueError("cookie=sensitive content")
        self.assert_error(lambda: self.call("complete", headers={}), "invalid_browser_headers")
        self.assertNotIn("sensitive", self.bridge.snapshot()["message"])

    def test_save_releases_bridge_lock_but_blocks_cancel_and_begin(self):
        entered, release = threading.Event(), threading.Event()
        self.saved.side_effect = lambda *_: (entered.set(), release.wait(2))
        self.call("claim")
        thread = threading.Thread(target=lambda: self.call("complete", headers={}))
        thread.start()
        self.assertTrue(entered.wait(1))
        try:
            self.assertEqual(self.bridge.snapshot()["status"], "saving")
            self.assert_error(lambda: self.bridge.cancel(), "browser_busy")
            self.assert_error(lambda: self.bridge.begin("patreon"), "browser_busy")
        finally:
            release.set()
            thread.join(2)
        self.assertEqual(self.bridge.snapshot()["status"], "complete")


if __name__ == "__main__":
    unittest.main()
