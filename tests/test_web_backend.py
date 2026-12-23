"""Offline tests: no real sessions, platform requests, or media downloads."""
import contextlib
import http.client
import importlib
import io
import json
import logging
import queue
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Site"))
web = importlib.import_module("OnlySnapWeb")
worker = importlib.import_module("OnlySnapWorker")


class MainLifecycleTests(unittest.TestCase):
    def test_folder_opener_warms_before_browser_and_closes_on_every_serve_exit(self):
        for ending in (None, KeyboardInterrupt(), RuntimeError("simulated serve failure")):
            with self.subTest(ending=type(ending).__name__):
                events = []
                state = Mock()
                state.close.side_effect = lambda: events.append("state closed")
                server = Mock(server_address=("127.0.0.1", 12345))
                server.server_close.side_effect = lambda: events.append("server closed")

                def bind(port, app_state):
                    self.assertEqual(port, 12345)
                    self.assertIs(app_state, state)
                    events.append("bound")
                    return server

                def serve(**kwargs):
                    events.append("serving")
                    if ending is not None:
                        raise ending

                server.serve_forever.side_effect = serve
                with patch.object(web, "AppState", return_value=state), \
                        patch.object(web, "create_server", side_effect=bind), \
                        patch.object(web.paths, "prewarm_folder_opener", side_effect=lambda: events.append("opener warmed")) as warm, \
                        patch.object(web.paths, "close_folder_opener", side_effect=lambda: events.append("opener closed")) as close, \
                        patch.object(web.webbrowser, "open", side_effect=lambda url: events.append("browser opened")), \
                        contextlib.redirect_stdout(io.StringIO()):
                    if isinstance(ending, RuntimeError):
                        with self.assertRaisesRegex(RuntimeError, "simulated serve failure"):
                            web.main(port=12345)
                    else:
                        self.assertEqual(web.main(port=12345), 0)
                warm.assert_called_once_with()
                close.assert_called_once_with()
                self.assertEqual(events, ["bound", "opener warmed", "browser opened", "serving",
                                          "state closed", "server closed", "opener closed"])


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        (self.folder / "web").mkdir()
        (self.folder / "web" / "index.html").write_text("<!doctype html><title>OnlySnap</title>")
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(patch.object(web, "SITE", self.folder))
        self.stack.enter_context(patch.object(web, "WEB", self.folder / "web"))
        self.auth = self.stack.enter_context(patch.object(web.services, "auth_status", return_value={"configured": False, "method": "manual"}))
        self.browsers = self.stack.enter_context(patch.object(web.services, "browser_status", return_value={"supported": ["chrome"], "available": [], "autoLoginAvailable": False}))
        self.tools = self.stack.enter_context(patch.object(web.services, "tool_status", return_value=[{"id": "ffmpeg", "state": "ready"}]))
        self.stack.enter_context(patch.object(web, "dependency_status", return_value={"ready": True, "items": []}))
        self.state = web.AppState()
        self.server = web.create_server(0, self.state)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.state.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)
        self.stack.close()
        self.temp.cleanup()

    def request(self, method, path, data=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        request_headers = {"Content-Type": "application/json", **(headers or {})}
        payload = json.dumps(data) if data is not None else None
        connection.request(method, path, body=payload, headers=request_headers)
        response = connection.getresponse()
        raw = response.read()
        result = {"status": response.status, "headers": dict(response.getheaders()), "body": raw}
        if response.getheader("Content-Type", "").startswith("application/json"):
            result["json"] = json.loads(raw)
        connection.close()
        return result

    def post(self, path, data, **headers):
        return self.request("POST", path, data, {"X-OnlySnap-Token": self.state.token, **headers})

    def test_state_is_local_and_does_not_load_creators(self):
        with patch.object(self.state, "run_worker") as run:
            response = self.request("GET", "/api/state")
        self.assertEqual(response["status"], 200)
        self.assertFalse(response["json"]["autoLoginAvailable"])
        self.assertEqual(response["json"]["app"]["version"], web.services.APP_VERSION)
        self.assertNotEqual(web.services.APP_VERSION, "unknown")
        self.assertEqual(response["json"]["token"], self.state.token)
        run.assert_not_called()
        self.assertEqual(response["headers"]["Cache-Control"], "no-store")

    def test_static_whitelist_never_serves_configuration(self):
        self.assertEqual(self.request("GET", "/")["status"], 200)
        for route in ("/Configs/OnlyFans/Auth.json", "/../OnlySnap.py", "/%2e%2e/OnlySnap.py", "/OnlySnapServices.py"):
            self.assertEqual(self.request("GET", route)["status"], 404)

    def test_host_origin_and_csrf_are_enforced(self):
        self.assertEqual(self.request("GET", "/api/state", headers={"Host": "attacker.example"})["status"], 403)
        self.assertEqual(self.request("GET", "/api/state", headers={"Origin": "https://attacker.example"})["status"], 403)
        self.assertEqual(self.request("POST", "/api/tools/check", {})["status"], 403)
        self.assertEqual(self.post("/api/tools/check", {}, Origin="http://attacker.example")["status"], 403)
        self.assertEqual(self.post("/api/tools/check", {})["status"], 200)
        self.tools.assert_called_with(refresh=True)

    def test_settings_validation_and_existing_keys(self):
        path = self.folder / "Configs" / "OnlyFans" / "Config.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"comments": {"x": "kept"}, "settings": {"future_option": 7}}))
        good = self.post("/api/settings", {"platform": "onlyfans", "settings": {"thread_workers_count": 8, "download_labels": True}})
        self.assertEqual(good["status"], 200)
        saved = json.loads(path.read_text())
        self.assertEqual(saved["settings"]["future_option"], 7)
        self.assertEqual(saved["comments"]["x"], "kept")
        for changes in ({"thread_workers_count": True}, {"thread_workers_count": 99}, {"custom_filename_prefix": "../../"}, {"invented": True}):
            self.assertEqual(self.post("/api/settings", {"platform": "onlyfans", "settings": changes})["status"], 400)

    def test_creators_require_session(self):
        response = self.request("GET", "/api/creators?platform=onlyfans&refresh=1")
        self.assertEqual(response["status"], 409)
        self.assertEqual(response["json"]["error"], "auth_required")

    def wait_discovery(self):
        deadline = time.monotonic() + 3
        while self.state.discovery["onlyfans"]["status"] == "loading" and time.monotonic() < deadline:
            time.sleep(0.01)
        result = self.request("GET", "/api/creators?platform=onlyfans")["json"]
        self.assertNotEqual(result["status"], "loading")
        return result

    def test_polling_idle_never_starts_discovery(self):
        self.auth.return_value = {"configured": True}
        with patch.object(self.state, "run_worker") as run:
            response = self.request("GET", "/api/creators?platform=onlyfans")
        self.assertEqual(response["json"]["status"], "idle")
        self.assertEqual(self.state.auth_status("onlyfans")["status"], "unverified")
        run.assert_not_called()

    def test_expired_session_is_retained_and_polling_does_not_retry(self):
        self.auth.return_value = {"configured": True}
        with patch.object(self.state, "run_worker", side_effect=web.APIError("Reconnect your account.", 401, "auth_expired")) as run:
            self.request("GET", "/api/creators?platform=onlyfans&refresh=1")
            result = self.wait_discovery()
            self.assertEqual(result["errorCode"], "auth_expired")
            for _ in range(3):
                self.assertEqual(self.request("GET", "/api/creators?platform=onlyfans")["json"], result)
            snapshot = self.request("GET", "/api/state")["json"]
        run.assert_called_once()
        auth = snapshot["platforms"]["onlyfans"]["auth"]
        self.assertEqual(auth["status"], "expired")
        self.assertTrue(auth["configured"])
        self.assertFalse(auth["connected"])
        self.assertEqual(snapshot["platforms"]["onlyfans"]["creators"]["errorCode"], "auth_expired")

    def test_network_error_does_not_label_session_expired(self):
        self.auth.return_value = {"configured": True}
        with patch.object(self.state, "run_worker", side_effect=web.APIError("Check your connection.", 502, "network_error")):
            self.request("GET", "/api/creators?platform=onlyfans&refresh=1")
            self.wait_discovery()
        auth = self.state.auth_status("onlyfans")
        self.assertEqual((auth["status"], auth["errorCode"]), ("error", "network_error"))
        self.assertTrue(auth["configured"])

    def test_verification_requirement_keeps_credentials_and_polling_is_terminal(self):
        self.auth.return_value = {"configured": True}
        auth_file = self.folder / "Configs" / "OnlyFans" / "Auth.json"
        auth_file.parent.mkdir(parents=True)
        auth_file.write_text('{"sess":"fictional-session-for-verification-test"}')
        original = auth_file.read_bytes()
        message = "OnlyFans requires Yoti age verification. Complete verification on OnlyFans, then check your session again."
        with patch.object(self.state, "run_worker", side_effect=web.APIError(message, 409, "verification_required")) as run:
            self.request("GET", "/api/creators?platform=onlyfans&refresh=1")
            result = self.wait_discovery()
            self.assertEqual((result["status"], result["errorCode"], result["error"]), ("error", "verification_required", message))
            for _ in range(3):
                self.assertEqual(self.request("GET", "/api/creators?platform=onlyfans")["json"], result)
                snapshot = self.request("GET", "/api/state")["json"]
        run.assert_called_once()
        auth = snapshot["platforms"]["onlyfans"]["auth"]
        self.assertEqual((auth["status"], auth["errorCode"], auth["message"]), ("verification_required", "verification_required", message))
        self.assertTrue(auth["configured"])
        self.assertFalse(auth["connected"])
        self.assertIsNotNone(auth["checkedAt"])
        self.assertEqual(auth_file.read_bytes(), original)
        self.assertEqual(snapshot["platforms"]["patreon"]["auth"]["status"], "unverified")

    def test_verification_blocks_downloads_until_successful_explicit_recheck(self):
        self.auth.return_value = {"configured": True}
        message = "OnlyFans requires Yoti age verification. Complete verification on OnlyFans, then check your session again."
        creator = {"id": "12", "username": "example", "name": "Example"}
        self.state.set_auth_health("onlyfans", "verification_required", message, "verification_required")
        self.state.discovery["onlyfans"].update(status="ready", creators=[creator])
        with patch.object(self.state, "run_worker") as run:
            response = self.post("/api/jobs", {"platform": "onlyfans", "creators": ["12"]})
        self.assertEqual(response["status"], 409)
        self.assertEqual((response["json"]["error"], response["json"]["message"]), ("verification_required", message))
        run.assert_not_called()
        self.assertIsNone(self.state.active)
        with patch.object(self.state, "run_worker", return_value={"status": "completed", "creators": [creator]}) as run:
            self.request("GET", "/api/creators?platform=onlyfans&refresh=1")
            self.assertEqual(self.wait_discovery()["status"], "ready")
            auth = self.state.auth_status("onlyfans")
            self.assertEqual(auth["status"], "valid")
            self.assertIsNone(auth["errorCode"])
            self.assertTrue(auth["configured"])
            self.assertEqual(self.post("/api/jobs", {"platform": "onlyfans", "creators": ["12"]})["status"], 202)
            self.wait_job()
        self.assertEqual(run.call_count, 2)

    def test_verification_during_download_marks_session_and_prevents_repeated_download(self):
        self.auth.return_value = {"configured": True}
        message = "OnlyFans requires Yoti age verification. Complete verification on OnlyFans, then check your session again."
        self.state.set_auth_health("onlyfans", "valid", "Session verified.")
        self.state.discovery["onlyfans"].update(status="ready", creators=[{"id": "12", "username": "example", "name": "Example"}])
        with patch.object(self.state, "run_worker", side_effect=web.APIError(message, 409, "verification_required")) as run:
            self.assertEqual(self.post("/api/jobs", {"platform": "onlyfans", "creators": ["12"]})["status"], 202)
            self.wait_job()
            job = self.state.history[0]
            self.assertEqual((job["status"], job["errorCode"], job["error"]), ("failed", "verification_required", message))
            self.assertEqual(self.state.auth_status("onlyfans")["status"], "verification_required")
            self.assertEqual(self.post("/api/jobs", {"platform": "onlyfans", "creators": ["12"]})["status"], 409)
        run.assert_called_once()

    def test_verification_status_is_specific_to_onlyfans(self):
        self.auth.return_value = {"configured": True}
        self.state.auth_failure("patreon", web.APIError("Unexpected verification response.", 409, "verification_required"))
        self.assertEqual(self.state.auth_status("patreon")["status"], "error")

    def test_new_saved_auth_resets_expiry_and_discovery(self):
        self.auth.return_value = {"configured": True}
        self.state.set_auth_health("onlyfans", "expired", "Reconnect.", "auth_expired")
        self.state.discovery["onlyfans"].update(status="error", errorCode="auth_expired")
        with patch.object(web.services, "save_auth", return_value={"configured": True}):
            response = self.post("/api/auth/manual", {"platform": "onlyfans", "raw": "fictional headers"})
        self.assertEqual(response["status"], 200)
        self.assertEqual(response["json"]["auth"]["status"], "unverified")
        self.assertIsNone(response["json"]["auth"]["errorCode"])
        self.assertEqual(self.state.discovery["onlyfans"]["status"], "idle")

    def test_external_auth_replacement_resets_health(self):
        self.auth.return_value = {"configured": True, "updated_at": "first"}
        self.state.set_auth_health("onlyfans", "expired", "Reconnect.", "auth_expired")
        self.auth.return_value = {"configured": True, "updated_at": "second"}
        self.assertEqual(self.state.auth_status("onlyfans")["status"], "unverified")

    def test_old_discovery_cannot_verify_externally_replaced_credentials(self):
        self.auth.return_value = {"configured": True, "updated_at": "first"}
        stopped = threading.Event()
        def stale_worker(payload, event, **kwargs):
            event.wait(2)
            stopped.set()
            return {"status": "completed", "creators": [{"id": "12"}]}
        with patch.object(self.state, "run_worker", side_effect=stale_worker):
            self.request("GET", "/api/creators?platform=onlyfans&refresh=1")
            self.auth.return_value = {"configured": True, "updated_at": "second"}
            self.assertEqual(self.state.auth_status("onlyfans")["status"], "unverified")
            self.assertTrue(stopped.wait(1))
            result = self.wait_discovery()
        self.assertEqual((result["status"], result["creators"]), ("idle", []))
        self.assertEqual(self.state.auth_status("onlyfans")["status"], "unverified")

    def test_creator_watchdog_ends_stalled_worker_and_poll_remains_terminal(self):
        self.auth.return_value = {"configured": True}
        stopped = threading.Event()
        def stalled(payload, event, **kwargs):
            event.wait(2)
            stopped.set()
            return {"status": "cancelled"}
        with patch.object(web, "CREATOR_LOAD_TIMEOUT", 0.1), patch.object(self.state, "run_worker", side_effect=stalled) as run:
            self.request("GET", "/api/creators?platform=onlyfans&refresh=1")
            result = self.wait_discovery()
            self.assertTrue(stopped.wait(1))
            self.assertEqual((result["status"], result["errorCode"]), ("error", "timeout"))
            self.assertEqual(self.state.auth_status("onlyfans")["status"], "error")
            self.assertEqual(self.request("GET", "/api/creators?platform=onlyfans")["json"], result)
        run.assert_called_once()

    def test_stop_loading_creators_is_terminal_until_explicit_retry(self):
        self.auth.return_value = {"configured": True}
        with patch.object(self.state, "run_worker", side_effect=lambda payload, event, **kwargs: (event.wait(2), {"status": "cancelled"})[1]) as run:
            self.request("GET", "/api/creators?platform=onlyfans&refresh=1")
            response = self.post("/api/creators/stop", {"platform": "onlyfans"})
            self.assertEqual(response["json"]["status"], "cancelled")
            self.assertEqual(self.wait_discovery()["status"], "cancelled")
            self.assertEqual(self.state.auth_status("onlyfans")["status"], "unverified")
        run.assert_called_once()

    def test_cancelled_worker_cannot_leave_session_checking(self):
        self.auth.return_value = {"configured": True}
        with patch.object(self.state, "run_worker", return_value={"status": "cancelled"}) as run:
            self.request("GET", "/api/creators?platform=onlyfans&refresh=1")
            result = self.wait_discovery()
            self.assertEqual(result["status"], "cancelled")
            self.assertEqual(self.state.auth_status("onlyfans")["status"], "unverified")
            self.assertEqual(self.request("GET", "/api/creators?platform=onlyfans")["json"], result)
        run.assert_called_once()

    def test_successful_empty_creator_list_verifies_session(self):
        self.auth.return_value = {"configured": True}
        with patch.object(self.state, "run_worker", return_value={"status": "completed", "creators": []}):
            self.request("GET", "/api/creators?platform=onlyfans&refresh=1")
            result = self.wait_discovery()
        self.assertEqual((result["status"], result["creators"]), ("ready", []))
        self.assertEqual(self.state.auth_status("onlyfans")["status"], "valid")

    def test_worker_terminal_error_does_not_wait_for_stdout_close(self):
        # A real private worker process that emits its failure and then hangs.
        # No scraper import, real credential access, or platform request occurs.
        script = self.folder / "OnlySnapWorker.py"
        script.write_text('import json, sys, time\nsys.stdin.readline()\nprint(json.dumps({"event":"error","code":"auth_expired","message":"Reconnect."}), flush=True)\ntime.sleep(20)\n')
        started = time.monotonic()
        with self.assertRaises(web.APIError) as caught:
            self.state.run_worker({"action": "creators", "platform": "onlyfans"}, threading.Event(), timeout=10)
        self.assertEqual(caught.exception.code, "auth_expired")
        self.assertLess(time.monotonic() - started, 5)
        self.assertFalse(self.state.processes)

    def test_one_missing_file_never_rounds_up_to_complete(self):
        events = [
            {"event": "progress", "current": 1371, "total": 1372, "message": "Incomplete"},
            {"event": "error", "code": "worker_failed", "message": "One missing file."},
        ]
        script = self.folder / "OnlySnapWorker.py"
        script.write_text("import sys\nsys.stdin.readline()\n" +
                          "".join(f"print({json.dumps(item)!r}, flush=True)\n" for item in events))
        job = {"kind": "download"}
        with self.assertRaises(web.APIError):
            self.state.run_worker({"action": "download", "platform": "onlyfans"},
                                  threading.Event(), job=job, timeout=10)
        self.assertEqual((job["progress"], job["filesCurrent"], job["filesTotal"]), (99, 1371, 1372))

    def test_worker_verification_error_preserves_typed_code_and_safe_message(self):
        script = self.folder / "OnlySnapWorker.py"
        message = "OnlyFans requires Yoti age verification. Complete verification on OnlyFans, then check your session again."
        terminal = {"event": "error", "code": "verification_required", "message": message}
        script.write_text("import json, sys\nsys.stdin.readline()\nprint(" + repr(json.dumps(terminal)) + ", flush=True)\n")
        with self.assertRaises(web.APIError) as caught:
            self.state.run_worker({"action": "creators", "platform": "onlyfans"}, threading.Event(), timeout=10)
        self.assertEqual((caught.exception.status, caught.exception.code, str(caught.exception)), (409, "verification_required", message))
        self.assertFalse(self.state.processes)

    def enable_browser_login(self):
        self.browsers.return_value = {"playwright_installed": True, "autoLoginAvailable": True,
                                      "available": [{"id": "chrome"}, {"id": "brave"}]}
        return self.stack.enter_context(patch.object(web.services, "_manual_only", return_value=False))

    def test_browser_auth_uses_owned_worker_and_resets_old_creator_cache(self):
        self.enable_browser_login()
        self.auth.return_value = {"configured": True}
        self.state.set_auth_health("onlyfans", "expired", "Old session expired.", "auth_expired")
        self.state.discovery["onlyfans"].update(status="error", errorCode="auth_expired")
        with patch.object(self.state, "run_worker", return_value={"status": "completed"}) as run:
            response = self.post("/api/auth/auto", {"platform": "onlyfans", "browser": "brave"})
            self.assertEqual(response["status"], 202)
            self.assertEqual(response["json"]["job"]["kind"], "auth")
            self.wait_job()
        self.assertEqual(run.call_args.args[0], {"action": "auth", "platform": "onlyfans", "browser": "brave"})
        self.assertEqual(run.call_args.kwargs["timeout"], 240)
        self.assertIsNotNone(run.call_args.kwargs["job"])
        self.assertEqual(self.state.history[0]["status"], "completed")
        self.assertEqual(self.state.auth_status("onlyfans")["status"], "unverified")
        self.assertEqual(self.state.discovery["onlyfans"]["status"], "idle")

    def test_browser_auth_cancels_pending_extension_attempt(self):
        self.enable_browser_login()
        self.state.browser_bridge.begin("patreon")
        with patch.object(self.state, "run_worker", return_value={"status": "completed"}):
            response = self.post("/api/auth/auto", {"platform": "patreon"})
            self.assertEqual(response["status"], 202)
            self.wait_job()
        self.assertEqual(self.state.browser_bridge.snapshot()["status"], "cancelled")
        self.assertEqual(self.state.history[0]["status"], "completed")

    def test_browser_auth_can_explicitly_switch_account_in_owned_worker(self):
        self.enable_browser_login()
        with patch.object(self.state, "run_worker", return_value={"status": "completed"}) as run:
            response = self.post("/api/auth/auto", {"platform": "onlyfans", "browser": "chrome", "switchAccount": True})
            self.assertEqual(response["status"], 202)
            self.wait_job()
        self.assertEqual(run.call_args.args[0], {"action": "auth", "platform": "onlyfans", "browser": "chrome", "switchAccount": True})

    def test_browser_auth_false_keeps_normal_capture_payload(self):
        self.enable_browser_login()
        with patch.object(self.state, "run_worker", return_value={"status": "completed"}) as run:
            response = self.post("/api/auth/auto", {"platform": "onlyfans", "switchAccount": False})
            self.assertEqual(response["status"], 202)
            self.wait_job()
        self.assertEqual(run.call_args.args[0], {"action": "auth", "platform": "onlyfans", "browser": "auto"})

    def test_browser_auth_rejects_non_boolean_account_switch_before_worker(self):
        self.enable_browser_login()
        with patch.object(self.state, "run_worker") as run:
            for value in (None, 0, 1, "true", [], {}):
                with self.subTest(value=value):
                    response = self.post("/api/auth/auto", {"platform": "onlyfans", "switchAccount": value})
                    self.assertEqual(response["status"], 400)
                    self.assertIsNone(self.state.active)
        run.assert_not_called()

    def test_browser_auth_rejects_manual_only_mode_before_launching(self):
        manual_only = self.enable_browser_login()
        manual_only.return_value = True
        with patch.object(self.state, "run_worker") as run:
            response = self.post("/api/auth/auto", {"platform": "onlyfans"})
        self.assertEqual(response["status"], 400)
        self.assertEqual(response["json"]["error"], "manual_login_required")
        run.assert_not_called()

    def test_browser_auth_checks_support_and_selected_browser_before_launching(self):
        self.enable_browser_login()
        with patch.object(self.state, "run_worker") as run:
            self.browsers.return_value["playwright_installed"] = False
            missing = self.post("/api/auth/auto", {"platform": "onlyfans"})
            self.assertEqual(missing["json"]["error"], "browser_support_required")
            self.browsers.return_value["playwright_installed"] = True
            unavailable = self.post("/api/auth/auto", {"platform": "onlyfans", "browser": "edge"})
            self.assertEqual(unavailable["json"]["error"], "browser_unavailable")
            for value in ({}, "unsupported"):
                invalid = self.post("/api/auth/auto", {"platform": "onlyfans", "browser": value})
                self.assertEqual(invalid["status"], 400)
            self.browsers.return_value.update(autoLoginAvailable=False, available=[])
            absent = self.post("/api/auth/auto", {"platform": "onlyfans"})
            self.assertEqual(absent["json"]["error"], "browser_unavailable")
        run.assert_not_called()

    def test_browser_auth_does_not_compete_with_creator_loading(self):
        self.enable_browser_login()
        self.state.discovery["onlyfans"]["status"] = "loading"
        with patch.object(self.state, "run_worker") as run:
            response = self.post("/api/auth/auto", {"platform": "patreon"})
        self.assertEqual(response["status"], 409)
        self.assertEqual(response["json"]["error"], "busy")
        run.assert_not_called()

    def test_cancelled_browser_auth_preserves_existing_session_and_creators(self):
        self.enable_browser_login()
        self.auth.return_value = {"configured": True}
        self.state.set_auth_health("onlyfans", "valid", "Session verified.")
        self.state.discovery["onlyfans"].update(status="ready", creators=[{"id": "12"}])
        def wait_for_cancel(payload, event, **kwargs):
            event.wait(2)
            return {"status": "cancelled"}
        with patch.object(self.state, "run_worker", side_effect=wait_for_cancel):
            self.assertEqual(self.post("/api/auth/auto", {"platform": "onlyfans"})["status"], 202)
            self.assertEqual(self.post("/api/jobs/stop", {})["status"], 200)
            self.wait_job()
        self.assertEqual(self.state.history[0]["status"], "cancelled")
        self.assertEqual(self.state.auth_status("onlyfans")["status"], "valid")
        self.assertEqual(self.state.discovery["onlyfans"]["creators"], [{"id": "12"}])

    def test_browser_auth_failure_keeps_saved_session_health(self):
        self.enable_browser_login()
        self.auth.return_value = {"configured": True}
        self.state.set_auth_health("onlyfans", "valid", "Session verified.")
        with patch.object(self.state, "run_worker", side_effect=web.APIError("Browser login timed out.", 504, "timeout")):
            self.assertEqual(self.post("/api/auth/auto", {"platform": "onlyfans"})["status"], 202)
            self.wait_job()
        self.assertEqual(self.state.history[0]["status"], "failed")
        self.assertEqual(self.state.history[0]["errorCode"], "timeout")
        self.assertEqual(self.state.auth_status("onlyfans")["status"], "valid")

    def test_invalid_platform_type_has_a_json_validation_error(self):
        response = self.post("/api/settings", {"platform": {}, "settings": {}})
        self.assertEqual(response["status"], 400)
        self.assertEqual(response["json"]["error"], "invalid_request")

    def test_job_failure_and_single_active_job(self):
        hold = threading.Event()
        def blocked(job, cancelled):
            hold.wait(2)
            raise web.APIError("Known failure")
        self.state.start_job("download", "onlyfans", blocked)
        with self.assertRaises(web.APIError):
            self.state.start_job("tools", None, blocked)
        hold.set()
        self.wait_job()
        self.assertEqual(self.state.history[0]["status"], "failed")
        self.assertEqual(self.state.history[0]["error"], "Known failure")

    def wait_job(self):
        deadline = time.monotonic() + 3
        while self.state.active and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIsNone(self.state.active)

    def test_tool_failure_is_not_reported_as_completed(self):
        with patch.object(web.services, "install_tools", return_value=[{"id": "ffmpeg", "state": "missing", "success": False}]):
            response = self.post("/api/tools/install", {"tool": "missing"})
            self.assertEqual(response["status"], 202)
            self.wait_job()
        self.assertEqual(self.state.history[0]["status"], "failed")

    def test_bulk_setup_distinguishes_manual_steps_from_install_errors(self):
        manual = {"id": "ffmpeg", "name": "FFmpeg", "state": "missing", "action": "unsupported", "success": False}
        for result, expected in (({"state": "ready", "success": True}, "completed"),
                                 ({"state": "broken", "success": False}, "failed")):
            with self.subTest(expected=expected), patch.object(web.services, "install_tools", return_value=[manual, result]):
                self.assertEqual(self.post("/api/tools/install", {"tool": "missing"})["status"], 202)
                self.wait_job()
                job = self.state.history[0]
                self.assertEqual(job["status"], expected)
                if expected == "completed":
                    self.assertIn("Manual setup still needed for FFmpeg", job["message"])
                    self.assertEqual(job["logs"][-1]["level"], "warning")

    def test_cancelled_operation_is_recorded(self):
        self.state.start_job("auth", "onlyfans", lambda job, event: event.wait(2))
        response = self.post("/api/jobs/stop", {})
        self.assertEqual(response["status"], 200)
        self.wait_job()
        self.assertEqual(self.state.history[0]["status"], "cancelled")

    def test_download_targets_must_come_from_loaded_list(self):
        self.state.discovery["onlyfans"] = {"status": "ready", "creators": [{"id": "12", "username": "example", "name": "Example"}], "error": None}
        self.assertEqual(self.post("/api/jobs", {"platform": "onlyfans", "creators": ["../../"]})["status"], 400)
        with patch.object(self.state, "run_worker", return_value={"status": "completed"}) as run:
            self.assertEqual(self.post("/api/jobs", {"platform": "onlyfans", "creators": ["12"]})["status"], 202)
            self.wait_job()
        self.assertEqual(run.call_args.args[0]["creators"][0]["username"], "example")

    def test_full_scan_is_an_explicit_onlyfans_job_option(self):
        creator = {"id": "12", "username": "example", "name": "Example"}
        self.state.discovery["onlyfans"].update(status="ready", creators=[creator])
        request = {"platform": "onlyfans", "creators": ["12"]}
        with patch.object(self.state, "run_worker", return_value={"status": "completed"}) as run:
            for value in ("false", 1, None):
                self.assertEqual(self.post("/api/jobs", dict(request, forceFullScan=value))["status"], 400)
            self.assertEqual(self.post("/api/jobs", dict(request, platform="patreon", forceFullScan=True))["status"], 400)
            run.assert_not_called()
            self.assertEqual(self.post("/api/jobs", dict(request, forceFullScan=True))["status"], 202)
            self.wait_job()
            self.assertIs(run.call_args.args[0]["forceFullScan"], True)
            self.assertEqual(self.post("/api/jobs", request)["status"], 202)
            self.wait_job()
            self.assertNotIn("forceFullScan", run.call_args.args[0])

    def test_logs_are_bounded_and_redact_sensitive_text(self):
        job = {"logs": []}
        for index in range(410):
            self.state.append_log(job, f"Step {index} cookie: private-session-token")
        self.assertEqual(len(job["logs"]), 400)
        self.assertNotIn("private-session-token", json.dumps(job))


class WorkerTests(unittest.TestCase):
    def setUp(self):
        worker.ERRORS.clear()
        worker.SECRETS.clear()
        worker.CANCELLED.clear()
        self.events = []
        self.patch = patch.object(worker, "emit", side_effect=lambda kind, **fields: self.events.append({"event": kind, **fields}))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        worker.ERRORS.clear()
        worker.SECRETS.clear()
        worker.CANCELLED.clear()

    def test_force_full_scan_applies_to_each_selected_manager_for_one_job(self):
        observed = []
        class Manager:
            def __init__(self, callback):
                pass
            def run_mass_download(self, username, progress):
                observed.append((username, getattr(self, "force_full_scan", False)))

        creators = [{"id": name, "name": name, "username": name} for name in ("first", "second")]
        with tempfile.TemporaryDirectory() as root:
            for enabled in (True, False):
                engine = types.SimpleNamespace(DownloadManager=Manager, profile_directory=lambda: root)
                worker.download("onlyfans", engine, creators, root, force_full_scan=enabled)
        self.assertEqual(observed, [("first", True), ("second", True), ("first", False), ("second", False)])

    def test_swallowed_manager_exception_fails_job(self):
        class Manager:
            def __init__(self, callback):
                self.callback = callback
            def run_mass_download(self, username, progress):
                self.callback("CRITICAL ERROR: synthetic failure")
        engine = types.SimpleNamespace(DownloadManager=Manager, download_root=lambda: str(ROOT / "Profiles" / "OnlyFans"),
                                       profile_directory=lambda: str(ROOT / "Profiles" / "OnlyFans" / "example"))
        with self.assertRaises(worker.EngineFailure):
            worker.download("onlyfans", engine, [{"id": "1", "username": "example", "name": "Example"}])
        self.assertFalse(any(item["event"] == "result" for item in self.events))

    def test_expired_api_session_raises_instead_of_empty_creators(self):
        delegate = types.SimpleNamespace(get=lambda *args, **kwargs: types.SimpleNamespace(status_code=401))
        with self.assertRaises(worker.EngineFailure) as caught:
            worker.RequestGuard(delegate).get("https://onlyfans.com/api2/v2/users/me")
        self.assertEqual(caught.exception.code, "auth_expired")
        self.assertEqual(self.events[-1]["code"], "auth_expired")

    def test_generic_403_does_not_claim_cookie_expiry(self):
        delegate = types.SimpleNamespace(get=lambda *args, **kwargs: types.SimpleNamespace(status_code=403, json=lambda: {"error": {"message": "Access denied"}}))
        with self.assertRaises(worker.EngineFailure) as caught:
            worker.RequestGuard(delegate).get("https://onlyfans.com/api2/v2/users/me")
        self.assertEqual(caught.exception.code, "access_denied")

    def test_onlyfans_wrong_user_400_is_an_expired_session(self):
        for payload in (
            {"error": {"code": 301, "message": "Wrong user."}},
            {"error": {"message": "Wrong user."}},
        ):
            with self.subTest(payload=payload):
                delegate = types.SimpleNamespace(
                    get=lambda *args, **kwargs: types.SimpleNamespace(
                        status_code=400, json=lambda: payload
                    )
                )
                with self.assertRaises(worker.EngineFailure) as caught:
                    worker.RequestGuard(delegate).get(
                        "https://onlyfans.com/api2/v2/users/me"
                    )
                self.assertEqual(caught.exception.code, "auth_expired")
                self.assertIn("no longer recognizes this session", str(caught.exception))

    def test_explicit_api_expiry_is_recognized_even_with_200_or_403(self):
        for status in (200, 403):
            delegate = types.SimpleNamespace(get=lambda *args, **kwargs: types.SimpleNamespace(status_code=status, json=lambda: {"error": {"message": "Session expired"}}))
            with self.assertRaises(worker.EngineFailure) as caught:
                worker.RequestGuard(delegate).get("https://onlyfans.com/api2/v2/users/me")
            self.assertEqual(caught.exception.code, "auth_expired")

    def test_transport_errors_are_typed_and_existing_timeout_is_capped(self):
        for error, code in ((TimeoutError(), "timeout"), (ConnectionError(), "network_error")):
            request = Mock(side_effect=error)
            with self.assertRaises(worker.EngineFailure) as caught:
                worker.RequestGuard(types.SimpleNamespace(get=request)).get("https://onlyfans.com/api2/v2/users/me", timeout=30)
            self.assertEqual(caught.exception.code, code)
            self.assertEqual(request.call_args.kwargs["timeout"], 20)
            self.assertEqual(request.call_count, 1)

    def test_post_page_timeout_is_extended_and_retried(self):
        response = types.SimpleNamespace(status_code=200, json=lambda: {"list": []})
        get = Mock(side_effect=[TimeoutError(), TimeoutError(), response])
        guard = worker.RequestGuard(types.SimpleNamespace(get=get))
        with patch.object(worker.CANCELLED, "wait", return_value=False) as wait:
            self.assertIs(guard.get("https://onlyfans.com/api2/v2/users/42/posts/photos", params={"limit": 100}), response)
        self.assertEqual(get.call_count, 3)
        self.assertEqual(wait.call_count, 2)
        for call in get.call_args_list:
            self.assertEqual(call.kwargs["timeout"], worker.POST_PAGE_TIMEOUT)
        warnings = [item for item in self.events if item.get("level") == "warning"]
        self.assertEqual(len(warnings), 2)
        self.assertFalse(any(item["event"] == "error" for item in self.events))

    def test_post_page_stops_after_bounded_retries(self):
        get = Mock(side_effect=TimeoutError())
        guard = worker.RequestGuard(types.SimpleNamespace(get=get))
        with patch.object(worker.CANCELLED, "wait", return_value=False) as wait:
            with self.assertRaises(worker.EngineFailure) as caught:
                guard.get("https://onlyfans.com/api2/v2/users/42/posts/videos")
        self.assertEqual(caught.exception.code, "timeout")
        self.assertEqual(get.call_count, worker.POST_PAGE_ATTEMPTS)
        self.assertEqual(wait.call_count, worker.POST_PAGE_ATTEMPTS - 1)

    def test_post_page_retries_temporary_platform_status(self):
        unavailable = types.SimpleNamespace(status_code=503, json=lambda: {"error": "unavailable"})
        response = types.SimpleNamespace(status_code=200, json=lambda: {"list": []})
        get = Mock(side_effect=[unavailable, response])
        guard = worker.RequestGuard(types.SimpleNamespace(get=get))
        with patch.object(worker.CANCELLED, "wait", return_value=False):
            self.assertIs(guard.get("https://onlyfans.com/api2/v2/users/42/posts/photos"), response)
        self.assertEqual(get.call_count, 2)

    def test_single_post_refresh_keeps_the_short_timeout(self):
        request = Mock(return_value=types.SimpleNamespace(status_code=200, json=lambda: {"id": 9}))
        guard = worker.RequestGuard(types.SimpleNamespace(get=request))
        guard.get("https://onlyfans.com/api2/v2/posts/9", timeout=30)
        self.assertEqual(request.call_args.kwargs["timeout"], 20)

    def test_anonymous_user_response_requires_reconnection(self):
        for result in ({}, {"id": 0}, {"id": 12, "isAuth": False}):
            with self.assertRaises(worker.EngineFailure) as caught:
                worker.validate_onlyfans_session(types.SimpleNamespace(api_request=lambda endpoint: result))
            self.assertEqual(caught.exception.code, "auth_expired")

    def test_yoti_login_scenario_is_terminal_even_with_http_200(self):
        payload = {"action": "av", "type": "message", "data": {
            "provider": "Yoti", "source": "av_reverification",
            "session": "fictional-sensitive-session", "url": "https://example.invalid/private?token=secret",
        }}
        for status in (200, 400):
            with self.subTest(status=status):
                post = Mock(return_value=types.SimpleNamespace(status_code=status, json=lambda: payload))
                guard = worker.RequestGuard(types.SimpleNamespace(post=post))
                with self.assertRaises(worker.EngineFailure) as caught:
                    guard.post("https://onlyfans.com/api2/v2/issues/login", json={})
                self.assertEqual(caught.exception.code, "verification_required")
                self.assertEqual(str(caught.exception), worker.YOTI_VERIFICATION_MESSAGE)
                with self.assertRaises(worker.EngineFailure):
                    guard.post("https://onlyfans.com/api2/v2/issues/login", json={})
                post.assert_called_once()
        output = json.dumps(self.events)
        self.assertNotIn("fictional-sensitive-session", output)
        self.assertNotIn("example.invalid", output)
        self.assertNotIn("token=secret", output)

    def test_ondato_identity_scenario_is_terminal_without_exposing_identity_details(self):
        payload = {"action": "login_requires_iv_wait_iv", "type": "message", "data": {
            "provider": "ondato", "country": "fictional-country", "ip": "192.0.2.123",
            "ivStatus": "fictional-identity-status", "ivFailReason": "fictional-private-reason",
            "source": "fictional-source", "url": "https://identity.example.invalid/private?token=secret",
        }}
        for status in (200, 400):
            with self.subTest(status=status):
                post = Mock(return_value=types.SimpleNamespace(status_code=status, json=lambda: payload))
                guard = worker.RequestGuard(types.SimpleNamespace(post=post))
                with self.assertRaises(worker.EngineFailure) as caught:
                    guard.probe_onlyfans_login("https://onlyfans.com/api2/v2/issues/login", json={})
                self.assertEqual(caught.exception.code, "verification_required")
                self.assertEqual(str(caught.exception), worker.ONDATO_VERIFICATION_MESSAGE)
                with self.assertRaises(worker.EngineFailure):
                    guard.probe_onlyfans_login("https://onlyfans.com/api2/v2/issues/login", json={})
                post.assert_called_once()
        output = json.dumps(self.events)
        for private_value in ("fictional-country", "192.0.2.123", "fictional-identity-status", "fictional-private-reason", "fictional-source", "identity.example.invalid", "token=secret"):
            self.assertNotIn(private_value, output)

    def test_ondato_detection_requires_exact_scenario_and_matching_provider(self):
        expected = worker.ONDATO_VERIFICATION_MESSAGE
        self.assertEqual(worker.login_verification_message({"action": "login_requires_iv_wait_iv", "data": {"provider": "OnDaTo"}}), expected)
        for payload in (
            {"action": "end", "data": {"provider": "ondato"}},
            {"action": "av", "data": {"provider": "ondato"}},
            {"action": "login_requires_iv_wait_iv", "data": {"provider": "different-provider"}},
            {"action": "login_requires_iv_wait_iv", "data": None},
            {"provider": "ondato", "ivStatus": "pending"},
        ):
            with self.subTest(payload=payload):
                self.assertIsNone(worker.login_verification_message(payload))

    def test_authenticated_account_with_ondato_scenario_cannot_be_marked_valid(self):
        payload = {"action": "login_requires_iv_wait_iv", "data": {"provider": "ondato"}}
        for wrapped in (False, True):
            with self.subTest(wrapped=wrapped):
                self.events.clear()
                post = Mock(return_value=types.SimpleNamespace(status_code=200, json=lambda: payload))
                requests = types.SimpleNamespace(post=post)
                engine = types.SimpleNamespace(API_HEADER={"user-id": "123"}, api_request=Mock(return_value={"id": 123, "isAuth": True}),
                                               URL="https://onlyfans.com", API_URL="/api2/v2", build_signed_headers=lambda *args: {},
                                               requests=worker.RequestGuard(requests) if wrapped else requests)
                with self.assertRaises(worker.EngineFailure) as caught:
                    worker.validate_onlyfans_session(engine)
                self.assertEqual(caught.exception.code, "verification_required")
                self.assertEqual(str(caught.exception), worker.ONDATO_VERIFICATION_MESSAGE)
                self.assertFalse(any(item["event"] == "auth" for item in self.events))
                engine.api_request.assert_called_once_with("/users/me")

    def test_verification_detection_requires_the_onlyfans_login_scenario(self):
        for payload in (
            {"action": "end", "data": {"provider": "Yoti"}},
            {"action": "av", "data": {"provider": "another-provider"}},
            {"action": "av", "data": None},
            {"isAgeVerified": False, "ageVerificationRequired": False},
            {"name": "Yoti", "isAuth": True},
            {"error": {"message": "Bad Request"}},
        ):
            with self.subTest(payload=payload):
                response = types.SimpleNamespace(status_code=400, json=lambda: payload)
                guard = worker.RequestGuard(types.SimpleNamespace(post=lambda *a, **kw: response))
                with self.assertRaises(worker.EngineFailure) as caught:
                    guard.post("https://onlyfans.com/api2/v2/issues/login")
                self.assertEqual(caught.exception.code, "request_rejected")
        payload = {"action": "av", "data": {"provider": "Yoti"}}
        for url in ("https://www.patreon.com/api/issues/login", "https://onlyfans.com/api2/v2/users/me"):
            with self.subTest(url=url):
                response = types.SimpleNamespace(status_code=200, json=lambda: payload)
                guard = worker.RequestGuard(types.SimpleNamespace(post=lambda *a, **kw: response))
                self.assertIs(guard.post(url), response)

    def test_yoti_probe_checks_the_authenticated_profile_before_marking_valid(self):
        for required in (False, True):
            with self.subTest(required=required):
                self.events.clear()
                payload = {"action": "av", "data": {"provider": "Yoti", "source": "av_reverification"}} if required else {"action": "end"}
                post = Mock(return_value=types.SimpleNamespace(status_code=200, json=lambda: payload))
                engine = types.SimpleNamespace(
                    api_request=Mock(return_value={"id": 123, "isAuth": True, "isAgeVerified": False, "ageVerificationRequired": False}),
                    URL="https://onlyfans.com", API_URL="/api2/v2",
                    build_signed_headers=Mock(return_value={"sign": "fictional-signature"}),
                    requests=worker.RequestGuard(types.SimpleNamespace(post=post)),
                )
                if required:
                    with self.assertRaises(worker.EngineFailure) as caught:
                        worker.validate_onlyfans_session(engine)
                    self.assertEqual(caught.exception.code, "verification_required")
                    self.assertFalse(any(item["event"] == "auth" for item in self.events))
                else:
                    worker.validate_onlyfans_session(engine)
                    self.assertEqual(self.events[-1], {"event": "auth", "status": "valid"})
                engine.api_request.assert_called_once_with("/users/me")
                engine.build_signed_headers.assert_called_once_with("/issues/login", {})
                post.assert_called_once_with("https://onlyfans.com/api2/v2/issues/login", headers={"sign": "fictional-signature"}, json={}, timeout=20)

    def test_failed_yoti_probe_does_not_guess_verification_or_emit_valid(self):
        for status, payload, expected in (
            (401, {"error": {"message": "Unauthorized"}}, "auth_expired"),
            (400, {"error": {"message": "Session expired"}}, "auth_expired"),
            (403, {"error": {"message": "Access denied"}}, "access_denied"),
            (400, {"action": "av", "data": {"provider": "another-provider"}}, "request_rejected"),
            (500, {"error": {"message": "Unavailable"}}, "request_rejected"),
        ):
            with self.subTest(status=status):
                self.events.clear()
                engine = types.SimpleNamespace(
                    api_request=lambda endpoint: {"id": 123, "isAuth": True},
                    URL="https://onlyfans.com", API_URL="/api2/v2", build_signed_headers=lambda *a: {},
                    requests=worker.RequestGuard(types.SimpleNamespace(post=lambda *a, **kw: types.SimpleNamespace(status_code=status, json=lambda: payload))),
                )
                with self.assertRaises(worker.EngineFailure) as caught:
                    worker.validate_onlyfans_session(engine)
                self.assertEqual(caught.exception.code, expected)
                self.assertFalse(any(item["event"] == "auth" for item in self.events))

    def test_optional_login_probe_400_does_not_block_authenticated_creator_discovery(self):
        response = types.SimpleNamespace(status_code=400, json=lambda: {"error": {"message": "Bad Request"}})
        creators_response = types.SimpleNamespace(status_code=200, json=lambda: {"list": [{"id": 7, "username": "fictional-new-creator"}], "hasMore": False})
        post = Mock(return_value=response)
        get = Mock(return_value=creators_response)
        guard = worker.RequestGuard(types.SimpleNamespace(post=post, get=get))
        engine = types.SimpleNamespace(API_HEADER={"user-id": "123"}, api_request=Mock(return_value={"id": 123, "isAuth": True}),
                                       URL="https://onlyfans.com", API_URL="/api2/v2", build_signed_headers=lambda *args: {}, requests=guard,
                                       save_to_cache=Mock())
        worker.validate_onlyfans_session(engine)
        self.assertIsNone(guard.failure)
        self.assertFalse(any(item["event"] == "error" for item in self.events))
        self.assertTrue(any(item.get("level") == "warning" for item in self.events))
        self.assertIn({"event": "auth", "status": "valid"}, self.events)
        engine.api_request = lambda endpoint, **kwargs: guard.get(engine.URL + engine.API_URL + endpoint, params=kwargs.get("getparams")).json()
        result = worker.onlyfans_creators(engine)
        self.assertEqual([creator["username"] for creator in result], ["fictional-new-creator"])
        self.assertIsNone(guard.failure)
        get.assert_called_once()
        self.assertNotIn("_allow_login_400", post.call_args.kwargs)

    def test_optional_probe_never_ignores_yoti_even_with_http_400(self):
        for status in (200, 400):
            with self.subTest(status=status):
                payload = {"action": "av", "data": {"provider": "Yoti"}}
                post = Mock(return_value=types.SimpleNamespace(status_code=status, json=lambda: payload))
                guard = worker.RequestGuard(types.SimpleNamespace(post=post))
                with self.assertRaises(worker.EngineFailure) as caught:
                    guard.probe_onlyfans_login("https://onlyfans.com/api2/v2/issues/login", json={})
                self.assertEqual(caught.exception.code, "verification_required")
                self.assertIsNotNone(guard.failure)

    def test_optional_probe_is_narrow_to_expected_endpoint_and_json_400(self):
        for url, payload in (
            ("https://onlyfans.com/api2/v2/users/me", {"error": {"message": "Bad Request"}}),
            ("https://onlyfans.com/api2/v2/subscriptions/subscribes", {"error": {"message": "Bad Request"}}),
            ("https://www.patreon.com/api2/v2/issues/login", {"error": {"message": "Bad Request"}}),
            ("https://onlyfans.com/api2/v2/issues/login", None),
        ):
            with self.subTest(url=url, payload=payload):
                guard = worker.RequestGuard(types.SimpleNamespace(post=lambda *args, **kwargs: types.SimpleNamespace(status_code=400, json=lambda: payload)))
                with self.assertRaises(worker.EngineFailure) as caught:
                    guard.probe_onlyfans_login(url, json={})
                self.assertEqual(caught.exception.code, "request_rejected")
                self.assertIsNotNone(guard.failure)

    def test_authenticated_account_must_match_saved_user_id_before_probe(self):
        post = Mock()
        engine = types.SimpleNamespace(API_HEADER={"user-id": "999"}, api_request=lambda endpoint: {"id": 123, "isAuth": True},
                                       requests=worker.RequestGuard(types.SimpleNamespace(post=post)))
        with self.assertRaises(worker.EngineFailure) as caught:
            worker.validate_onlyfans_session(engine)
        self.assertEqual(caught.exception.code, "auth_mismatch")
        self.assertFalse(any(item["event"] == "auth" for item in self.events))
        post.assert_not_called()

    def test_failed_account_check_is_fatal_without_reaching_optional_probe(self):
        get = Mock(return_value=types.SimpleNamespace(status_code=400, json=lambda: {"error": {"message": "Bad Request"}}))
        post = Mock()
        guard = worker.RequestGuard(types.SimpleNamespace(get=get, post=post))
        engine = types.SimpleNamespace(API_HEADER={"user-id": "123"}, api_request=lambda endpoint: guard.get("https://onlyfans.com/api2/v2" + endpoint).json(), requests=guard)
        with self.assertRaises(worker.EngineFailure) as caught:
            worker.validate_onlyfans_session(engine)
        self.assertEqual(caught.exception.code, "request_rejected")
        self.assertFalse(any(item["event"] == "auth" for item in self.events))
        post.assert_not_called()

    def test_repeated_creator_page_is_stopped_before_cache_write(self):
        request = Mock(return_value=[{"id": 12, "username": "fictional"}])
        engine = types.SimpleNamespace(api_request=request, save_to_cache=Mock())
        with self.assertRaises(worker.EngineFailure) as caught:
            worker.onlyfans_creators(engine)
        self.assertEqual(caught.exception.code, "pagination_stalled")
        self.assertEqual(request.call_count, 2)
        engine.save_to_cache.assert_not_called()

    def test_creator_pagination_accepts_list_wrapper_and_preserves_types(self):
        request = Mock(side_effect=[{"list": [{"id": 12, "currentSubscribePrice": 0, "subscribedByData": {"subscribes": [{"type": "trial"}]}}], "hasMore": True}, {"list": [{"id": 13, "currentSubscribePrice": 5}], "hasMore": False}])
        engine = types.SimpleNamespace(api_request=request, save_to_cache=Mock())
        result = worker.onlyfans_creators(engine)
        self.assertEqual([entry["type"] for entry in result], ["Trial", "Paid"])
        self.assertEqual(request.call_args.kwargs["getparams"]["offset"], "1")
        engine.save_to_cache.assert_called_once_with(result)

    def test_swallowed_api_exception_still_emits_terminal_error(self):
        guarded = worker.RequestGuard(types.SimpleNamespace(get=lambda *args, **kwargs: types.SimpleNamespace(status_code=401)))
        try:
            guarded.get("https://onlyfans.com/api2/v2/users/me")
        except Exception:
            pass
        self.assertEqual(self.events[-1]["event"], "error")
        self.assertEqual(self.events[-1]["code"], "auth_expired")

    def test_recovered_download_error_is_warning(self):
        handler = worker.EngineLogHandler()
        handler.emit(logging.LogRecord("engine", logging.ERROR, "", 1, "Direct media download HTTP 403: source=hidden", (), None))
        self.assertEqual(worker.ERRORS, [])
        handler.emit(logging.LogRecord("engine", logging.ERROR, "", 1, "Media download failed: media=7", (), None))
        self.assertEqual(len(worker.ERRORS), 1)

    def test_redaction_covers_session_values_and_signed_urls(self):
        worker.SECRETS.append("sensitive-value")
        worker.log("Failed sensitive-value https://media.example/a?token=secret")
        output = json.dumps(self.events)
        self.assertNotIn("sensitive-value", output)
        self.assertNotIn("token=secret", output)

    def test_browser_capture_does_not_import_scraper_engine(self):
        with patch.object(web.services, "capture_browser_auth", return_value={"configured": True}) as capture, patch.object(worker, "setup_engine") as setup:
            worker.capture_auth({"platform": "patreon", "browser": "chrome"})
        setup.assert_not_called()
        self.assertIs(capture.call_args.kwargs["cancel_event"], worker.CANCELLED)
        self.assertEqual(self.events[-1], {"event": "result", "status": "completed"})

    def test_real_process_protocol_without_platform_imports(self):
        process = subprocess.Popen([sys.executable, str(ROOT / "Site" / "OnlySnapWorker.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        output, error = process.communicate(json.dumps({"platform": "unsupported", "action": "creators"}) + "\n", timeout=10)
        self.assertNotEqual(process.returncode, 0)
        self.assertFalse(error)
        entries = [json.loads(line) for line in output.splitlines()]
        self.assertEqual(entries[-1]["event"], "error")
        self.assertNotIn("Traceback", output)

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "NumPy is needed to exercise the Windows native import")
    def test_worker_native_import_completes_while_control_pipe_stays_open(self):
        # Production keeps stdin open to send Stop. Closing it with
        # communicate() used to hide a Windows CRT lock deadlock in NumPy,
        # imported by pywidevine during real engine initialization.
        script = '''
import sys, time
import OnlySnapWorker as worker
def offline_load(platform):
    time.sleep(0.1)
    import numpy
    return object()
worker.load_engine = offline_load
worker.setup_engine = lambda platform, engine: engine
worker.creators_for = lambda platform, engine: []
raise SystemExit(worker.main())
'''
        process = subprocess.Popen([sys.executable, "-u", "-c", script], cwd=ROOT / "Site", stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            events = queue.Queue()
            threading.Thread(target=lambda: events.put(process.stdout.readline()), daemon=True).start()
            process.stdin.write(json.dumps({"platform": "onlyfans", "action": "creators"}) + "\n")
            process.stdin.flush()
            # Deliberately keep stdin open until the terminal event arrives.
            entry = json.loads(events.get(timeout=8))
            self.assertEqual(entry, {"event": "result", "status": "completed", "creators": []})
            _, error = process.communicate(timeout=2)
            self.assertEqual(process.returncode, 0)
            self.assertFalse(error)
        finally:
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=2)

    def test_control_reader_preserves_stop_command_buffered_with_payload(self):
        script = '''
import sys, time
import OnlySnapWorker as worker
def offline_setup(platform, engine):
    if not worker.CANCELLED.wait(2):
        raise RuntimeError("The buffered stop command was lost")
    worker.emit("stop_received")
    return object()
worker.load_engine = lambda platform: object()
worker.setup_engine = offline_setup
worker.creators_for = lambda platform, engine: []
raise SystemExit(worker.main())
'''
        process = subprocess.Popen([sys.executable, "-u", "-c", script], cwd=ROOT / "Site", stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        output, error = process.communicate(json.dumps({"platform": "onlyfans", "action": "creators"}) + '\n{"command":"stop"}\n', timeout=8)
        self.assertEqual(process.returncode, 0)
        self.assertFalse(error)
        self.assertIn('"event": "stop_received"', output)


if __name__ == "__main__":
    unittest.main()
