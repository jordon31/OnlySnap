"""Exercise the terminal screens offline, without importing engine startup code."""

import ast
from contextlib import nullcontext
from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
import re
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


SOURCE = Path(__file__).resolve().parents[1] / "Site" / "OnlyFans.py"
TREE = ast.parse(SOURCE.read_text(encoding="utf-8"))
CODE = compile(ast.Module(body=[
    node for node in TREE.body
    if isinstance(node, ast.ClassDef) and node.name in ("SettingsScreen", "OnlySnapTUI")
], type_ignores=[]), str(SOURCE), "exec")
CREATORS = [{"id": 1, "username": "first"}, {"id": 2, "username": "second", "type": "Free"}]


def screens(real=False):
    env = dict(re=re, threading=threading, CURRENT_VERSION="test",
               load_config=Mock(side_effect=lambda: {"settings": {"other": True}}),
               save_config=Mock(), validate_directory=Mock(side_effect=lambda folder: folder),
               load_from_cache=Mock(return_value=deepcopy(CREATORS)),
               fetch_and_cache_subs=Mock(return_value=deepcopy(CREATORS)),
               DownloadManager=Mock(side_effect=lambda log: SimpleNamespace(stop_requested=False)))
    if real:
        # Use precisely the application's Textual imports. No platform imports,
        # network, credentials, real configuration, or on-disk cache.
        imports = [n for n in TREE.body if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("textual")]
        exec(compile(ast.Module(body=imports, type_ignores=[]), str(SOURCE), "exec"), env)
    else:
        event = SimpleNamespace(Pressed=None, Changed=None, RowSelected=None)
        decorate = lambda *args, **kwargs: lambda func: func
        env.update(Screen=object, App=object, ComposeResult=object, Button=event, Select=event,
                   DataTable=event, Input=event, on=decorate, work=decorate)
    exec(CODE, env)
    env["OnlySnapTUI"].check_updates = lambda self: None
    return env


class TerminalTests(unittest.TestCase):
    def setUp(self):
        self.env = screens()
        self.widgets = {}
        self.ui = ui = self.env["OnlySnapTUI"]()
        ui.query_one = self.widget
        ui.screen = ui
        ui.call_from_thread = lambda func, *args: func(*args)
        ui.run_worker = Mock()
        ui.log_msg = Mock()
        self.widget("#filter_type").value = "all"
        ui.on_mount()

    def widget(self, key):
        if key not in self.widgets:
            self.widgets[key] = Mock(value="", disabled=False)
        return self.widgets[key]

    def select_first(self):
        self.ui.user_selected(SimpleNamespace(row_key=SimpleNamespace(value="first")))

    def test_rescan_is_one_shot_and_running_target_survives_refresh(self):
        ui = self.ui
        self.select_first()
        ui.action_toggle_scan()
        ui.action_start_download()
        self.assertTrue(ui.downloader.force_full_scan)
        self.assertFalse(self.widget("#force_full_scan").value)
        ui.action_start_download()
        self.env["DownloadManager"].assert_called_once_with(ui.log_msg)
        ui._finish_refresh([CREATORS[1]])
        self.assertEqual(ui.selected_username, "first")
        self.assertTrue(self.widget("#btn_dl").disabled)
        ui.reset_ui()
        self.assertIsNone(ui.selected_username)
        self.assertTrue(self.widget("#btn_dl").disabled)
        ui.user_selected(SimpleNamespace(row_key=SimpleNamespace(value="second")))
        ui.action_start_download()
        self.assertFalse(ui.downloader.force_full_scan)

    def test_reassigned_username_or_filtered_creator_clears_selection(self):
        self.select_first()
        self.ui.action_toggle_scan()
        self.ui._finish_refresh([dict(CREATORS[0], id=999)])
        self.assertIsNone(self.ui.selected_username)
        self.assertFalse(self.widget("#force_full_scan").value)
        self.select_first()
        self.widget("#search_input").value = "second"
        self.ui.update_table()
        self.assertIsNone(self.ui.selected_username)
        self.assertTrue(self.widget("#btn_dl").disabled)

    def test_refresh_error_keeps_creators_and_never_rereads_disk_cache(self):
        self.env["fetch_and_cache_subs"].side_effect = ValueError("fictional data")
        self.ui.refresh_list()
        self.env["load_from_cache"].assert_called_once_with()
        self.assertEqual(self.ui.all_subs, CREATORS)
        self.assertFalse(self.widget("#btn_refresh").disabled)
        self.assertIn("F5", self.ui.log_msg.call_args.args[0])

    def test_stop_and_refresh_shortcuts_do_not_restart_a_running_download(self):
        self.select_first()
        self.ui.action_start_download()
        self.ui.action_refresh_creators()
        self.env["fetch_and_cache_subs"].assert_called_once_with()
        self.ui.action_stop_download()
        self.assertTrue(self.ui.downloader.stop_requested)
        self.assertTrue(self.widget("#btn_stop").disabled)
        self.ui.reset_ui()
        self.widget("#lbl_status").update.assert_called_with("Status: Stopped by user")

    def settings(self):
        screen = self.env["SettingsScreen"]()
        screen.query_one = self.widget
        screen.app = self.ui
        screen.dismiss = Mock()
        self.widget("#thread_workers_count").value = "20"
        self.widget("#catalog_full_scan_days").value = "365"
        self.widget("#download_directory").value = "/new folder"
        return screen

    def test_settings_validate_before_creating_a_folder_or_saving(self):
        for key, value in (("thread_workers_count", "0"), ("thread_workers_count", "21"),
                           ("catalog_full_scan_days", "366"), ("catalog_full_scan_days", "bad")):
            screen = self.settings()
            self.widget("#" + key).value = value
            screen.action_save()
            screen.dismiss.assert_not_called()
        self.env["validate_directory"].assert_not_called()
        self.env["save_config"].assert_not_called()
        self.env["validate_directory"].side_effect = ValueError("Choose a writable folder.")
        screen = self.settings()
        screen.action_save()
        self.env["save_config"].assert_not_called()
        self.widget("#settings_feedback").update.assert_called_with("Choose a writable folder.")

    def test_settings_preserve_unknown_options_and_use_validated_path(self):
        screen = self.settings()
        self.env["validate_directory"].side_effect = lambda value: "/normalized"
        screen.action_save()
        saved = self.env["save_config"].call_args.args[0]["settings"]
        self.assertTrue(saved["other"])
        self.assertEqual(saved["thread_workers_count"], 20)
        self.assertEqual(saved["catalog_full_scan_days"], 365)
        self.assertEqual(saved["download_directory"], "/normalized")
        screen.dismiss.assert_called_once()


@unittest.skipUnless(find_spec("textual"), "Optional headless Textual integration test")
class TextualTests(unittest.IsolatedAsyncioTestCase):
    async def test_terminal_hub_fits_and_reports_missing_packages_before_launch(self):
        with patch.object(sys, "path", [str(SOURCE.parent), *sys.path]):
            import OnlySnapCLI as hub
        probe = patch.object(hub, "tool_status", return_value=[{"name": "FFmpeg", "state": "ready"}])
        self.addCleanup(probe.stop)
        probe.start()
        ui = hub.OnlySnapLauncher()
        ui.notify = Mock()
        async with ui.run_test(size=(80, 24)) as pilot:
            await ui.workers.wait_for_complete()
            await pilot.pause()
            ui.notify.assert_not_called()
            container = ui.query_one("#container")
            self.assertIn(f"v{hub.APP_VERSION}", str(ui.query_one(".title").render()))
            self.assertEqual(container.max_scroll_y, 0)
            self.assertLessEqual(ui.query_one("#btn-exit").region.bottom, 24)
            with patch.object(hub, "find_spec", return_value=None), \
                    patch.object(hub, "has_saved_auth") as auth, \
                    patch.object(hub.subprocess, "run") as process:
                await pilot.click("#btn-patreon")
                await pilot.pause()
                auth.assert_not_called()
                process.assert_not_called()
                self.assertIn("curl_cffi", ui.notify.call_args.args[0])
                self.assertNotIn("Pillow", ui.notify.call_args.args[0])

    async def test_media_tool_warning_points_to_setup_and_does_not_block_platforms(self):
        with patch.object(sys, "path", [str(SOURCE.parent), *sys.path]):
            import OnlySnapCLI as hub
        tools = [{"name": "Tool A", "state": "missing", "installable": True},
                 {"name": "Tool B", "state": "broken", "installable": False},
                 {"name": "Tool C", "state": "ready", "installable": False}]
        for system, hint in (("posix", "option 3"), ("nt", "Tools & setup")):
            ui = hub.OnlySnapLauncher()
            ui.notify = Mock(wraps=ui.notify)
            with self.subTest(system=system), \
                    patch.object(hub, "os", SimpleNamespace(name=system, environ={})), \
                    patch.object(hub, "tool_status", return_value=tools) as check, \
                    patch.object(hub, "missing_requirements", return_value=[]), \
                    patch.object(hub, "has_saved_auth", return_value=True) as auth, \
                    patch.object(ui, "suspend", return_value=nullcontext()), \
                    patch.object(hub.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run:
                async with ui.run_test(size=(80, 24)) as pilot:
                    await ui.workers.wait_for_complete()
                    await pilot.pause()
                    check.assert_called_once_with()
                    auth.assert_not_called()
                    run.assert_not_called()
                    ui.notify.assert_called_once()
                    self.assertEqual(ui.notify.call_args.kwargs["severity"], "warning")
                    message = ui.notify.call_args.args[0]
                    self.assertIn(hint, message)
                    self.assertIn("Tool A is missing", message)
                    self.assertIn("Tool B is not working", message)
                    self.assertIn("Install Tool B manually", message)
                    self.assertNotIn("Tool C", message)
                    await pilot.click("#btn-onlyfans")
                    await pilot.pause()
                    run.assert_called_once()
                    self.assertEqual(Path(run.call_args.args[0][1]), SOURCE)

    async def test_patreon_controls_fit_at_80_columns(self):
        source = SOURCE.with_name("Patreon.py")
        tree = ast.parse(source.read_text(encoding="utf-8"))
        imports = [n for n in tree.body if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("textual")]
        # Render the layout only. Exclude all refresh and startup handlers.
        layout = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "PatreonTUI")
        layout.body = [n for n in layout.body if isinstance(n, ast.Assign) or getattr(n, "name", "") == "compose"]
        env = {}
        exec(compile(ast.Module(body=imports + [layout], type_ignores=[]), str(source), "exec"), env)
        ui = env["PatreonTUI"]()
        async with ui.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            for selector in ("#users_table", "#btn_refresh", "#btn_dl", "#btn_stop", "#log_console"):
                rect = ui.query_one(selector).region
                self.assertGreater(rect.width * rect.height, 0, selector)
                self.assertLessEqual(rect.right, 80, selector)
                self.assertLessEqual(rect.bottom, 23, selector)

    async def test_compact_terminal_and_shortcuts(self):
        env = screens(real=True)
        ui = env["OnlySnapTUI"]()
        async with ui.run_test(size=(80, 24)) as pilot:
            await ui.workers.wait_for_complete()
            await pilot.pause()
            for selector in ("#users_table", "#btn_settings", "#btn_telegram", "#force_full_scan",
                             "#btn_dl", "#btn_stop", "#log_console"):
                rect = ui.query_one(selector).region
                self.assertGreater(rect.width * rect.height, 0, selector)
                self.assertLessEqual(rect.right, 80, selector)
                self.assertLessEqual(rect.bottom, 23, selector)
            ui.query_one("#users_table").focus()
            await pilot.press("enter", "f6")
            self.assertTrue(ui.query_one("#force_full_scan").value)
            await pilot.press("f2", "f8")
            self.assertIsInstance(ui.screen, env["SettingsScreen"])
            env["DownloadManager"].assert_not_called()
            ui.screen.query_one("#catalog_full_scan_days").value = "14"
            await pilot.press("f2")
            self.assertEqual(env["save_config"].call_args.args[0]["settings"]["catalog_full_scan_days"], 14)
            await pilot.press("f2", "escape", "f5")
            await ui.workers.wait_for_complete()
            self.assertEqual(env["fetch_and_cache_subs"].call_count, 2)
            env["save_config"].assert_called_once()
            self.assertTrue(ui.query_one("#force_full_scan").value)

            calls = []
            release = threading.Event()

            class Manager:
                stop_requested = False

                def __init__(self, log):
                    self.log = log

                def run_mass_download(self, name, progress):
                    calls.append((name, self.force_full_scan))
                    self.log("[Catalog] Test scan")
                    progress(1, 2, "Checking")
                    release.wait(5)

            env["DownloadManager"] = Manager
            try:
                await pilot.press("f8")
                self.assertFalse(ui.query_one("#force_full_scan").value)
                self.assertTrue(ui.query_one("#btn_dl").disabled)
                await pilot.press("f9")
                self.assertTrue(ui.downloader.stop_requested)
            finally:
                release.set()
            await ui.workers.wait_for_complete()
            self.assertIn("[Catalog] Test scan", " ".join(ui.query_one("#log_console").lines))
            await pilot.press("f8")
            await ui.workers.wait_for_complete()
            self.assertEqual(calls, [("first", True), ("first", False)])


if __name__ == "__main__":
    unittest.main()
