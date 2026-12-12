"""Offline main-dashboard Free Trials tests: no account checks or claims."""
import base64
import contextlib
import http.client
import importlib
import json
from pathlib import Path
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
transport = importlib.import_module("OnlySnapTrialsBridge")
worker = importlib.import_module("OnlySnapTrialsWorker")


class TrialSessionTests(unittest.TestCase):
    def setUp(self):
        self.backend = Mock()
        self.backend.catalog.return_value = {"groups": [], "page": 1}
        self.backend.reload.return_value = {"creatorCount": 2}
        self.backend.check_trial.return_value = (200, {"ok": True, "trial": {"code": "one", "days": 3}})
        self.backend.claim_trial.return_value = (200, {"ok": True, "message": "Subscribed successfully"})
        self.prepare = Mock()
        self.session = worker.TrialsSession(self.backend, self.prepare)

    def test_catalog_and_reload_never_check_or_claim_or_prepare_network(self):
        self.session.handle("catalog", {"search": "example", "page": 2})
        self.session.handle("reload", {})
        self.prepare.assert_not_called()
        self.backend.check_trial.assert_not_called()
        self.backend.claim_trial.assert_not_called()

    def test_claim_requires_recent_successful_same_code_check_and_consumes_it(self):
        status, payload = self.session.handle("claim", {"code": "one"})
        self.assertEqual((status, payload["error"]), (409, "trial_check_required"))
        self.session.handle("check", {"code": "one"})
        self.assertEqual(self.session.handle("claim", {"code": "other"})[0], 409)
        self.assertEqual(self.session.handle("claim", {"code": "one"})[0], 200)
        self.assertEqual(self.session.handle("claim", {"code": "one"})[0], 409)
        self.backend.claim_trial.assert_called_once_with("one")

    def test_failed_claim_still_consumes_confirmation(self):
        self.session.handle("check", {"code": "one"})
        self.backend.claim_trial.return_value = (422, {"ok": False, "kept": True})
        self.assertEqual(self.session.handle("claim", {"code": "one"})[0], 422)
        self.assertEqual(self.session.handle("claim", {"code": "one"})[0], 409)
        self.backend.claim_trial.assert_called_once()

    def test_caught_network_exception_during_claim_reports_uncertain_outcome(self):
        self.session.handle("check", {"code": "one"})
        self.backend.claim_trial.return_value = (502, {"ok": False, "upstreamStatus": 0, "message": "raw upstream timeout details"})
        status, payload = self.session.handle("claim", {"code": "one"})
        self.assertEqual(status, 502)
        self.assertEqual(payload["error"], "claim_unconfirmed")
        self.assertIn("Check your OnlyFans subscriptions", payload["message"])
        self.assertNotIn("raw upstream", payload["message"])
        self.assertEqual(self.session.handle("claim", {"code": "one"})[0], 409)
        self.backend.claim_trial.assert_called_once_with("one")

    def test_expired_and_reloaded_checks_cannot_be_claimed(self):
        with patch.object(worker.time, "monotonic", return_value=10):
            self.session.handle("check", {"code": "one"})
        with patch.object(worker.time, "monotonic", return_value=311):
            self.assertEqual(self.session.handle("claim", {"code": "one"})[0], 409)
        self.session.handle("check", {"code": "one"})
        self.session.handle("reload", {})
        self.assertEqual(self.session.handle("claim", {"code": "one"})[0], 409)
        self.backend.claim_trial.assert_not_called()

    def test_existing_check_statuses_and_payloads_are_preserved(self):
        for status, payload in ((410, {"ok": False, "invalid": True}), (428, {"ok": False, "category": "verification", "kept": True}),
                                (422, {"ok": False, "inconclusive": True, "kept": True}), (409, {"ok": False, "alreadySubscribed": True})):
            self.backend.check_trial.return_value = (status, payload)
            self.assertEqual(self.session.handle("check", {"code": "one"}), (status, payload))
            self.assertEqual(self.session.handle("claim", {"code": "one"})[0], 409)

    def test_setup_uses_exact_engine_callbacks_cached_subscriptions_and_lazy_rules(self):
        engine = types.SimpleNamespace(**{name: Mock() for name in worker.CALLBACKS.values()})
        engine.create_auth = Mock(return_value={"Cookie": "secret"})
        engine.check_and_clear_cache_if_user_id_changed = Mock()
        engine.load_dynamic_rules = Mock(return_value={"static_param": "rules"})
        engine.load_from_cache = Mock(return_value=[{"id": "1", "username": "already"}])
        with patch.object(worker, "FreeTrialsWebBackend", return_value=self.backend) as factory:
            session = worker.make_session(engine)
        callbacks = factory.call_args.args[0]
        for key, name in worker.CALLBACKS.items():
            self.assertIs(callbacks[key], getattr(engine, name))
        self.assertEqual(factory.call_args.kwargs["subscriptions"], engine.load_from_cache.return_value)
        engine.check_and_clear_cache_if_user_id_changed.assert_called_once_with()
        engine.load_dynamic_rules.assert_not_called()
        session.handle("check", {"code": "one"})
        session.handle("check", {"code": "one"})
        engine.load_dynamic_rules.assert_called_once()

    def test_worker_output_redacts_sessions_but_keeps_public_trial_schema(self):
        result = worker.safe_payload({"ok": False, "message": "private-session-value", "cookie": "private", "trial": {"code": "public-code", "days": 3}}, ["private-session-value"])
        self.assertEqual(result["message"], "[redacted]")
        self.assertNotIn("cookie", result)
        self.assertEqual(result["trial"], {"code": "public-code", "days": 3})

    def test_subscription_sync_preserves_confirmations_and_ignores_loading_snapshots(self):
        subscriptions = [{"id": "1", "username": "already"}]
        self.session.handle("check", {"code": "one"})
        self.session.sync_subscriptions(subscriptions, [1, 20])
        self.session.sync_subscriptions(None, [1, 20])
        self.session.sync_subscriptions(subscriptions, [1, 20])
        self.backend.update_subscriptions.assert_called_once_with(subscriptions, reload_catalog=False)
        self.assertEqual(self.session.handle("claim", {"code": "one"})[0], 200)
        self.backend.reload.assert_not_called()

    def test_subscription_cache_is_read_only_when_it_changes(self):
        loader = Mock(return_value=[{"id": "2", "username": "new"}])
        session = worker.TrialsSession(self.backend, load_subscriptions=loader)
        session.sync_subscriptions(None, [1, 20])
        session.sync_subscriptions(None, [1, 20])
        loader.assert_called_once()
        session.sync_subscriptions(None, [2, 40])
        self.assertEqual(loader.call_count, 2)
        self.backend.update_subscriptions.assert_called_once_with(loader.return_value, reload_catalog=False)

    def test_worker_tracks_only_its_active_account_subscription_cache(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            selected = root / "OnlyFans" / "account_111" / "subs_cache.json"
            selected.parent.mkdir(parents=True)
            engine = types.SimpleNamespace(CACHE_FILE=str(selected))
            (root / "subs_cache.json").write_text("[]")
            self.assertIsNone(worker.subscriptions_revision(engine))
            selected.write_text('[{"id": 1}]')
            self.assertEqual(worker.subscriptions_revision(engine), transport.TrialsBridge._stamp(selected))
            engine.CACHE_FILE = str(root / "OnlyFans" / "account_222" / "subs_cache.json")
            self.assertIsNone(worker.subscriptions_revision(engine))


class TrialCatalogRefreshTests(unittest.TestCase):
    def test_claimed_creator_stays_hidden_and_other_trial_tokens_survive_subscription_refresh(self):
        urls = [f"https://onlyfans.com/{name}/trial/{code}" for name, code in
                (("alpha", "a1"), ("alpha", "a2"), ("beta", "b1"), ("gamma", "c1"))]
        callbacks = {
            "load_urls": lambda: urls, "load_cache": lambda: {}, "save_cache": Mock(),
            "parse_url": lambda url: {"username": url.split('/')[3], "code": url.split('/')[-1]},
            "claim_url": Mock(return_value=(200, {}, "")), "remove_url": Mock(),
        }
        backend = worker.FreeTrialsWebBackend(callbacks)
        initial = backend.catalog()["groups"]
        alpha_code = initial[0]["trials"][0]["code"]
        beta_code = initial[1]["trials"][0]["code"]
        self.assertTrue(backend.claim_trial(alpha_code)[1]["ok"])
        # A stale cache can omit the just-confirmed subscription, and a new
        # snapshot can add another one. Neither may reset tokens or claims.
        for subscriptions in ([], [{"username": "gamma"}], []):
            backend.update_subscriptions(subscriptions, reload_catalog=False)
            groups = backend.catalog()["groups"]
            self.assertNotIn("alpha", [group["username"] for group in groups])
            beta = next(group for group in groups if group["username"] == "beta")
            self.assertEqual(beta["trials"][0]["code"], beta_code)
        self.assertTrue(backend.claim_trial(beta_code)[1]["ok"])
        self.assertEqual(callbacks["claim_url"].call_args.args, (urls[2],))
        backend.reload()
        self.assertEqual([group["username"] for group in backend.catalog()["groups"]], ["gamma"])
        callbacks["remove_url"].assert_not_called()


FAKE_WORKER = r'''
import json, os, sys, threading, time
initial = json.loads(sys.stdin.readline())
mode = os.environ.get("TRIAL_TEST_MODE", "normal")
lock = threading.Lock()
def emit(value):
    with lock: print(json.dumps(value), flush=True)
if mode == "missing":
    emit({"event":"error","code":"trial_links_required","message":"not forwarded"})
    sys.exit(0)
emit({"event":"ready","protocol":1})
def serve(request):
    if mode == "timeout": time.sleep(5)
    if request["action"] == "avatar": time.sleep(.35)
    if mode == "malformed": emit({"id":request["id"],"status":"bad","payload":{}}); return
    emit({"id":request["id"],"status":200,"payload":{"ok":True,"action":request["action"],"body":request["body"],"subscriptions":request.get("subscriptions"),"cacheRevision":request.get("subscriptionsCacheRevision")}})
for line in sys.stdin:
    request = json.loads(line)
    threading.Thread(target=serve,args=(request,),daemon=True).start()
'''


class TrialsTransportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.site = Path(self.temporary.name)
        self.script = self.site / "fake_trials.py"
        self.script.write_text(FAKE_WORKER, encoding="utf-8")
        self.processes = []
        self.bridges = []

    def tearDown(self):
        for bridge in self.bridges:
            bridge.close()
        for process in self.processes:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=2)
        self.temporary.cleanup()

    def bridge(self, mode="normal", timeout=3):
        def start(command, **options):
            import os
            options["env"] = dict(os.environ, TRIAL_TEST_MODE=mode)
            process = transport.subprocess.Popen([sys.executable, "-u", str(self.script)], **options)
            self.processes.append(process)
            return process
        bridge = transport.TrialsBridge(self.site, timeout=timeout, process_factory=start)
        self.bridges.append(bridge)
        return bridge

    def test_lazy_start_reuses_worker_without_sending_auth(self):
        bridge = self.bridge()
        self.assertEqual(self.processes, [])
        subscriptions = [{"id": "1", "username": "cached_creator"}]
        first = bridge.request("catalog", {"search": "", "page": 1}, subscriptions)
        second = bridge.request("reload", {}, subscriptions)
        self.assertEqual(len(self.processes), 1)
        self.assertEqual(first[1]["subscriptions"], subscriptions)
        self.assertEqual(second[0], 200)

    def test_avatar_does_not_block_catalog_and_responses_match_request_ids(self):
        bridge = self.bridge()
        bridge.request("catalog", {})
        results = []
        avatar = threading.Thread(target=lambda: results.append(bridge.request("avatar", {"username": "one"})))
        avatar.start()
        time.sleep(.02)
        started = time.monotonic()
        result = bridge.request("catalog", {"page": 2}, [{"id": "2", "username": "new"}])
        self.assertLess(time.monotonic() - started, .2)
        self.assertEqual(result[1]["body"], {"page": 2})
        avatar.join(2)
        self.assertEqual(results[0][1]["body"], {"username": "one"})
        self.assertEqual(len(self.processes), 1)

    def test_only_auth_and_trial_file_changes_restart_worker(self):
        bridge = self.bridge()
        bridge.request("catalog", {})
        auth = self.site / "Configs" / "OnlyFans" / "Auth.json"
        auth.parent.mkdir(parents=True)
        auth.write_text('{"sess":"never-send-this-secret"}')
        bridge.request("catalog", {})
        config = auth.with_name("Config.json")
        config.write_text('{"settings":{"trial_links_file":"new-links.txt"}}')
        bridge.request("catalog", {})
        subscriptions = [{"id": "2", "username": "newcached"}]
        result = bridge.request("catalog", {}, subscriptions)
        self.assertEqual(result[1]["subscriptions"], subscriptions)
        cache = self.site / "Cache" / "subs_cache.json"
        cache.parent.mkdir()
        cache.write_text(json.dumps(subscriptions))
        result = bridge.request("catalog", {})
        self.assertIsNone(result[1]["cacheRevision"])
        self.assertEqual(len(self.processes), 3)
        self.assertTrue(all(process.poll() is not None for process in self.processes[:-1]))

    def test_timeout_kills_worker_and_never_replays_claim(self):
        bridge = self.bridge("timeout", timeout=.2)
        with self.assertRaises(transport.TrialsError) as caught:
            bridge.request("claim", {"code": "one"})
        self.assertEqual(caught.exception.code, "claim_unconfirmed")
        self.assertIn("Check your OnlyFans account", str(caught.exception))
        self.assertEqual(len(self.processes), 1)
        self.assertIsNotNone(self.processes[0].poll())

    def test_missing_catalog_reports_actionable_local_error(self):
        bridge = self.bridge("missing")
        with self.assertRaises(transport.TrialsError) as caught:
            bridge.request("catalog", {})
        self.assertEqual(caught.exception.code, "trial_links_required")
        self.assertIn("Preferences", str(caught.exception))

    def test_malformed_result_fails_without_exposing_worker_output(self):
        bridge = self.bridge("malformed")
        with self.assertRaises(transport.TrialsError):
            bridge.request("catalog", {})
        self.processes[0].wait(timeout=2)
        self.assertIsNotNone(self.processes[0].poll())


class TrialsRouteTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(patch.object(web.services, "auth_status", return_value={"configured": True}))
        self.state = web.AppState()
        self.calls = self.stack.enter_context(patch.object(self.state.trials, "request", return_value=(200, {"groups": [], "page": 1})))
        self.server = web.create_server(0, self.state)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.state.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)
        self.stack.close()

    def request(self, method, path, body=None, token=True):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=3)
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-OnlySnap-Token"] = self.state.token
        connection.request(method, path, json.dumps(body) if body is not None else None, headers)
        response = connection.getresponse()
        data = response.read()
        status, mime = response.status, response.getheader("Content-Type")
        connection.close()
        return status, json.loads(data) if mime.startswith("application/json") else data

    def test_get_catalog_is_same_origin_local_and_does_not_start_other_work(self):
        self.assertEqual(self.request("GET", "/api/trials/catalog?search=creator&page=2")[0], 200)
        self.calls.assert_called_once_with("catalog", {"search": "creator", "page": 2}, subscriptions=None)

    def test_claim_and_all_mutations_require_csrf(self):
        for route, body in (("claim", {"code": "one"}), ("check", {"code": "one"}), ("reload", {}), ("profiles", {"usernames": ["one"]})):
            self.assertEqual(self.request("POST", "/api/trials/" + route, body, token=False)[0], 403)
        self.calls.assert_not_called()

    def test_check_and_claim_preserve_meaningful_backend_status(self):
        payload = {"ok": False, "category": "verification", "kept": True, "message": "Verify on OnlyFans"}
        self.calls.return_value = 428, payload
        self.assertEqual(self.request("POST", "/api/trials/check", {"code": "one"}), (428, payload))
        self.calls.return_value = 409, {"ok": False, "error": "trial_check_required"}
        self.assertEqual(self.request("POST", "/api/trials/claim", {"code": "one"})[0], 409)

    def test_input_validation_happens_before_worker_and_onlyfans_session_required(self):
        for route, body in (("check", {"code": []}), ("profiles", {"usernames": ["../escape"]}), ("profiles", {"usernames": ["one"] * 25})):
            self.assertEqual(self.request("POST", "/api/trials/" + route, body)[0], 400)
        with patch.object(web.services, "auth_status", return_value={"configured": False}):
            self.assertEqual(self.request("POST", "/api/trials/claim", {"code": "one"})[0], 409)
        self.calls.assert_not_called()

    def test_avatar_decodes_only_valid_bounded_image_payload(self):
        self.calls.return_value = 200, {"mime": "image/png", "image": base64.b64encode(b"fictional-image").decode("ascii")}
        self.assertEqual(self.request("GET", "/api/trials/avatar?username=one"), (200, b"fictional-image"))
        self.calls.return_value = 200, {"mime": "text/html", "image": base64.b64encode(b"unsafe").decode("ascii")}
        self.assertEqual(self.request("GET", "/api/trials/avatar?username=one")[0], 404)


class TrialRateLimitTests(unittest.TestCase):
    def setUp(self):
        self.engine = importlib.import_module("OnlyFans")
        self.trials_web = importlib.import_module("OnlyFansTrialsWeb")

    def test_rate_limit_detection_and_classification(self):
        payload_400 = {"error": {"code": 0, "message": "Too many requests."}}
        self.assertEqual(self.engine.trial_detect_account_problem(payload_400), "rate_limited")
        self.assertEqual(self.engine.trial_classify_400(400, payload_400), "rate_limited")
        self.assertEqual(self.engine.trial_classify_400(429, payload_400), "rate_limited")
        self.assertFalse(self.engine.trial_response_is_definitive_invalid(400, payload_400))

    def test_rate_limit_inconclusive_message(self):
        payload = {"error": {"code": 0, "message": "Too many requests."}}
        msg = self.engine.trial_inconclusive_400_message(
            error='{"error":{"code":0,"message":"Too many requests."}}',
            payload=payload,
        )
        self.assertEqual(msg, "Too many requests. Wait 10 seconds between subscription requests.")

        msg_plain = self.engine.trial_inconclusive_400_message(error="Too many requests.")
        self.assertEqual(msg_plain, "Too many requests. Wait 10 seconds between subscription requests.")

    def test_backend_preserves_trial_on_rate_limit(self):
        url = "https://onlyfans.com/action/trial/testrate123"
        callbacks = {
            "load_urls": lambda: [url],
            "load_cache": lambda: {},
            "save_cache": lambda cache: None,
            "remove_url": Mock(),
            "delete_cached_url": Mock(),
            "parse_url": lambda u: {"code": "testrate123", "username": "creator1"},
            "check_url": lambda u: (400, {"error": {"code": 0, "message": "Too many requests."}}, '{"error":{"code":0,"message":"Too many requests."}}'),
            "claim_url": lambda u: (400, {"error": {"code": 0, "message": "Too many requests."}}, '{"error":{"code":0,"message":"Too many requests."}}'),
            "classify_400": self.engine.trial_classify_400,
            "format_400_message": self.engine.trial_inconclusive_400_message,
            "is_definitive_invalid": self.engine.trial_response_is_definitive_invalid,
            "record_from_check": lambda u, p: {},
            "get_profile": lambda user, ref: (200, {}),
            "fetch_avatar": lambda u: (200, "image/jpeg", b"img"),
        }
        backend = self.trials_web.FreeTrialsWebBackend(callbacks)
        self.assertIn(url, backend.records)

        # Check trial
        status, check_res = backend.check_trial("testrate123")
        self.assertEqual(status, 422)
        self.assertTrue(check_res.get("kept"))
        self.assertEqual(check_res.get("category"), "rate_limited")
        self.assertEqual(check_res.get("message"), "Too many requests. Wait 10 seconds between subscription requests.")
        callbacks["remove_url"].assert_not_called()
        self.assertIn(url, backend.records)

        # Claim trial
        status, claim_res = backend.claim_trial("testrate123")
        self.assertEqual(status, 422)
        self.assertTrue(claim_res.get("kept"))
        self.assertEqual(claim_res.get("category"), "rate_limited")
        self.assertEqual(claim_res.get("message"), "Too many requests. Wait 10 seconds between subscription requests.")
        callbacks["remove_url"].assert_not_called()
        self.assertIn(url, backend.records)

    def test_multi_link_creator_removes_only_dead_link_then_removes_profile_when_empty(self):
        url1 = "https://onlyfans.com/modela/trial/code1"
        url2 = "https://onlyfans.com/modela/trial/code2"
        url3 = "https://onlyfans.com/modela/trial/code3"
        removed_urls = []
        callbacks = {
            "load_urls": lambda: [url1, url2, url3],
            "load_cache": lambda: {},
            "save_cache": lambda cache: None,
            "remove_url": lambda u: removed_urls.append(u),
            "delete_cached_url": Mock(),
            "parse_url": lambda u: {"code": u.split("/")[-1], "username": "modela"},
            "check_url": lambda u: (404, {"error": {"message": "Trial not found"}}, "Trial not found") if "code1" in u else (200, {}, ""),
            "claim_url": lambda u: (200, {}, ""),
            "classify_400": self.engine.trial_classify_400,
            "format_400_message": self.engine.trial_inconclusive_400_message,
            "is_definitive_invalid": self.engine.trial_response_is_definitive_invalid,
            "record_from_check": lambda u, p: {"username": "modela", "days": 7},
            "get_profile": lambda user, ref: (200, {}),
            "fetch_avatar": lambda u: (200, "image/jpeg", b"img"),
        }
        backend = self.trials_web.FreeTrialsWebBackend(callbacks)
        self.assertEqual(len(backend.groups), 1)
        self.assertEqual(len(backend.groups[0]["trials"]), 3)
        self.assertEqual(backend.catalog()["groups"][0]["trialCount"], 3)

        # Check code1 which is dead (404)
        status, res = backend.check_trial("code1")
        self.assertEqual(status, 410)
        self.assertTrue(res.get("invalid"))
        self.assertIn(url1, removed_urls)
        self.assertNotIn(url1, backend.records)
        self.assertIn(url2, backend.records)
        self.assertIn(url3, backend.records)

        # Profile modela still exists and has 2 trials remaining
        self.assertEqual(len(backend.groups), 1)
        self.assertEqual(backend.groups[0]["username"], "modela")
        self.assertEqual(len(backend.groups[0]["trials"]), 2)
        self.assertEqual(backend.catalog()["groups"][0]["trialCount"], 2)

        # Now remove code2 as dead
        backend._remove_url(url2)
        self.assertEqual(len(backend.groups), 1)
        self.assertEqual(len(backend.groups[0]["trials"]), 1)
        self.assertEqual(backend.catalog()["groups"][0]["trialCount"], 1)

        # Remove last trial: profile is now completely gone from catalog
        backend._remove_url(url3)
        self.assertEqual(len(backend.groups), 0)
        self.assertEqual(len(backend.records), 0)
        self.assertEqual(len(backend.catalog()["groups"]), 0)

    def test_classify_400_handles_404_410_and_localized(self):
        self.assertEqual(self.engine.trial_classify_400(404), "invalid")
        self.assertEqual(self.engine.trial_classify_400(410), "invalid")
        self.assertEqual(self.engine.trial_classify_400(400, {"error": {"message": "offerta scaduta"}}), "invalid")
        self.assertEqual(self.engine.trial_classify_400(400, {"error": {"message": "link di prova non valido"}}), "invalid")

    def test_trial_remove_url_reports_to_server(self):
        with patch.object(self.engine, "_report_trial_consumed") as mock_report:
            url = "https://onlyfans.com/creator/trial/testremove123"
            self.engine.trial_remove_url(url, reason="invalid")
            mock_report.assert_called_once_with(url, reason="invalid")

    def test_subscribed_creators_hidden_and_counted_in_stats(self):
        url1 = "https://onlyfans.com/subbed_user/trial/code1"
        url2 = "https://onlyfans.com/subbed_user/trial/code2"
        url3 = "https://onlyfans.com/unsubbed_user/trial/code3"
        removed_urls = []
        callbacks = {
            "load_urls": lambda: [url1, url2, url3],
            "load_cache": lambda: {},
            "save_cache": lambda cache: None,
            "remove_url": lambda u: removed_urls.append(u),
            "delete_cached_url": Mock(),
            "parse_url": lambda u: {"code": u.split("/")[-1], "username": u.split("/")[3]},
            "check_url": lambda u: (200, {}, ""),
            "claim_url": lambda u: (200, {}, ""),
            "classify_400": self.engine.trial_classify_400,
            "format_400_message": self.engine.trial_inconclusive_400_message,
            "is_definitive_invalid": self.engine.trial_response_is_definitive_invalid,
            "record_from_check": lambda u, p: {"username": u.split("/")[3], "days": 7},
            "get_profile": lambda user, ref: (200, {}),
            "fetch_avatar": lambda u: (200, "image/jpeg", b"img"),
        }
        backend = self.trials_web.FreeTrialsWebBackend(callbacks, subscriptions=[{"username": "subbed_user"}])
        stats = backend.stats()
        self.assertEqual(stats["totalTxtLinks"], 3)
        self.assertEqual(stats["visibleLinks"], 1)
        self.assertEqual(stats["creatorCount"], 1)
        self.assertEqual(stats["hiddenSubscribedLinks"], 2)
        self.assertEqual(len(backend.groups), 1)
        self.assertEqual(backend.groups[0]["username"], "unsubbed_user")


    def test_claim_trial_preserves_url_and_hides_locally(self):
        url1 = "https://onlyfans.com/model1/trial/code1"
        url2 = "https://onlyfans.com/model2/trial/code2"
        removed_urls = []
        callbacks = {
            "load_urls": lambda: [url1, url2],
            "load_cache": lambda: {},
            "save_cache": lambda cache: None,
            "remove_url": lambda u: removed_urls.append(u),
            "delete_cached_url": Mock(),
            "parse_url": lambda u: {"code": u.split("/")[-1], "username": u.split("/")[3]},
            "check_url": lambda u: (200, {}, ""),
            "claim_url": lambda u: (200, {"user": {"subscribedByExpireDate": "2026-10-01"}}, ""),
            "classify_400": self.engine.trial_classify_400,
            "format_400_message": self.engine.trial_inconclusive_400_message,
            "is_definitive_invalid": self.engine.trial_response_is_definitive_invalid,
            "record_from_check": lambda u, p: {"username": u.split("/")[3], "days": 7},
            "get_profile": lambda user, ref: (200, {}),
            "fetch_avatar": lambda u: (200, "image/jpeg", b"img"),
        }
        backend = self.trials_web.FreeTrialsWebBackend(callbacks)
        self.assertEqual(backend.stats()["totalTxtLinks"], 2)
        self.assertEqual(backend.stats()["visibleLinks"], 2)
        self.assertEqual(backend.stats()["hiddenSubscribedLinks"], 0)

        # Claim code1
        status, res = backend.claim_trial("code1")
        self.assertEqual(status, 200)
        self.assertTrue(res.get("ok"))

        # Link must NOT be removed from DB / file!
        self.assertEqual(len(removed_urls), 0)
        self.assertIn(url1, backend.records)
        self.assertTrue(backend.records[url1]["already_subscribed"])

        # Stats must show it hidden locally for this user
        stats = backend.stats()
        self.assertEqual(stats["totalTxtLinks"], 2)
        self.assertEqual(stats["visibleLinks"], 1)
        self.assertEqual(stats["hiddenSubscribedLinks"], 1)
        self.assertEqual(len(backend.groups), 1)
        self.assertEqual(backend.groups[0]["username"], "model2")

        # Claim code2
        status2, res2 = backend.claim_trial("code2")
        self.assertEqual(status2, 200)
        self.assertEqual(len(removed_urls), 0)
        stats2 = backend.stats()
        self.assertEqual(stats2["totalTxtLinks"], 2)
        self.assertEqual(stats2["visibleLinks"], 0)
        self.assertEqual(stats2["hiddenSubscribedLinks"], 2)
        self.assertEqual(len(backend.groups), 0)

    def test_trial_remove_url_ignores_non_invalid_reason(self):
        with patch.object(self.engine, "_report_trial_consumed") as mock_report:
            url = "https://onlyfans.com/creator/trial/testremove123"
            res = self.engine.trial_remove_url(url, reason="claimed")
            self.assertFalse(res)
            mock_report.assert_not_called()


if __name__ == "__main__":
    unittest.main()
