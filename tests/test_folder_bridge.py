"""Folder helper transport tests. Synthetic children never call desktop APIs."""
import base64
import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Site"))
transport = importlib.import_module("OnlySnapFolderBridge")

FAKE_HELPER = r'''
import json, os, sys, time
mode = os.environ.get("ONLYSNAP_BRIDGE_TEST_MODE", "normal")
events = os.environ["ONLYSNAP_BRIDGE_TEST_EVENTS"]
def emit(message):
    print(json.dumps(message), flush=True)
if mode == "slow_start": time.sleep(.3)
emit({"event": "ready", "protocol": 2 if mode == "bad_ready" else 1})
for line in sys.stdin:
    request = json.loads(line)
    with open(events, "a", encoding="utf-8") as output:
        output.write(json.dumps(request) + "\n")
    if mode in {"timeout", "close_pending"}: time.sleep(5)
    if mode == "slow_reply": time.sleep(.3)
    if mode == "exit": sys.exit(0)
    if mode == "bad_json": print("invalid-json", flush=True); continue
    reply = {"id": request["id"], "opened": request["action"] == "open", "foreground": request["action"] == "open"}
    if request["action"] == "ping": reply["pong"] = True
    if request.get("folder") == "missing": reply.update(opened=False, foreground=False, error="window_not_found")
    if mode == "wrong_id": reply["id"] = "another-request"
    if mode == "bad_bool": reply["foreground"] = "true"
    if mode == "impossible": reply.update(opened=False, foreground=True)
    emit(reply)
'''


class FolderBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        self.script = self.directory / "fake_folder_helper.py"
        self.script.write_text(FAKE_HELPER, encoding="utf-8")
        self.events = self.directory / "events.jsonl"
        self.processes = []
        self.commands = []
        self.bridges = []

    def tearDown(self):
        for bridge in self.bridges:
            bridge.close()
        for process in self.processes:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=2)
        self.temporary.cleanup()

    def bridge(self, mode="normal", timeout=2):
        def start(command, **options):
            self.commands.append((command, options.copy()))
            options["env"] = dict(options["env"], ONLYSNAP_BRIDGE_TEST_MODE=mode, ONLYSNAP_BRIDGE_TEST_EVENTS=str(self.events))
            process = transport.subprocess.Popen([sys.executable, "-u", str(self.script)], **options)
            self.processes.append(process)
            return process
        bridge = transport.FolderBridge(timeout=timeout, process_factory=start)
        self.bridges.append(bridge)
        return bridge

    def recorded(self):
        return [json.loads(line) for line in self.events.read_text(encoding="utf-8").splitlines()] if self.events.exists() else []

    def wait_request(self):
        deadline = time.monotonic() + 2
        while not self.events.exists() and time.monotonic() < deadline:
            time.sleep(.005)
        self.assertTrue(self.events.exists())

    def test_prewarm_is_nonblocking_and_opens_no_folder(self):
        bridge = self.bridge("slow_start")
        started = time.monotonic()
        thread = bridge.prewarm()
        self.assertLess(time.monotonic() - started, .2)
        self.assertIs(bridge.prewarm(), thread)
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(self.processes), 1)
        self.assertEqual(self.recorded(), [])
        self.assertTrue(bridge.ping()["pong"])

    def test_clicks_reuse_process_and_keep_folder_as_literal_json(self):
        bridge = self.bridge()
        self.assertTrue(bridge.ping()["pong"])
        folder = "C:\\Creatori\\D'Amico $name & café"
        self.assertTrue(bridge.open(folder)["foreground"])
        self.assertTrue(bridge.open("C:\\Other creator")["foreground"])
        self.assertEqual(len(self.processes), 1)
        recorded = self.recorded()
        self.assertEqual(recorded[1]["folder"], folder)
        self.assertEqual(len({request["id"] for request in recorded}), 3)
        command, options = self.commands[0]
        loader = base64.b64decode(command[-1]).decode("utf-16le")
        self.assertIn("-Server", loader)
        self.assertNotIn(folder, loader)
        self.assertNotIn("-ExecutionPolicy", command)
        self.assertLess(sum(map(len, command)), 1000)
        self.assertEqual(options["creationflags"], getattr(transport.subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(Path(options["env"]["ONLYSNAP_FOLDER_HELPER"]).name, "OnlySnapFolder.ps1")

    def test_timeout_kills_owned_helper_and_never_replays_click(self):
        bridge = self.bridge("timeout", timeout=.25)
        with self.assertRaisesRegex(transport.FolderBridgeError, "timed out"):
            bridge.open("C:\\Creator")
        self.assertEqual(len(self.processes), 1)
        self.assertIsNotNone(self.processes[0].poll())
        self.assertEqual(len(self.recorded()), 1)

    def test_protocol_failures_kill_helper_without_automatic_replay(self):
        for mode in ("wrong_id", "bad_bool", "impossible", "bad_json", "exit", "bad_ready"):
            with self.subTest(mode=mode):
                bridge = self.bridge(mode)
                previous = len(self.processes)
                with self.assertRaises(transport.FolderBridgeError):
                    bridge.open("C:\\Creator")
                self.assertEqual(len(self.processes), previous + 1)
                self.assertIsNotNone(self.processes[-1].poll())

    def test_normal_missing_folder_error_keeps_healthy_helper(self):
        bridge = self.bridge()
        result = bridge.open("missing")
        self.assertFalse(result["opened"])
        self.assertEqual(result["error"], "window_not_found")
        self.assertTrue(bridge.ping()["pong"])
        self.assertEqual(len(self.processes), 1)

    def test_concurrent_click_is_rejected_instead_of_opening_late(self):
        bridge = self.bridge("slow_reply")
        result = []
        pending = threading.Thread(target=lambda: result.append(bridge.open("C:\\First")))
        pending.start()
        self.wait_request()
        started = time.monotonic()
        with self.assertRaisesRegex(transport.FolderBridgeError, "Another folder"):
            bridge.open("C:\\Second")
        self.assertLess(time.monotonic() - started, .1)
        pending.join(2)
        self.assertTrue(result[0]["foreground"])
        self.assertEqual([request["folder"] for request in self.recorded()], ["C:\\First"])

    def test_close_cancels_pending_request_and_prevents_respawn(self):
        bridge = self.bridge("close_pending")
        failures = []
        def open_pending():
            try:
                bridge.open("C:\\First")
            except transport.FolderBridgeError as error:
                failures.append(str(error))
        pending = threading.Thread(target=open_pending)
        pending.start()
        self.wait_request()
        bridge.close()
        pending.join(1)
        self.assertFalse(pending.is_alive())
        self.assertEqual(len(failures), 1)
        self.assertIsNotNone(self.processes[0].poll())
        with self.assertRaisesRegex(transport.FolderBridgeError, "shutting down"):
            bridge.open("C:\\Second")
        self.assertEqual(len(self.processes), 1)

    def test_new_click_restarts_previously_exited_helper(self):
        bridge = self.bridge()
        bridge.ping()
        self.processes[0].kill()
        self.processes[0].wait(timeout=2)
        self.assertTrue(bridge.open("C:\\New click")["opened"])
        self.assertEqual(len(self.processes), 2)
        self.assertEqual([request["action"] for request in self.recorded()], ["ping", "open"])

    def test_click_can_wait_for_background_initialization_once(self):
        bridge = self.bridge("slow_start")
        bridge.prewarm()
        self.assertTrue(bridge.open("C:\\First click")["opened"])
        self.assertEqual(len(self.processes), 1)


if __name__ == "__main__":
    unittest.main()
