"""Offline subscription discovery and atomic cache updates for both interfaces."""

from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


SITE = Path(__file__).resolve().parents[1] / "Site"
sys.path.insert(0, str(SITE))
import OnlySnapWorker as worker
from OnlySnapSubscriptions import (
    SubscriptionError, collect_subscriptions, load_subscriptions, save_subscriptions,
)


class SubscriptionTests(unittest.TestCase):
    def test_short_pages_overlap_and_advance_by_received_rows(self):
        trial = {"id": 1, "username": "sample", "currentSubscribePrice": 0,
                 "subscribedByData": {"subscribes": [{"type": "trial"}]}}
        fetch = Mock(side_effect=[
            SimpleNamespace(json=lambda: {"list": [trial, {"id": 2}], "hasMore": True}),
            [{"id": "2"}, {"id": 3, "currentSubscribePrice": 0, "subscribedByData": {"subscribes": None}}],
            [{"id": 4, "currentSubscribePrice": 5}],
            [],
        ])
        rows = collect_subscriptions(fetch)
        self.assertEqual([row["id"] for row in rows], [1, 2, 3, 4])
        self.assertEqual([row["type"] for row in rows], ["Trial", "Paid", "Free", "Paid"])
        self.assertEqual(rows[1]["username"], "2")
        self.assertNotIn("type", trial)
        self.assertEqual([call.args[0]["offset"] for call in fetch.call_args_list], ["0", "2", "4", "5"])
        self.assertEqual(fetch.call_args_list[0].args[0], {
            "type": "active", "sort": "desc", "field": "expire_date", "limit": "50", "offset": "0",
        })

    def test_terminal_flag_stops_without_an_extra_request(self):
        for rows in ([], [{"id": 1}, {"id": "1"}]):
            with self.subTest(rows=rows):
                fetch = Mock(return_value={"list": rows, "hasMore": False})
                self.assertEqual(len(collect_subscriptions(fetch)), int(bool(rows)))
                fetch.assert_called_once()

    def test_invalid_page_does_not_publish_a_partial_result(self):
        first = {"list": [{"id": 10}], "hasMore": True}
        for bad in (None, {}, [None], [{}], [{"id": True}], [{"id": []}], [],
                    {"list": [], "hasMore": False}, {"list": [{"id": 20}], "hasMore": "false"},
                    {"list": [{"id": 20}], "error": "private text"},
                    SimpleNamespace(json=Mock(side_effect=ValueError("private text"))),
                    SimpleNamespace(status_code=500, json=lambda: []),
                    TimeoutError("private text")):
            with self.subTest(page=bad):
                engine = SimpleNamespace(api_request=Mock(side_effect=[first, bad]), save_to_cache=Mock())
                with self.assertRaises(worker.EngineFailure) as caught:
                    worker.onlyfans_creators(engine)
                self.assertEqual(caught.exception.code, "invalid_response")
                self.assertNotIn("private text", str(caught.exception))
                engine.save_to_cache.assert_not_called()

    def test_empty_page_promising_more_is_not_an_empty_snapshot(self):
        with self.assertRaises(SubscriptionError) as caught:
            collect_subscriptions(lambda params: {"list": [], "hasMore": True})
        self.assertEqual(caught.exception.code, "invalid_response")

    def test_repeated_page_or_excessive_pagination_stops(self):
        repeat = Mock(side_effect=[[{"id": 4}], {"list": [{"id": "4"}], "hasMore": False}])
        endless = Mock(side_effect=lambda params: [{"id": int(params["offset"]) + 1}])
        with patch("OnlySnapSubscriptions.MAX_PAGES", 3):
            for fetch, expected_calls in ((repeat, 2), (endless, 3)):
                with self.assertRaises(SubscriptionError) as caught:
                    collect_subscriptions(fetch)
                self.assertEqual(caught.exception.code, "pagination_stalled")
                self.assertEqual(fetch.call_count, expected_calls)

    def test_cancel_before_or_during_final_fetch_does_not_write(self):
        for before in (True, False):
            stop = Mock(side_effect=[True] if before else [False, True])
            engine = SimpleNamespace(api_request=Mock(return_value={"list": [{"id": 1}], "hasMore": False}),
                                     save_to_cache=Mock())
            with self.subTest(before=before), patch.object(worker.CANCELLED, "is_set", stop):
                with self.assertRaises(worker.EngineFailure) as caught:
                    worker.onlyfans_creators(engine)
                self.assertEqual(caught.exception.code, "cancelled")
                self.assertEqual(engine.api_request.call_count, 0 if before else 1)
                engine.save_to_cache.assert_not_called()

    def test_worker_preserves_existing_categorized_failure(self):
        failure = worker.EngineFailure("Request failed", "request_rejected")
        engine = SimpleNamespace(api_request=Mock(side_effect=failure), save_to_cache=Mock())
        with self.assertRaises(worker.EngineFailure) as caught:
            worker.onlyfans_creators(engine)
        self.assertIs(caught.exception, failure)
        engine.save_to_cache.assert_not_called()


class SubscriptionCacheTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "account_1" / "subs_cache.json"
        self.rows = [{"id": 1, "username": "esempio", "name": "Caffè", "type": "Trial"}]

    def test_round_trip_and_empty_list(self):
        self.assertEqual(load_subscriptions(self.path), [])
        self.assertFalse(self.path.parent.exists())
        save_subscriptions(self.path, self.rows)
        self.assertEqual(load_subscriptions(self.path), self.rows)
        save_subscriptions(self.path, [])
        self.assertEqual(load_subscriptions(self.path), [])

    def test_bad_cache_returns_no_partial_rows(self):
        self.path.parent.mkdir()
        for contents in (b"{", b'{"error":1}', b'[{"id":1},{}]', b"\xff"):
            self.path.write_bytes(contents)
            self.assertEqual(load_subscriptions(self.path), [])
            self.assertEqual(self.path.read_bytes(), contents)

    def test_failed_or_invalid_write_preserves_previous_snapshot(self):
        save_subscriptions(self.path, self.rows)
        before = self.path.read_bytes()
        with self.assertRaises(SubscriptionError):
            save_subscriptions(self.path, [{"id": 2}, {}])
        with patch("OnlySnapSync.os.replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                save_subscriptions(self.path, [])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])


if __name__ == "__main__":
    unittest.main()
