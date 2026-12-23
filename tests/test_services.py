"""Session and installer tests use temporary files and never real credentials."""
import io
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Site"))
import OnlySnapServices as services


OF_HEADERS = "User-Agent: test-browser\nuser-id: 12345\nx-bc: fingerprint\nx-hash: hash-value\nx-of-rev: revision\nCookie: sess=test-session; auth_id=12345; fp=fingerprint"
PATREON_HEADERS = "user-agent\ntest-browser\ncookie\nsession_id=test-session; extra=test\nx-csrf-signature\ntest-csrf"


class VersionTests(unittest.TestCase):
    def check_remote(self, source, status=200, current="1.1.0"):
        response = io.BytesIO(source)
        response.status = status
        messages = []
        with patch.object(services, "APP_VERSION", current), patch.object(services, "urlopen", return_value=response) as get:
            result = services.check_for_update(messages.append)
        get.assert_called_once_with("https://raw.githubusercontent.com/jordon31/OnlySnap/main/OnlySnap.py", timeout=5)
        self.assertTrue(response.closed)
        return result, messages

    def test_only_newer_numeric_versions_trigger_an_update(self):
        for local, remote, newer in (
            ("1.1.0", "1.0.7", False), ("1.1.0", "1.1.0", False),
            ("1.1.0", "1.1.1", True), ("1.9.9", "1.10.0", True),
            ("1.10.0", "1.9.9", False), ("1.1.0", "2.0.0", True),
        ):
            with self.subTest(local=local, remote=remote):
                source = f"# OnlySnap\r\nCURRENT_VERSION = '{remote}'\r\n".encode()
                result, messages = self.check_remote(source, current=local)
                self.assertEqual(result, remote if newer else None)
                self.assertEqual(any("Update available" in msg for msg in messages), newer)

    def test_incomplete_or_invalid_responses_are_not_announcements(self):
        for data, status in (
            (b'<html>Unavailable</html>', 200), (b'CURRENT_VERSION = "1.2.3-beta"', 200),
            (b'# CURRENT_VERSION = "9.0.0"', 200), (b'CURRENT_VERSION = "2.0.0"', 404),
            (b'\xff', 200),
        ):
            with self.subTest(data=data):
                result, messages = self.check_remote(data, status)
                self.assertIsNone(result)
                self.assertIn("Could not check", messages[-1])

    def test_timeout_finishes_the_check_without_claiming_an_update(self):
        messages = []
        with patch.object(services, "urlopen", side_effect=TimeoutError()):
            self.assertIsNone(services.check_for_update(messages.append))
        self.assertIn("Could not check", messages[-1])


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        self.override = patch.object(services, "CONFIG_DIR", self.directory)
        self.override.start()

    def tearDown(self):
        self.override.stop()
        self.temporary.cleanup()

    def test_both_header_formats_and_json(self):
        of = services.parse_headers("onlyfans", OF_HEADERS)
        self.assertEqual(of["sess"], "test-session")
        self.assertEqual(of["user-id"], "12345")
        self.assertEqual(of["x-hash"], "hash-value")
        self.assertEqual(of, services.parse_headers("onlyfans", json.dumps(of)))
        patreon = services.parse_headers("patreon", PATREON_HEADERS)
        self.assertEqual(patreon["x-csrf-signature"], "test-csrf")
        self.assertIn("session_id=test-session", patreon["cookie"])

    def test_invalid_paste_does_not_overwrite_good_session(self):
        services.save_auth("onlyfans", OF_HEADERS)
        path = services._auth_path("onlyfans")
        original = path.read_bytes()
        with self.assertRaises(services.ServiceError) as error:
            services.save_auth("onlyfans", "cookie: sess=secret-invalid")
        self.assertNotIn("secret-invalid", str(error.exception))
        self.assertEqual(path.read_bytes(), original)

    def test_failed_atomic_replace_keeps_existing_session(self):
        services.save_auth("onlyfans", OF_HEADERS)
        path = services._auth_path("onlyfans")
        original = path.read_bytes()
        with patch.object(services.os, "replace", side_effect=OSError("locked")):
            with self.assertRaises(services.ServiceError):
                services.save_auth("onlyfans", OF_HEADERS.replace("test-session", "new-session"))
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse(list(path.parent.glob(".onlysnap-*.tmp")))

    def test_anonymous_onlyfans_user_id_is_not_accepted(self):
        with self.assertRaises(services.ServiceError):
            services.save_auth("onlyfans", OF_HEADERS.replace("12345", "0"))

    def test_fingerprint_cookie_cannot_replace_required_api_header(self):
        without_header = OF_HEADERS.replace("x-bc: fingerprint\n", "")
        with self.assertRaisesRegex(services.ServiceError, "x-bc"):
            services.save_auth("onlyfans", without_header)

    def test_explicit_header_and_cookie_fingerprint_remain_separate(self):
        data = services.parse_headers("onlyfans", OF_HEADERS.replace("fp=fingerprint", "fp=other-cookie-value"))
        self.assertEqual(data["x-bc"], "fingerprint")
        self.assertEqual(data["fp"], "other-cookie-value")

    def test_onlyfans_session_captures_csrf_and_language_cookies(self):
        raw = OF_HEADERS.replace(
            "fp=fingerprint",
            "fp=fingerprint; csrf=test-csrf; st=test-state; lang=it",
        )
        data = services.parse_headers("onlyfans", raw)
        self.assertEqual(data["csrf"], "test-csrf")
        self.assertEqual(data["st"], "test-state")
        self.assertEqual(data["lang"], "it")
        self.assertEqual(data, services.parse_headers("onlyfans", json.dumps(data)))

    def test_cloudflare_bot_cookies_are_not_stored_in_session(self):
        raw = OF_HEADERS.replace(
            "Cookie: sess=test-session; auth_id=12345; fp=fingerprint",
            "Cookie: sess=test-session; auth_id=12345; st=state; fp=fingerprint; __cf_bm=cf-value; _cfuvid=cf-uvid",
        ) + "\ncf_bm: header-cf-value\ncfuvid: header-cf-uvid"
        data = services.parse_headers("onlyfans", raw)
        self.assertEqual(data["sess"], "test-session")
        self.assertEqual(data["st"], "state")
        self.assertEqual(data["fp"], "fingerprint")
        self.assertNotIn("cf_bm", data)
        self.assertNotIn("cfuvid", data)
        self.assertNotIn("cf-value", json.dumps(data))
        self.assertNotIn("cf-uvid", json.dumps(data))
        # JSON pastes (including an older Auth.json) must drop them as well.
        parsed_json = services.parse_headers("onlyfans", json.dumps({
            **data, "cf_bm": "cf-value", "cfuvid": "cf-uvid",
        }))
        self.assertNotIn("cf_bm", parsed_json)
        self.assertNotIn("cfuvid", parsed_json)

    def test_mixed_onlyfans_accounts_are_rejected(self):
        with self.assertRaisesRegex(services.ServiceError, "different sessions"):
            services.save_auth("onlyfans", OF_HEADERS.replace("auth_id=12345", "auth_id=67890"))

    def test_status_never_contains_session_values(self):
        status = services.save_auth("patreon", PATREON_HEADERS)
        self.assertTrue(status["configured"])
        self.assertFalse(status["connected"])
        encoded = json.dumps(status)
        self.assertNotIn("test-session", encoded)
        self.assertNotIn("test-csrf", encoded)
        self.assertEqual(status["method"], "manual")

    def test_new_account_does_not_inherit_old_optional_headers(self):
        services.save_auth("onlyfans", OF_HEADERS)
        replacement = "user-agent: browser\nuser-id: 555\nx-bc: new\ncookie: sess=new-session"
        services.save_auth("onlyfans", replacement)
        data = services._load_json(services._auth_path("onlyfans"))
        self.assertEqual(data["user-id"], "555")
        self.assertEqual(data["x-hash"], "")
        self.assertEqual(data["x-of-rev"], "")

    def test_config_defaults_copied_and_existing_config_preserved(self):
        folder = self.directory / "OnlyFans"
        folder.mkdir()
        (folder / "Config.json.example").write_text('{"settings":{"thread_workers_count":5}}')
        services.save_auth("onlyfans", OF_HEADERS)
        self.assertEqual(services._load_json(folder / "Config.json")["settings"]["thread_workers_count"], 5)
        (folder / "Config.json").write_text('{"settings":{"thread_workers_count":2}}')
        services.save_auth("onlyfans", OF_HEADERS)
        self.assertEqual(services._load_json(folder / "Config.json")["settings"]["thread_workers_count"], 2)

    def test_header_injection_and_wrong_platform_rejected(self):
        with self.assertRaises(services.ServiceError):
            services.parse_headers("onlyfans", {"user-agent": "browser\r\ncookie: secret"})
        with self.assertRaises(services.ServiceError):
            services.save_auth("../elsewhere", OF_HEADERS)

    def test_disconnect_removes_only_requested_session(self):
        services.save_auth("onlyfans", OF_HEADERS)
        services.save_auth("patreon", PATREON_HEADERS)
        self.assertFalse(services.disconnect_auth("onlyfans")["configured"])
        self.assertTrue(services.auth_status("patreon")["configured"])

    def test_manual_cli_reads_paste_without_clipboard(self):
        with patch("builtins.input", side_effect=OF_HEADERS.splitlines() + ["END"]), patch("sys.stdout", new_callable=io.StringIO):
            status = services.manual_auth_cli("onlyfans")
        self.assertTrue(status["configured"])

    def test_macos_and_linux_auto_fall_back_to_manual(self):
        for system in ("Darwin", "Linux"):
            with self.subTest(system=system), \
                    patch.object(services.system_platform, "system", return_value=system), \
                    patch.object(services, "manual_auth_cli") as manual, \
                    patch.object(services, "capture_browser_auth") as automatic, \
                    patch("sys.stdout", new_callable=io.StringIO) as output:
                self.assertEqual(services.cookie_cli("patreon", ["--auto"]), 0)
                manual.assert_called_once_with("patreon")
                automatic.assert_not_called()
                self.assertIn("Windows desktop only", output.getvalue())

    def test_browser_login_is_only_available_on_local_windows(self):
        executable = self.directory / "test-browser"
        executable.write_bytes(b"fixture")
        cases = (
            ("Windows", {}, True),
            ("Darwin", {}, False),
            ("Linux", {}, False),
            ("Windows", {"ONLYSNAP_AUTH_MODE": "manual"}, False),
            ("Windows", {"SSH_CONNECTION": "remote session"}, False),
            ("Windows", {"SSH_TTY": "remote terminal"}, False),
        )
        for system, environment, available in cases:
            with self.subTest(system=system, environment=environment), \
                    patch.object(services.system_platform, "system", return_value=system), \
                    patch.dict(services.os.environ, {"ONLYSNAP_AUTH_MODE": "", "SSH_CONNECTION": "", "SSH_TTY": "", **environment}), \
                    patch.object(services, "_browser_candidates", return_value={"chrome": [str(executable)]}), \
                    patch.object(services, "_default_browser", return_value="chrome"), \
                    patch.object(services.importlib.util, "find_spec", return_value=object()):
                status = services.browser_status()
                self.assertEqual(status["autoLoginAvailable"], available)
                self.assertEqual(status["manualOnly"], not available)
                if not available:
                    self.assertIn("manual paste", status["message"])
                    self.assertNotIn("Install", status["message"])

    def test_macos_and_linux_direct_capture_rejected_before_browser_inspection(self):
        for system in ("Darwin", "Linux"):
            with self.subTest(system=system), \
                    patch.object(services.system_platform, "system", return_value=system), \
                    patch.object(services, "browser_status") as status, \
                    patch.object(services, "save_auth") as save:
                with self.assertRaisesRegex(services.ServiceError, "manual paste"):
                    services.capture_browser_auth("onlyfans")
                status.assert_not_called()
                save.assert_not_called()

    def _login_response(self, headers=None, payload=None, status=200, url="https://onlyfans.com/api2/v2/users/me"):
        headers = headers if headers is not None else {
            "user-agent": "test-browser", "user-id": "12345", "x-bc": "api-fingerprint", "x-hash": "api-hash",
            "cookie": "sess=test-session; auth_id=12345; fp=cookie-fingerprint",
        }
        return SimpleNamespace(status=status, request=SimpleNamespace(url=url, all_headers=Mock(return_value=headers)),
                               json=Mock(return_value=payload if payload is not None else {"id": 12345, "isAuth": True}))

    def _fake_browser(self, cancelled=None, initially_anonymous=False, responses=None, reset_failure=False):
        lifecycle = []
        context = SimpleNamespace(events=[], pages=[])
        responses = list(responses) if responses is not None else [self._login_response()]
        def on(event, handler):
            self.assertEqual(event, "response")
            context.events.append("listener")
            context.observe = handler
        def wait(milliseconds):
            if cancelled:
                cancelled.set()
            elif responses:
                context.observe(responses.pop(0))
            else:
                raise AssertionError("No more mocked browser responses")
        context.on = on
        context.close = lambda: lifecycle.append("browser closed")
        context.cookies = Mock(side_effect=AssertionError("Capture must not merge the browser cookie jar"))
        context.clear_cookies = Mock(side_effect=lambda: context.events.append("cookies cleared"))
        def clear_storage(method, params):
            context.events.append("storage cleared")
            if reset_failure:
                raise RuntimeError("simulated storage failure")
        context.protocol = SimpleNamespace(send=Mock(side_effect=clear_storage), detach=Mock(side_effect=lambda: context.events.append("protocol detached")))
        context.new_cdp_session = Mock(return_value=context.protocol)
        def navigate(*args, **kwargs):
            context.events.append("navigate")
            if initially_anonymous:
                context.observe(self._login_response(payload={"id": 0, "isAuth": False}))
        def new_page():
            context.events.append("new page")
            page = SimpleNamespace(goto=navigate, wait_for_timeout=wait,
                                   evaluate=Mock(side_effect=AssertionError("Do not synthesize request headers")))
            def close_page():
                context.events.append("page closed")
                context.pages.remove(page)
            page.close = close_page
            context.pages.append(page)
            return page
        context.new_page = Mock(side_effect=new_page)
        new_page()
        context.events.clear()
        context.launch = Mock(return_value=context)
        playwright = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=context.launch))
        class Manager:
            def __enter__(self):
                lifecycle.append("driver opened")
                return playwright
            def __exit__(self, *args):
                lifecycle.append("driver stopped")
        package, module = ModuleType("playwright"), ModuleType("playwright.sync_api")
        module.sync_playwright = Manager
        module.Error = type("PlaywrightError", (Exception,), {})
        module.fixture_context = context
        package.sync_api = module
        return {"playwright": package, "playwright.sync_api": module}, lifecycle

    def test_auto_waits_for_actual_api_header_and_closes_browser_before_driver(self):
        modules, lifecycle = self._fake_browser(initially_anonymous=True)
        status = {"playwright_installed": True, "available": [{"id": "chrome", "name": "Chrome", "path": "fake"}]}
        with patch.dict(sys.modules, modules), patch.object(services, "ROOT", self.directory), \
                patch.object(services, "_manual_only", return_value=False), \
                patch.object(services, "browser_status", return_value=status):
            result = services.capture_browser_auth("onlyfans")
        self.assertTrue(result["configured"])
        saved = services._load_json(services._auth_path("onlyfans"))
        self.assertEqual(saved["x-bc"], "api-fingerprint")
        self.assertEqual(saved["fp"], "cookie-fingerprint")
        self.assertEqual(saved["x-hash"], "api-hash")
        self.assertEqual(lifecycle, ["driver opened", "browser closed", "driver stopped"])

    def test_failed_and_incomplete_responses_never_mix_headers_into_the_saved_account(self):
        failed = self._login_response(status=400)
        incomplete = self._login_response(headers={"user-agent": "old-browser", "user-id": "12345", "x-hash": "old-hash", "x-of-rev": "old-rev", "cookie": "sess=old-session; auth_id=12345"})
        valid = self._login_response(headers={"user-agent": "new-browser", "user-id": "67890", "x-bc": "new-fingerprint", "cookie": "sess=new-session; auth_id=67890; fp=new-cookie-fingerprint", "sign": "ephemeral-sign", "time": "ephemeral-time"}, payload={"id": 67890, "isAuth": True})
        modules, _ = self._fake_browser(responses=[failed, incomplete, valid])
        status = {"playwright_installed": True, "available": [{"id": "chrome", "name": "Chrome", "path": "fake"}]}
        with patch.dict(sys.modules, modules), patch.object(services, "ROOT", self.directory), \
                patch.object(services, "_manual_only", return_value=False), patch.object(services, "browser_status", return_value=status):
            services.capture_browser_auth("onlyfans")
        saved = services._load_json(services._auth_path("onlyfans"))
        self.assertEqual((saved["user-id"], saved["sess"], saved["x-bc"], saved["fp"]), ("67890", "new-session", "new-fingerprint", "new-cookie-fingerprint"))
        self.assertEqual((saved["x-hash"], saved["x-of-rev"]), ("", ""))
        self.assertNotIn("sign", saved)
        self.assertNotIn("time", saved)
        modules["playwright.sync_api"].fixture_context.cookies.assert_not_called()
        failed.request.all_headers.assert_not_called()

    def test_onlyfans_requires_a_successful_matching_account_response(self):
        accepted_headers = self._login_response().request.all_headers()
        rejected = [
            self._login_response(status=400), self._login_response(status=401),
            self._login_response(payload={"id": 12345, "isAuth": False}),
            self._login_response(payload={"id": 12345, "isAuth": "true"}),
            self._login_response(payload={"id": 0, "isAuth": True}),
            self._login_response(payload={"id": True, "isAuth": True}),
            self._login_response(payload={"isAuth": True}),
            self._login_response(payload={"id": 67890, "isAuth": True}),
            self._login_response(payload={"id": 12345, "error": {"code": 0}}),
            self._login_response(payload=[{"id": 12345}]),
            self._login_response(url="https://onlyfans.com/api2/v2/chats"),
            self._login_response(url="https://elsewhere.example/api2/v2/users/me"),
            self._login_response(headers={
                **{key: value for key, value in accepted_headers.items() if key != "user-id"},
                "cookie": "sess=another-session",
            }),
            self._login_response(headers={**accepted_headers, "cookie": "sess=another-session; auth_id=67890"}),
        ]
        broken_json = self._login_response()
        broken_json.json.side_effect = ValueError("not JSON")
        rejected.append(broken_json)
        status = {"playwright_installed": True, "available": [{"id": "chrome", "name": "Chrome", "path": "fake"}]}
        final = self._login_response(payload={"id": "12345"})
        modules, _ = self._fake_browser(responses=[*rejected, final])
        with patch.dict(sys.modules, modules), patch.object(services, "ROOT", self.directory), \
                patch.object(services, "_manual_only", return_value=False), patch.object(services, "browser_status", return_value=status), \
                patch.object(services, "save_auth", wraps=services.save_auth) as save:
            services.capture_browser_auth("onlyfans")
        final.json.assert_called_once()
        save.assert_called_once()

    def test_auto_capture_accepts_current_web_users_me_bootstrap_without_user_id_header(self):
        response = self._login_response(headers={
            "user-agent": "Mozilla/5.0 test-browser",
            "x-bc": "browser-bc-token",
            "cookie": "fp=browser-bc-token; lang=it; csrf=browser-csrf; st=browser-st; sess=browser-session; auth_id=12345",
        }, payload={"id": 12345, "isAuth": True})
        modules, _ = self._fake_browser(responses=[response])
        status = {"playwright_installed": True, "available": [{"id": "chrome", "name": "Chrome", "path": "fake"}]}
        with patch.dict(sys.modules, modules), patch.object(services, "ROOT", self.directory), \
                patch.object(services, "_manual_only", return_value=False), patch.object(services, "browser_status", return_value=status):
            result = services.capture_browser_auth("onlyfans", browser="auto")
        self.assertTrue(result["configured"])
        saved = services._load_json(services._auth_path("onlyfans"))
        self.assertEqual(saved["user-id"], "12345")
        self.assertEqual(saved["x-bc"], "browser-bc-token")
        self.assertEqual(saved["csrf"], "browser-csrf")
        self.assertEqual(saved["lang"], "it")
        self.assertEqual(saved["st"], "browser-st")

    def test_rejected_account_response_times_out_without_replacing_saved_auth(self):
        services.save_auth("onlyfans", OF_HEADERS)
        original = services._auth_path("onlyfans").read_bytes()
        modules, lifecycle = self._fake_browser(responses=[self._login_response(status=400)])
        status = {"playwright_installed": True, "available": [{"id": "chrome", "name": "Chrome", "path": "fake"}]}
        with patch.dict(sys.modules, modules), patch.object(services, "ROOT", self.directory), \
                patch.object(services, "_manual_only", return_value=False), patch.object(services, "browser_status", return_value=status), \
                patch.object(services.time, "monotonic", side_effect=[0, 1, 16]):
            with self.assertRaisesRegex(services.ServiceError, "timed out"):
                services.capture_browser_auth("onlyfans", timeout=15)
        self.assertEqual(services._auth_path("onlyfans").read_bytes(), original)
        self.assertEqual(lifecycle, ["driver opened", "browser closed", "driver stopped"])

    def test_switch_account_resets_only_owned_profile_once_before_capture(self):
        modules, lifecycle = self._fake_browser()
        context = modules["playwright.sync_api"].fixture_context
        status = {"playwright_installed": True, "available": [{"id": "chrome", "name": "Chrome", "path": "fake"}]}
        with patch.dict(sys.modules, modules), patch.object(services, "ROOT", self.directory), \
                patch.object(services, "_manual_only", return_value=False), patch.object(services, "browser_status", return_value=status):
            services.capture_browser_auth("onlyfans", switch_account=True)
        context.clear_cookies.assert_called_once_with()
        context.new_page.assert_called_once_with()
        self.assertEqual(context.events, ["new page", "page closed", "cookies cleared", "storage cleared", "storage cleared", "protocol detached", "listener", "navigate"])
        self.assertEqual([call.args for call in context.protocol.send.call_args_list], [
            ("Storage.clearDataForOrigin", {"origin": "https://onlyfans.com", "storageTypes": "all"}),
            ("Storage.clearDataForOrigin", {"origin": "https://www.onlyfans.com", "storageTypes": "all"}),
        ])
        self.assertEqual(context.launch.call_args.args[0], str(self.directory / ".onlysnap" / "browser-profiles" / "onlyfans" / "chrome"))
        self.assertEqual(lifecycle, ["driver opened", "browser closed", "driver stopped"])

    def test_switch_cancel_or_reset_failure_keeps_previous_saved_auth(self):
        services.save_auth("onlyfans", OF_HEADERS)
        original = services._auth_path("onlyfans").read_bytes()
        status = {"playwright_installed": True, "available": [{"id": "chrome", "name": "Chrome", "path": "fake"}]}
        for reset_failure in (False, True):
            cancelled = threading.Event()
            modules, lifecycle = self._fake_browser(cancelled=cancelled, reset_failure=reset_failure)
            with self.subTest(reset_failure=reset_failure), patch.dict(sys.modules, modules), patch.object(services, "ROOT", self.directory), \
                    patch.object(services, "_manual_only", return_value=False), patch.object(services, "browser_status", return_value=status):
                with self.assertRaises(services.ServiceError):
                    services.capture_browser_auth("onlyfans", switch_account=True, cancel_event=cancelled)
            self.assertEqual(services._auth_path("onlyfans").read_bytes(), original)
            self.assertEqual(lifecycle, ["driver opened", "browser closed", "driver stopped"])

    def test_remembered_login_does_not_clear_browser_storage(self):
        modules, _ = self._fake_browser()
        status = {"playwright_installed": True, "available": [{"id": "chrome", "name": "Chrome", "path": "fake"}]}
        with patch.dict(sys.modules, modules), patch.object(services, "ROOT", self.directory), \
                patch.object(services, "_manual_only", return_value=False), patch.object(services, "browser_status", return_value=status):
            services.capture_browser_auth("onlyfans")
        context = modules["playwright.sync_api"].fixture_context
        context.clear_cookies.assert_not_called()
        context.new_cdp_session.assert_not_called()

    def test_patreon_uses_one_successful_requests_cookie_and_headers(self):
        response = self._login_response(url="https://www.patreon.com/home", headers={"user-agent": "patreon-browser", "cookie": "session_id=one-request-session", "x-csrf-signature": "one-request-csrf"})
        modules, _ = self._fake_browser(responses=[response])
        status = {"playwright_installed": True, "available": [{"id": "chrome", "name": "Chrome", "path": "fake"}]}
        with patch.dict(sys.modules, modules), patch.object(services, "ROOT", self.directory), \
                patch.object(services, "_manual_only", return_value=False), patch.object(services, "browser_status", return_value=status):
            services.capture_browser_auth("patreon")
        saved = services._load_json(services._auth_path("patreon"))
        self.assertEqual(saved["cookie"], "session_id=one-request-session")
        self.assertEqual(saved["x-csrf-signature"], "one-request-csrf")
        modules["playwright.sync_api"].fixture_context.cookies.assert_not_called()

    def test_cancelled_browser_login_closes_owned_browser_and_does_not_save(self):
        cancelled = threading.Event()
        modules, lifecycle = self._fake_browser(cancelled)
        status = {"playwright_installed": True, "available": [{"id": "chrome", "name": "Chrome", "path": "fake"}]}
        with patch.dict(sys.modules, modules), patch.object(services, "ROOT", self.directory), \
                patch.object(services, "_manual_only", return_value=False), \
                patch.object(services, "browser_status", return_value=status):
            with self.assertRaisesRegex(services.ServiceError, "cancelled"):
                services.capture_browser_auth("onlyfans", cancel_event=cancelled)
        self.assertFalse(services._auth_path("onlyfans").exists())
        self.assertEqual(lifecycle, ["driver opened", "browser closed", "driver stopped"])


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        services._PROBE_CACHE.clear()
        # Resolve the host platform before subprocess.run is mocked below.
        services.system_platform.system()

    def tearDown(self):
        self.temporary.cleanup()

    def test_file_presence_is_not_enough_and_probe_is_cached(self):
        executable = self.directory / "ffmpeg.exe"
        executable.write_bytes(b"broken")
        with patch.object(services.subprocess, "run", side_effect=OSError("not an executable")) as run:
            self.assertFalse(services._probe("ffmpeg", executable)[0])
            self.assertFalse(services._probe("ffmpeg", executable)[0])
            self.assertEqual(run.call_count, 1)

    def test_bento_help_nonzero_exit_is_supported(self):
        executable = self.directory / "mp4decrypt"
        executable.write_bytes(b"fake")
        response = subprocess.CompletedProcess([], 1, "MP4 Decrypter - Version 1.4\n(Bento4 Version 1.6.0.0)\nusage: mp4decrypt")
        with patch.object(services.subprocess, "run", return_value=response):
            self.assertTrue(services._probe("mp4decrypt", executable)[0])

    def test_missing_runtime_is_reported_and_retried_after_cache_expiry(self):
        executable = self.directory / "tool.exe"
        executable.write_bytes(b"fake")
        responses = [subprocess.CompletedProcess([], 0xC0000135, ""),
                     subprocess.CompletedProcess([], 0, "ffmpeg version test")]
        clock = [100.0]
        with patch.object(services.subprocess, "run", side_effect=responses) as run, \
                patch.object(services.system_platform, "system", return_value="Windows"), \
                patch.object(services, "_architecture", return_value="x64"), \
                patch.object(services.time, "monotonic", side_effect=lambda: clock[0]):
            failed = services._probe("ffmpeg", executable)
            self.assertFalse(failed[0])
            self.assertIn("Microsoft Visual C++", failed[2])
            self.assertIn("x64", failed[2])
            self.assertFalse(services._probe("ffmpeg", executable)[0])
            self.assertEqual(run.call_count, 1)
            clock[0] = 116.0
            self.assertTrue(services._probe("ffmpeg", executable)[0])
            self.assertEqual(run.call_count, 2)

    def test_managed_dotnet_binary_failure_has_actionable_message(self):
        message = services._probe_failure_message("You must install or update .NET to run this application", 1)
        self.assertIn("official standalone tool", message)

    def test_path_fallback_skips_broken_local_file(self):
        local, external = self.directory / "local", self.directory / "external"
        with patch.object(services, "_tool_candidates", return_value=iter([local, external])), \
                patch.object(services, "_probe", side_effect=[(False, "", "broken"), (True, "version", "ready")]):
            self.assertEqual(services.resolve_tool("ffmpeg"), str(external))

    def test_extracts_only_expected_binary(self):
        archive, output = self.directory / "bundle.zip", self.directory / "ffmpeg.exe"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("release/bin/ffmpeg.exe", b"executable")
            bundle.writestr("release/bin/other.exe", b"other")
        services._extract_binary(archive, "ffmpeg.exe", output)
        self.assertEqual(output.read_bytes(), b"executable")
        self.assertFalse((self.directory / "other.exe").exists())

    def test_traversal_archive_rejected_without_writes(self):
        archive, output = self.directory / "bundle.zip", self.directory / "ffmpeg.exe"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("../ffmpeg.exe", b"unsafe")
        with self.assertRaises(services.ServiceError):
            services._extract_binary(archive, "ffmpeg.exe", output)
        self.assertFalse(output.exists())

    def test_symlink_archive_rejected(self):
        archive, output = self.directory / "bundle.zip", self.directory / "ffmpeg.exe"
        member = zipfile.ZipInfo("ffmpeg.exe")
        member.external_attr = 0o120777 << 16
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr(member, "../outside")
        with self.assertRaises(services.ServiceError):
            services._extract_binary(archive, "ffmpeg.exe", output)

    def test_ready_tools_never_download(self):
        item = {"id": "ffmpeg", "name": "FFmpeg", "state": "ready", "installable": True}
        with patch.object(services, "tool_status", return_value=[item]), \
                patch.object(services, "_download_spec") as download:
            result = services.install_tools()
        download.assert_not_called()
        self.assertEqual(result[0]["action"], "kept")

    def test_failed_download_is_not_success(self):
        item = {"id": "ffmpeg", "name": "FFmpeg", "state": "missing", "installable": True}
        with patch.object(services, "tool_status", return_value=[item]), \
                patch.object(services, "_download_spec", side_effect=OSError("offline")):
            result = services.install_tools()
        self.assertEqual(result[0]["action"], "failed")
        self.assertFalse(result[0]["success"])
        self.assertEqual(result[0]["state"], "missing")

    def _install_environment(self, binary=b"valid ffmpeg"):
        def download(spec, path, callback, cancel_event):
            with zipfile.ZipFile(path, "w") as bundle:
                bundle.writestr("release/bin/" + services._filename("ffmpeg"), binary)
        def probe(tool, path, refresh=False):
            good = Path(path).read_bytes() == b"valid ffmpeg"
            return good, "test version" if good else "", "Executable verified." if good else "Broken binary."
        return download, probe

    def test_complete_install_protocol_verifies_staged_and_final_binary(self):
        download, probe = self._install_environment()
        with patch.object(services, "ROOT", self.directory), patch.object(services, "SITE_DIR", self.directory / "Site"), \
                patch.object(services.shutil, "which", return_value=None), patch.object(services.os, "get_exec_path", return_value=[]), \
                patch.object(services, "_install_supported", return_value=True), \
                patch.object(services, "_download_spec", return_value={"name": "fixture.zip"}), \
                patch.object(services, "_download", side_effect=download), patch.object(services, "_probe", side_effect=probe) as verify:
            result = services.install_tools(tool="ffmpeg")
        destination = self.directory / "dmr" / services._filename("ffmpeg")
        self.assertEqual(destination.read_bytes(), b"valid ffmpeg")
        self.assertEqual(result[0]["action"], "installed")
        self.assertTrue(result[0]["success"])
        self.assertEqual(result[0]["state"], "ready")
        self.assertGreaterEqual(verify.call_count, 2)
        self.assertFalse(list(destination.parent.glob(".onlysnap-install-*")))

    def test_failed_staging_validation_preserves_existing_binary(self):
        folder = self.directory / "dmr"
        folder.mkdir()
        destination = folder / services._filename("ffmpeg")
        destination.write_bytes(b"old broken binary")
        download, probe = self._install_environment(binary=b"bad replacement")
        with patch.object(services, "ROOT", self.directory), patch.object(services, "SITE_DIR", self.directory / "Site"), \
                patch.object(services.shutil, "which", return_value=None), patch.object(services.os, "get_exec_path", return_value=[]), \
                patch.object(services, "_install_supported", return_value=True), \
                patch.object(services, "_download_spec", return_value={"name": "fixture.zip"}), \
                patch.object(services, "_download", side_effect=download), patch.object(services, "_probe", side_effect=probe):
            result = services.install_tools(tool="ffmpeg")
        self.assertEqual(destination.read_bytes(), b"old broken binary")
        self.assertFalse(result[0]["success"])
        self.assertEqual(result[0]["state"], "broken")

    def test_download_checksum_and_incomplete_response_are_rejected(self):
        class Response(io.BytesIO):
            headers = {"Content-Length": "7"}
        destination = self.directory / "archive"
        spec = {"url": "https://github.com/example", "sha256": hashlib.sha256(b"correct").hexdigest()}
        with patch.object(services, "_request", return_value=Response(b"corrupt")):
            with self.assertRaisesRegex(services.ServiceError, "checksum"):
                services._download(spec, destination)
        with patch.object(services, "_request", return_value=Response(b"short")):
            with self.assertRaisesRegex(services.ServiceError, "incomplete"):
                services._download(spec, destination)

    def test_cancelled_install_does_not_download(self):
        item = {"id": "ffmpeg", "name": "FFmpeg", "state": "missing", "installable": True}
        cancelled = threading.Event()
        cancelled.set()
        with patch.object(services, "tool_status", return_value=[item]), \
                patch.object(services, "_download_spec") as download:
            with self.assertRaises(services.ServiceError):
                services.install_tools(cancel_event=cancelled)
        download.assert_not_called()

    def test_posix_tool_errors_name_detected_platform_without_raw_output(self):
        import errno
        for system, machine, label in (("Darwin", "arm64", "Apple Silicon"),
                                       ("Linux", "aarch64", "Linux (arm64)")):
            with self.subTest(system=system), patch.object(services.system_platform, "system", return_value=system), \
                    patch.object(services.system_platform, "machine", return_value=machine):
                for error in (OSError(errno.ENOEXEC, "private executable detail"),
                              PermissionError("private executable detail")):
                    message = services._probe_failure_message(error=error)
                    self.assertIn(label, message)
                    self.assertNotIn("private executable detail", message)
                self.assertIn(label, services._probe_failure_message("incompatible architecture"))
                with patch.object(services, "_tool_candidates", return_value=[]):
                    unavailable = [t for t in services.tool_status() if not t["installable"]]
                    self.assertTrue(unavailable)
                    self.assertTrue(all(label in t["message"] for t in unavailable))

    def test_unsupported_architecture_is_explicit(self):
        with patch.object(services.system_platform, "system", return_value="Linux"), \
                patch.object(services.system_platform, "machine", return_value="armv7l"):
            self.assertFalse(services._install_supported("ffmpeg"))
            with self.assertRaises(services.ServiceError):
                services._download_spec("ffmpeg")


if __name__ == "__main__":
    unittest.main()
