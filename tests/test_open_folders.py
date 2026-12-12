"""Offline regression tests for recorded creator destinations and native openers."""
import base64
import contextlib
import http.client
import importlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Site"))
web = importlib.import_module("OnlySnapWeb")
worker = importlib.import_module("OnlySnapWorker")
paths = web.paths


class RecordedFolderTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.site = self.root / "Site"
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(patch.object(web, "SITE", self.site))
        self.stack.enter_context(patch.object(web.services, "auth_status", return_value={"configured": True, "method": "manual"}))
        self.stack.enter_context(patch.object(web.services, "browser_status", return_value={"autoLoginAvailable": False}))
        self.stack.enter_context(patch.object(web.services, "tool_status", return_value=[]))
        self.stack.enter_context(patch.object(web, "dependency_status", return_value={"ready": True, "items": []}))
        self.state = web.AppState()
        self.destination = self.root / "Captured download location"
        self.folder = self.destination / "Creator one"
        self.folder.mkdir(parents=True)
        self.job = {"id": "job-1", "kind": "download", "platform": "onlyfans", "status": "completed",
                    "downloadRoot": str(self.destination.resolve()), "creatorIds": ["1", "2"], "folders": [], "logs": []}
        self.state.record_folder(self.job, {"creatorId": "1", "name": "Creator one", "path": str(self.folder)})
        self.state.history.append(self.job)

    def tearDown(self):
        self.state.close()
        self.stack.close()
        self.temporary.cleanup()

    def test_open_uses_recorded_job_path_after_preferences_change(self):
        web.write_settings("onlyfans", {"download_directory": str(self.root / "New preference")})
        with patch.object(paths, "open_folder", return_value={"opened": True}) as opener:
            result = self.state.open_download_folder("job-1", "1")
        opener.assert_called_once_with(self.folder.resolve())
        self.assertTrue(result["opened"])

    def test_unknown_job_or_creator_never_opens_a_folder(self):
        with patch.object(paths, "open_folder") as opener:
            for job_id, creator_id in (("missing", "1"), ("job-1", "unknown"), (None, "1")):
                with self.assertRaises(web.APIError):
                    self.state.open_download_folder(job_id, creator_id)
        opener.assert_not_called()

    def test_moved_folder_is_unavailable_and_is_not_recreated(self):
        self.folder.rmdir()
        with patch.object(paths, "open_folder") as opener:
            with self.assertRaisesRegex(web.APIError, "moved or deleted"):
                self.state.open_download_folder("job-1", "1")
            snapshot = self.state.snapshot()
        self.assertFalse(snapshot["jobs"]["history"][0]["folders"][0]["available"])
        self.assertFalse(self.folder.exists())
        opener.assert_not_called()

    def test_record_rejects_traversal_outside_root_and_unknown_creator(self):
        for candidate in (self.root / "Elsewhere", self.destination / ".." / "Elsewhere"):
            with self.assertRaises(web.APIError):
                self.state.record_folder(self.job, {"creatorId": "1", "path": str(candidate)})
        with self.assertRaises(web.APIError):
            self.state.record_folder(self.job, {"creatorId": "unknown", "path": str(self.folder)})

    def test_resolved_symlink_escape_is_rejected_even_after_recording(self):
        outside = self.root / "Outside"
        original_resolve = Path.resolve

        def resolve(path, *args, **kwargs):
            return outside if path == self.folder else original_resolve(path, *args, **kwargs)

        with patch.object(Path, "resolve", resolve), patch.object(paths, "open_folder") as opener:
            with self.assertRaises(web.APIError):
                self.state.open_download_folder("job-1", "1")
        opener.assert_not_called()

    def test_replaced_root_symlink_does_not_redefine_saved_root(self):
        outside = self.root / "Outside"
        original_resolve = Path.resolve

        def resolve(path, *args, **kwargs):
            if path == self.destination:
                return outside
            if path == self.folder:
                return outside / self.folder.name
            return original_resolve(path, *args, **kwargs)

        with patch.object(Path, "resolve", resolve):
            with self.assertRaises(paths.PathError):
                paths.checked_creator_folder(self.destination, self.folder)

    def test_creator_folder_event_tracks_canonical_name_once(self):
        renamed = self.destination / "Canonical username"
        self.state.record_folder(self.job, {"creatorId": "1", "name": "Creator one", "path": str(renamed)})
        self.assertEqual(len(self.job["folders"]), 1)
        self.assertEqual(self.job["folders"][0]["path"], str(renamed.resolve()))

    def wait_finished(self):
        deadline = time.monotonic() + 3
        while self.state.active is not None and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIsNone(self.state.active)
        return self.state.history[0]

    def test_download_success_ends_after_all_stats_with_one_completion(self):
        def download(job, event):
            self.state.append_log(job, "SYNC COMPLETED.")
            self.state.append_log(job, "- Total files scanned: 35")
            self.state.append_log(job, "- New files downloaded: 35")
        self.state.start_job("download", "onlyfans", download)
        job = self.wait_finished()
        self.assertEqual([item["message"] for item in job["logs"]],
                         ["- Total files scanned: 35", "- New files downloaded: 35", "Download completed."])
        self.assertEqual(job["message"], "Download completed.")

    def test_cancelled_or_failed_job_never_claims_completion(self):
        def cancelled(job, event):
            event.set()
        def failed(job, event):
            raise web.APIError("Synthetic failure.")
        for target, status in ((cancelled, "cancelled"), (failed, "failed")):
            self.state.start_job("download", "onlyfans", target)
            job = self.wait_finished()
            self.assertEqual(job["status"], status)
            self.assertNotIn("Download completed.", [item["message"] for item in job["logs"]])

    def test_new_download_passes_immutable_root_to_worker(self):
        web.write_settings("patreon", {"download_directory": str(self.destination)})
        self.state.discovery["patreon"].update(status="ready", creators=[{"id": "2", "name": "Second", "username": "second"}])
        payloads = []
        def run(payload, event, job, **kwargs):
            payloads.append(payload)
            return {"status": "completed"}
        with patch.object(self.state, "run_worker", side_effect=run):
            self.state.start_download("patreon", ["2"])
            job = self.wait_finished()
        self.assertEqual(payloads[0]["downloadRoot"], str(self.destination.resolve()))
        self.assertEqual(job["downloadRoot"], str(self.destination.resolve()))

    def test_http_endpoint_requires_token_and_record_identifiers(self):
        server = web.create_server(0, self.state)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def post(payload, token=True):
            connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
            headers = {"Content-Type": "application/json"}
            if token:
                headers["X-OnlySnap-Token"] = self.state.token
            connection.request("POST", "/api/folders/open", json.dumps(payload), headers)
            response = connection.getresponse()
            status = response.status
            response.read()
            connection.close()
            return status
        try:
            with patch.object(paths, "open_folder", return_value={"opened": True}) as opener:
                self.assertEqual(post({"jobId": "job-1", "creatorId": "1"}, token=False), 403)
                self.assertEqual(post({"jobId": "job-1", "creatorId": "1", "path": str(self.root)}), 400)
                self.assertEqual(post({"jobId": "job-1", "creatorId": "1"}), 200)
                opener.assert_called_once_with(self.folder.resolve())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)


class NativeFolderTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.folder = Path(self.temporary.name) / "Creator 'quote' & $name"
        self.folder.mkdir()

    def tearDown(self):
        self.temporary.cleanup()

    def test_windows_path_is_data_and_exact_window_focus_is_requested(self):
        with patch.object(sys, "platform", "win32"), patch.object(paths, "_windows_folder_opener") as get_opener:
            get_opener.return_value.open.return_value = {"opened": True, "foreground": True}
            result = paths.open_folder(self.folder)
        get_opener.return_value.open.assert_called_once_with(self.folder)
        helper = ROOT / "Site" / "OnlySnapFolder.ps1"
        script = helper.read_text(encoding="utf-8")
        self.assertIn("Document.Folder.Self.Path", script)
        self.assertIn("SetForegroundWindow", script)
        self.assertIn("ShowWindowAsync", script)
        self.assertIn("GetForegroundWindow", script)
        self.assertNotIn("AttachThreadInput", script)
        self.assertTrue(result["foregroundRequested"])
        self.assertTrue(result["foreground"])

    def test_windows_refused_focus_reports_opened_without_claiming_foreground(self):
        with patch.object(sys, "platform", "win32"), patch.object(paths, "_windows_folder_opener") as get_opener:
            get_opener.return_value.open.return_value = {"opened": True, "foreground": False}
            result = paths.open_folder(self.folder)
        self.assertTrue(result["opened"])
        self.assertFalse(result["foreground"])
        self.assertIn("kept it in the background", result["message"])

    def test_windows_missing_window_is_an_error(self):
        with patch.object(sys, "platform", "win32"), patch.object(paths, "_windows_folder_opener") as get_opener:
            get_opener.return_value.open.return_value = {"opened": False, "foreground": False, "error": "window_not_found"}
            with self.assertRaisesRegex(paths.PathError, "Could not find the Explorer window"):
                paths.open_folder(self.folder)

    def test_windows_invalid_result_never_reports_success(self):
        for output in (None, [], {}, {"opened": True, "foreground": "true"}, {"opened": 1, "foreground": True}):
            with self.subTest(output=output), patch.object(sys, "platform", "win32"), patch.object(paths, "_windows_folder_opener") as get_opener:
                get_opener.return_value.open.return_value = output
                with self.assertRaises(paths.PathError):
                    paths.open_folder(self.folder)

    def test_windows_timeout_or_failed_helper_is_an_error(self):
        with patch.object(sys, "platform", "win32"), patch.object(paths, "_windows_folder_opener") as get_opener:
            get_opener.return_value.open.side_effect = paths.FolderBridgeError("Opening the folder timed out. Try again.")
            with self.assertRaises(paths.PathError):
                paths.open_folder(self.folder)
        with patch.object(sys, "platform", "win32"), patch.object(paths, "_windows_folder_opener") as get_opener:
            get_opener.return_value.open.return_value = {"opened": False, "foreground": False, "error": "open_failed"}
            with self.assertRaises(paths.PathError):
                paths.open_folder(self.folder)

    def test_macos_activates_finder_with_literal_path(self):
        with patch.object(sys, "platform", "darwin"), patch.dict(paths.os.environ, {}, clear=True), patch.object(paths.subprocess, "run") as run:
            paths.open_folder(self.folder)
        self.assertEqual(run.call_args.args[0], ["open", "-a", "Finder", str(self.folder)])

    def test_macos_ssh_does_not_open_finder(self):
        for key in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY"):
            with self.subTest(marker=key), patch.object(sys, "platform", "darwin"), \
                    patch.dict(paths.os.environ, {key: "remote"}, clear=True), patch.object(paths.subprocess, "run") as run:
                self.assertFalse(paths.folder_open_available())
                with self.assertRaisesRegex(paths.PathError, "desktop session"):
                    paths.open_folder(self.folder)
                run.assert_not_called()

    def test_linux_gui_opens_file_manager_but_headless_does_not(self):
        with patch.object(sys, "platform", "linux"), patch.dict(paths.os.environ, {"DISPLAY": ":0"}, clear=True), patch.object(paths.shutil, "which", return_value="/usr/bin/xdg-open"), patch.object(paths.subprocess, "run") as run:
            self.assertTrue(paths.folder_open_available())
            paths.open_folder(self.folder)
            self.assertEqual(run.call_args.args[0], ["xdg-open", str(self.folder)])
        with patch.object(sys, "platform", "linux"), patch.dict(paths.os.environ, {}, clear=True), patch.object(paths.subprocess, "run") as run:
            self.assertFalse(paths.folder_open_available())
            with self.assertRaisesRegex(paths.PathError, "desktop session"):
                paths.open_folder(self.folder)
            run.assert_not_called()

    def test_missing_or_failed_native_opener_is_clear_error(self):
        with patch.object(sys, "platform", "darwin"), patch.dict(paths.os.environ, {}, clear=True), patch.object(paths.subprocess, "run", side_effect=OSError):
            with self.assertRaisesRegex(paths.PathError, "Could not open"):
                paths.open_folder(self.folder)


@unittest.skipUnless(shutil.which("powershell.exe"), "PowerShell compilation is Windows-only")
class WindowsFocusLogicTests(unittest.TestCase):
    def powershell(self, command, environment=None, input_text=None):
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(command.encode("utf-16le")).decode("ascii")],
                                capture_output=True, text=True, encoding="utf-8", timeout=25, env=environment, input=input_text,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_compile_only_does_not_open_explorer_or_call_native_gui(self):
        environment = dict(os.environ, ONLYSNAP_FOLDER_HELPER=str(ROOT / "Site" / "OnlySnapFolder.ps1"))
        output = self.powershell("& ([scriptblock]::Create([System.IO.File]::ReadAllText($env:ONLYSNAP_FOLDER_HELPER))) -CompileOnly", environment)
        self.assertEqual(json.loads(output), {"compiled": True})

    def test_focus_algorithm_with_fake_desktop_and_no_native_calls(self):
        source = (ROOT / "Site" / "OnlySnapFolder.ps1").read_text(encoding="utf-8").split("@'", 1)[1].split("'@", 1)[0]
        fake = r'''
public class FakeFolderDesktop : OnlySnapFolderDesktop {
    public IntPtr Current = new IntPtr(7);
    public bool Direct, AltWorks, Minimized, Unsafe, WindowChanged, Async, AcceptedButUnconfirmed;
    public uint Inserted = 2;
    public int Requests, Restores, AltCalls, Releases, Pauses, PausesBeforeAlt = -1;
    public override IntPtr Foreground() { return WindowChanged && Requests > 0 ? new IntPtr(8) : Current; }
    public override bool IsMinimized(IntPtr window) { return Minimized; }
    public override void Restore(IntPtr window) { Restores++; }
    public override bool RequestForeground(IntPtr window) {
        Requests++;
        if ((Requests == 1 && Direct) || (Requests == 2 && AltWorks)) Current = window;
        return Direct || Async || AcceptedButUnconfirmed || (Requests == 2 && AltWorks);
    }
    public override bool SafeForAlt() { return !Unsafe; }
    public override uint SendAltPair() { AltCalls++; PausesBeforeAlt = Pauses; return Inserted; }
    public override void ReleaseAlt() { Releases++; }
    public override void Pause() { Pauses++; if (Async && Pauses == 2) Current = new IntPtr(42); }
}
public static class FolderFocusScenarios {
    private static int count;
    private static void Check(string name, FakeFolderDesktop desktop, bool expected, int alt, int restore, int release) {
        bool actual = OnlySnapFolderFocus.Focus(desktop, new IntPtr(42));
        if (actual != expected || desktop.AltCalls != alt || desktop.Restores != restore || desktop.Releases != release)
            throw new Exception("Failed folder focus scenario: " + name);
        count++;
    }
    public static int Run() {
        Check("already foreground", new FakeFolderDesktop { Current = new IntPtr(42) }, true, 0, 0, 0);
        Check("direct without resizing maximized", new FakeFolderDesktop { Direct = true }, true, 0, 0, 0);
        Check("restore minimized", new FakeFolderDesktop { Minimized = true, Direct = true }, true, 0, 1, 0);
        Check("asynchronous foreground acknowledgement", new FakeFolderDesktop { Async = true }, true, 0, 0, 0);
        FakeFolderDesktop immediate = new FakeFolderDesktop { AltWorks = true };
        Check("one immediate Alt attempt succeeds", immediate, true, 1, 0, 0);
        if (immediate.PausesBeforeAlt != 0) throw new Exception("A refused native request waited before its fallback.");
        Check("refused despite Alt", new FakeFolderDesktop(), false, 1, 0, 0);
        Check("held keys or menu prohibit Alt", new FakeFolderDesktop { Unsafe = true }, false, 0, 0, 0);
        Check("user changed foreground during wait", new FakeFolderDesktop { WindowChanged = true }, false, 0, 0, 0);
        FakeFolderDesktop unconfirmed = new FakeFolderDesktop { AcceptedButUnconfirmed = true };
        Check("accepted request still needs exact foreground confirmation", unconfirmed, false, 1, 0, 0);
        if (unconfirmed.Pauses > 8) throw new Exception("Foreground confirmation exceeded its bounded wait.");
        Check("partial Alt released", new FakeFolderDesktop { Inserted = 1 }, false, 1, 0, 1);
        Check("blocked SendInput", new FakeFolderDesktop { Inserted = 0 }, false, 1, 0, 0);
        return count;
    }
}
'''
        with tempfile.TemporaryDirectory() as temporary:
            code_file = Path(temporary) / "folder-focus-cases.cs"
            code_file.write_text(source + fake, encoding="utf-8")
            environment = dict(os.environ, ONLYSNAP_FOCUS_TEST_SOURCE=str(code_file))
            output = self.powershell("$ErrorActionPreference = 'Stop'; Add-Type -TypeDefinition ([System.IO.File]::ReadAllText($env:ONLYSNAP_FOCUS_TEST_SOURCE)); [FolderFocusScenarios]::Run()", environment)
        self.assertEqual(output.strip(), "11")

    def test_persistent_protocol_is_quiet_correlates_requests_and_recovers_after_errors(self):
        # Replace only COM initialization; the real parser, worker loop and
        # compilation run unchanged, with no native GUI calls or folder opens.
        environment = dict(os.environ, ONLYSNAP_FOLDER_HELPER=str(ROOT / "Site" / "OnlySnapFolder.ps1"))
        command = r'''
$source = [System.IO.File]::ReadAllText($env:ONLYSNAP_FOLDER_HELPER)
$source = $source.Replace('$script:OnlySnapShell = New-Object -ComObject Shell.Application', '$script:OnlySnapShell = [pscustomobject]@{}')
& ([scriptblock]::Create($source)) -Server
'''
        requests = [
            json.dumps({"id": "warmup", "action": "ping"}),
            "not json",
            json.dumps({"id": "missing-folder", "action": "open", "folder": "relative-path-is-rejected"}),
            json.dumps({"id": "unknown-action", "action": "unsupported"}),
            json.dumps({"id": "still-alive-\u00e9", "action": "ping"}, ensure_ascii=False),
        ]
        output = self.powershell(command, environment, "\n".join(requests) + "\n")
        responses = [json.loads(line) for line in output.splitlines()]
        self.assertEqual(len(responses), 6)
        self.assertEqual(responses[0], {"event": "ready", "protocol": 1})
        self.assertEqual(responses[1], {"id": "warmup", "opened": False, "foreground": False, "pong": True})
        self.assertEqual(responses[2], {"id": None, "opened": False, "foreground": False, "error": "invalid_request"})
        self.assertEqual(responses[3], {"id": "missing-folder", "opened": False, "foreground": False, "error": "open_failed"})
        self.assertEqual(responses[4], {"id": "unknown-action", "opened": False, "foreground": False, "error": "invalid_request"})
        self.assertEqual(responses[5], {"id": "still-alive-\u00e9", "opened": False, "foreground": False, "pong": True})


class WorkerFolderTests(unittest.TestCase):
    def test_patreon_records_each_creator_using_the_engine_sanitized_vanity(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            engine = types.SimpleNamespace()
            engine.profile_directory = lambda creator: str(engine.creator_directory("patreon", creator))
            def collections(identifier, vanity, *args):
                Path(engine.profile_directory(vanity)).mkdir()
            engine.download_collections = collections
            engine.download_creator_feed = lambda identifier, vanity, *args: engine.profile_directory(vanity)
            events = []
            worker.ERRORS.clear()
            worker.CANCELLED.clear()
            creators = [{"id": "1", "username": "First/vanity", "name": "First"},
                        {"id": "2", "username": "Second vanity", "name": "Second"}]
            with patch.object(worker, "emit", side_effect=lambda event, **fields: events.append({"event": event, **fields})):
                worker.download("patreon", engine, creators, str(root))
            folders = [event for event in events if event["event"] == "folder"]
            self.assertEqual([event["creatorId"] for event in folders], ["1", "2"])
            self.assertEqual([event["path"] for event in folders], [str(root / "First_vanity"), str(root / "Second vanity")])

    def test_worker_records_actual_canonical_engine_path_and_pins_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            engine = types.SimpleNamespace(PROFILE="", download_directory=lambda *_: root / "changed")
            engine.creator_directory = paths.creator_directory
            engine.profile_directory = lambda profile=None: str(engine.creator_directory("onlyfans", engine.PROFILE if profile is None else profile))
            class Manager:
                def __init__(self, log):
                    self.log = log
                def run_mass_download(self, username, progress):
                    engine.PROFILE = username + "-canonical"
                    folder = Path(engine.profile_directory())
                    folder.mkdir()
                    self.log("- Total files scanned: 1")
            engine.DownloadManager = Manager
            worker.ERRORS.clear()
            worker.CANCELLED.clear()
            events = []
            with patch.object(worker, "emit", side_effect=lambda event, **fields: events.append({"event": event, **fields})):
                worker.download("onlyfans", engine, [{"id": "1", "username": "example", "name": "Example"}], str(root))
            folder_event = next(event for event in events if event["event"] == "folder")
            self.assertEqual(folder_event["path"], str(root / "example-canonical"))
            self.assertEqual(folder_event["creatorId"], "1")
            self.assertTrue((root / "example-canonical").is_dir())
            self.assertEqual(engine.download_directory("onlyfans"), root)


if __name__ == "__main__":
    unittest.main()
