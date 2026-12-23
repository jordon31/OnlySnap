"""Offline tests for request signing and fresh CDN token headers."""
import ast
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock
from urllib.parse import urlencode


SITE = Path(__file__).resolve().parents[1] / "Site"
SOURCE = SITE / "OnlyFans.py"
TREE = ast.parse(SOURCE.read_text(encoding="utf-8"))
FUNCTIONS = {
    "_dynamic_rules_are_valid", "_captured_dynamic_rules",
    "_revision_is_newer", "load_dynamic_rules", "_fetch_cdn_token",
    "_cached_cdn_token", "get_fresh_x_hash", "get_fresh_x_bc",
    "build_signed_headers", "_send_api_request", "_api_request_once",
    "_is_post_collection_endpoint", "create_auth",
}
CONSTANT_NAMES = {
    "APP_TOKEN", "CAPTURED_DYNAMIC_RULESETS", "DYNAMIC_RULES_URL",
    "CDN_HASH_URL", "CDN_KEY_URL", "CDN_HASH_TTL", "CDN_KEY_TTL",
    "URL", "API_URL", "POST_PAGE_TIMEOUT",
}
RUNTIME_NAMES = {"_cdn_token_lock", "_cdn_token_cache"}
NODES = []
for _node in TREE.body:
    if isinstance(_node, ast.FunctionDef) and _node.name in FUNCTIONS:
        NODES.append(_node)
    elif isinstance(_node, ast.Assign):
        _targets = {
            target.id for target in _node.targets if isinstance(target, ast.Name)
        }
        if _targets & (CONSTANT_NAMES | RUNTIME_NAMES):
            NODES.append(_node)
CODE = compile(ast.Module(body=NODES, type_ignores=[]), str(SOURCE), "exec")

CURRENT_REVISION = "202612221514-55f128706a"
PHOTO_PATH = (
    "/api2/v2/users/32479757/posts/photos?limit=3&order=publish_date_desc"
    "&skip_users=all&only_can_view=1&format=infinite&pinned_sort=0&counters=1"
)
PHOTO_QUERY = {
    "limit": 3,
    "order": "publish_date_desc",
    "skip_users": "all",
    "only_can_view": 1,
    "format": "infinite",
    "pinned_sort": 0,
    "counters": 1,
}


class Clock:
    def __init__(self):
        self.wall = 1798011575.347
        self.mono = 1000.0

    def time(self):
        return self.wall

    def monotonic(self):
        return self.mono


def response(status=200, text="", payload=None):
    result = Mock(status_code=status, text=text)
    if payload is not None:
        result.json.return_value = payload
    return result


class SigningHeaderTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.prints = []
        self.ns = {
            "threading": threading,
            "time": self.clock,
            "hashlib": hashlib,
            "logging": logging,
            "json": json,
            "os": os,
            "re": re,
            "urlencode": urlencode,
            "requests": Mock(),
            "print": lambda *args, **kwargs: self.prints.append(args),
            "API_HEADER": {
                "Accept": "application/json, text/plain, */*",
                "User-Agent": "Mozilla/5.0 test-browser",
                "user-id": "612365673",
                "x-bc": "saved-bc",
                "x-of-rev": CURRENT_REVISION,
                "x-hash": "a2Zk9Nmfj1k1N8A8WIJvRcguHnRWvXhjCtx0zEzv",
                "Cookie": "sess=fictional; auth_id=612365673",
                "app-token": "33d57ade8c02dbc5a333db99ff9ae26a",
            },
        }
        exec(CODE, self.ns)
        self.ns["dynamic_rules"] = self.ns["load_dynamic_rules"]()

    def mock_cdn(self, hash_values, key_values):
        hashes = iter(hash_values)
        keys = iter(key_values)
        calls = []

        def fake_get(url, headers=None, timeout=None, **kwargs):
            calls.append({"url": url, "headers": dict(headers or {}), **kwargs})
            if "/hash/" in url:
                value = next(hashes)
                if isinstance(value, Exception):
                    raise value
                if isinstance(value, Mock):
                    return value
                return response(200, value)
            if "/key/" in url:
                value = next(keys)
                if isinstance(value, Exception):
                    raise value
                if isinstance(value, Mock):
                    return value
                return response(200, value)
            raise AssertionError(f"unexpected request: {url}")

        self.ns["requests"].get.side_effect = fake_get
        return calls

    def test_create_auth_keeps_saved_x_bc_and_session_cookies(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "Configs" / "OnlyFans"
            config.mkdir(parents=True)
            auth = {
                "user-agent": "Mozilla/5.0 test-browser",
                "user-id": "612365673",
                "x-bc": "saved-browser-bc",
                "x-hash": "stale-hash",
                "x-of-rev": CURRENT_REVISION,
                "sess": "fictional-session",
                "st": "fictional-st",
                "fp": "saved-browser-bc",
                "csrf": "fictional-csrf",
                "lang": "it",
                "__cf_bm": "must-not-forward",
                "_cfuvid": "must-not-forward",
            }
            (config / "Auth.json").write_text(json.dumps(auth), encoding="utf-8")
            self.ns["__file__"] = str(Path(directory) / "OnlyFans.py")
            headers = self.ns["create_auth"]()
        self.assertEqual(headers["x-bc"], "saved-browser-bc")
        self.assertEqual(headers["x-hash"], "")
        self.assertEqual(headers["Referer"], "https://onlyfans.com/")
        self.assertIn("csrf=fictional-csrf", headers["Cookie"])
        self.assertIn("lang=it", headers["Cookie"])
        self.assertIn("fp=saved-browser-bc", headers["Cookie"])
        self.assertNotIn("must-not-forward", headers["Cookie"])

    def test_current_revision_signature_matches_browser_dump(self):
        calls = self.mock_cdn(["fresh-hash"], [])
        headers = self.ns["build_signed_headers"](
            "/users/32479757/posts/photos", PHOTO_QUERY
        )
        self.assertEqual(headers["time"], "1798011575347")
        self.assertEqual(
            headers["sign"],
            "70042:e2c2803aa4db16ede373d9a335a046be6ab830da:95b:6b2a93ea",
        )
        self.assertEqual(headers["x-of-rev"], CURRENT_REVISION)
        self.assertEqual(headers["app-token"], "33d57ade8c02dbc5a333db99ff9ae26a")

        # The signed message must use the relative path with exact query order.
        expected_message = "\n".join([
            "K0uTqWktokZMEB3fKr8gxUYJ2uKFPddt",
            "1798011575347",
            PHOTO_PATH,
            "612365673",
        ])
        self.assertEqual(
            hashlib.sha1(expected_message.encode("utf-8")).hexdigest(),
            "e2c2803aa4db16ede373d9a335a046be6ab830da",
        )

        token_urls = [call["url"] for call in calls]
        self.assertEqual(token_urls, [
            "https://cdn2.onlyfans.com/hash/?u=612365673",
        ])
        for call in calls:
            self.assertNotIn("Cookie", call["headers"])
            self.assertNotIn("cookie", call["headers"])
            self.assertEqual(call["headers"]["User-Agent"], "Mozilla/5.0 test-browser")
        self.assertEqual(headers["x-hash"], "fresh-hash")
        self.assertEqual(headers["x-bc"], "saved-bc")

    def test_stale_saved_x_hash_is_replaced_and_refreshed_after_ttl(self):
        self.mock_cdn(["fresh-1", "fresh-2"], [])
        first = self.ns["build_signed_headers"]("/users/me")
        second = self.ns["build_signed_headers"]("/users/me")
        self.assertEqual(first["x-hash"], "fresh-1")
        self.assertEqual(second["x-hash"], "fresh-1")
        self.assertEqual(self.ns["requests"].get.call_count, 1)

        self.clock.mono += 11
        third = self.ns["build_signed_headers"]("/users/me")
        self.assertEqual(third["x-hash"], "fresh-2")
        self.assertEqual(self.ns["requests"].get.call_count, 2)
        for headers in (first, second, third):
            self.assertNotEqual(headers.get("x-hash"), self.ns["API_HEADER"]["x-hash"])
            self.assertEqual(headers["x-bc"], "saved-bc")

    def test_failed_hash_fetch_omits_x_hash_instead_of_reusing_saved_value(self):
        self.mock_cdn([RuntimeError("offline")], [])
        headers = self.ns["build_signed_headers"]("/users/me")
        self.assertNotIn("x-hash", headers)
        self.assertNotIn("a2Zk9Nmfj1k1N8A8WIJvRcguHnRWvXhjCtx0zEzv", headers.values())
        self.assertIn("sign", headers)
        self.assertEqual(headers["x-bc"], "saved-bc")

    def test_empty_or_invalid_hash_response_is_not_sent(self):
        for bad in ("", "two words", response(500, "server error")):
            with self.subTest(bad=bad):
                self.ns = {**self.ns}
                self.ns["requests"] = Mock()
                exec(CODE, self.ns)
                self.ns["dynamic_rules"] = self.ns["load_dynamic_rules"]()
                self.mock_cdn([bad], [])
                headers = self.ns["build_signed_headers"]("/users/me")
                self.assertNotIn("x-hash", headers)
                self.assertEqual(headers["x-bc"], "saved-bc")

    def test_saved_x_bc_is_never_rotated(self):
        self.ns["requests"].get.side_effect = AssertionError("/key/ must not be fetched")
        headers = self.ns["build_signed_headers"]("/users/me")
        self.assertEqual(headers["x-bc"], "saved-bc")

    def test_missing_saved_x_bc_fetches_key_token_once(self):
        self.ns["API_HEADER"]["x-bc"] = ""
        calls = self.mock_cdn(["fresh-hash"], ["fetched-bc"])
        headers = self.ns["build_signed_headers"]("/users/me")
        self.assertEqual(headers["x-bc"], "fetched-bc")
        self.assertEqual([call["url"] for call in calls], [
            "https://cdn2.onlyfans.com/key/",
            "https://cdn2.onlyfans.com/hash/?u=612365673",
        ])

    def test_older_saved_revision_uses_newest_captured_rules_and_header(self):
        self.ns["API_HEADER"]["x-of-rev"] = "202609171554-a5a528bc87"
        calls = self.mock_cdn(["fresh-hash"], [])
        rules = self.ns["load_dynamic_rules"]()
        self.assertEqual(rules["x-of-rev"], CURRENT_REVISION)
        self.assertEqual(rules["format"], "70042:{}:{:x}:6b2a93ea")
        self.ns["dynamic_rules"] = rules
        headers = self.ns["build_signed_headers"]("/users/me")
        self.assertEqual(headers["x-of-rev"], CURRENT_REVISION)
        self.assertNotIn(
            self.ns["DYNAMIC_RULES_URL"], [call["url"] for call in calls]
        )

    def test_unversioned_public_mirror_never_replaces_captured_rules(self):
        newer_client = "202701010000-deadbeef00"
        self.ns["API_HEADER"]["x-of-rev"] = newer_client
        stale_mirror = {
            "static_param": "sA32k1n9nB8zA91Eo8Ku4rnPbwTKf81Y",
            "format": "68463:{}:{:x}:6b002f45",
            "checksum_indexes": [0],
            "checksum_constant": 1,
            "app_token": "33d57ade8c02dbc5a333db99ff9ae26a",
        }

        def fake_get(url, headers=None, timeout=None, **kwargs):
            if url == self.ns["DYNAMIC_RULES_URL"]:
                return response(200, payload=stale_mirror)
            raise AssertionError(f"unexpected request: {url}")

        self.ns["requests"].get.side_effect = fake_get
        rules = self.ns["load_dynamic_rules"]()
        self.assertEqual(rules["x-of-rev"], CURRENT_REVISION)
        self.assertEqual(rules["format"], "70042:{}:{:x}:6b2a93ea")

    def test_versioned_newer_public_mirror_is_used_with_matching_header(self):
        newer_client = "202701010000-deadbeef00"
        self.ns["API_HEADER"]["x-of-rev"] = newer_client
        newer_rules = {
            "static_param": "fresh-public-static-param",
            "format": "80000:{}:{:x}:abcdef12",
            "checksum_indexes": [0],
            "checksum_constant": 2,
            "x-of-rev": newer_client,
        }

        def fake_get(url, headers=None, timeout=None, **kwargs):
            if url == self.ns["DYNAMIC_RULES_URL"]:
                return response(200, payload=newer_rules)
            if "/key/" in url:
                return response(200, "fresh-bc")
            if "/hash/" in url:
                return response(200, "fresh-hash")
            raise AssertionError(f"unexpected request: {url}")

        self.ns["requests"].get.side_effect = fake_get
        rules = self.ns["load_dynamic_rules"]()
        self.assertEqual(rules, newer_rules)
        self.ns["dynamic_rules"] = rules
        headers = self.ns["build_signed_headers"]("/users/me")
        self.assertEqual(headers["x-of-rev"], newer_client)

    def test_signed_headers_drop_stale_revision_if_rules_are_unversioned(self):
        calls = self.mock_cdn(["fresh-hash"], [])
        self.ns["dynamic_rules"] = {
            key: value
            for key, value in self.ns["CAPTURED_DYNAMIC_RULESETS"][CURRENT_REVISION].items()
        }
        headers = self.ns["build_signed_headers"]("/users/me")
        self.assertNotIn("x-of-rev", headers)
        self.assertEqual(len(calls), 1)

    def test_api_403_force_refreshes_tokens_and_retries_once(self):
        api_calls = []

        def fake_get(url, headers=None, timeout=None, params=None, **kwargs):
            if "/hash/" in url:
                value = "hash-1" if not api_calls else "hash-2"
                return response(200, value)
            if "/key/" in url:
                raise AssertionError("/key/ must not be fetched")
            api_calls.append({"url": url, "headers": dict(headers or {})})
            if len(api_calls) == 1:
                return response(403)
            return response(200, payload={"id": 612365673, "isAuth": True})

        self.ns["requests"].get.side_effect = fake_get
        result = self.ns["_api_request_once"]("/users/me", {})
        self.assertEqual(result, {"id": 612365673, "isAuth": True})
        self.assertEqual(len(api_calls), 2)
        first, second = api_calls[0]["headers"], api_calls[1]["headers"]
        self.assertEqual(first["x-hash"], "hash-1")
        self.assertEqual(second["x-hash"], "hash-2")
        self.assertEqual(first["x-bc"], "saved-bc")
        self.assertEqual(second["x-bc"], "saved-bc")
        self.assertEqual(self.prints, [])


if __name__ == "__main__":
    unittest.main()
