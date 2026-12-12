"""Launcher checks use fake targets and never open a browser or user session."""

import ast
import contextlib
import importlib.util
import io
import logging
from pathlib import Path
import re
import shlex
import sys
import types
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("onlysnap_launcher_test", ROOT / "OnlySnap.py")
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.web = types.ModuleType("OnlySnapWeb")
        self.web.main = Mock(return_value=0)
        self.cli = types.ModuleType("OnlySnapCLI")
        self.cli.main = Mock(return_value=0)

    def launch(self, args, system):
        fake_os = types.SimpleNamespace(name=system, environ={})
        with patch.object(launcher, "os", fake_os), patch.dict(sys.modules, {"OnlySnapWeb": self.web, "OnlySnapCLI": self.cli}):
            result = launcher.main(args)
        return result, fake_os.environ

    def test_windows_defaults_to_browser(self):
        result, _ = self.launch([], "nt")
        self.assertEqual(result, 0)
        self.web.main.assert_called_once_with(port=8765, open_browser=True)
        self.cli.main.assert_not_called()

    def test_version_works_without_starting_either_interface(self):
        for flags in ([], ["--cli"], ["--web"]):
            output = io.StringIO()
            with self.subTest(flags=flags), contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as ex:
                self.launch([*flags, "--version"], "posix")
            self.assertEqual(ex.exception.code, 0)
            self.assertEqual(output.getvalue().strip(), f"OnlySnap {launcher.CURRENT_VERSION}")
        self.web.main.assert_not_called()
        self.cli.main.assert_not_called()

    def test_legacy_update_checker_and_dashboard_see_the_same_version(self):
        # 1.0.7 reads this literal from main/OnlySnap.py before showing its notice.
        source = (ROOT / "OnlySnap.py").read_text(encoding="utf-8")
        found = re.search(r"""CURRENT_VERSION\s*=\s*['"]([^'"]+)['"]""", source)
        self.assertIsNotNone(found)
        self.assertEqual(found.group(1), launcher.CURRENT_VERSION)
        self.assertRegex(launcher.CURRENT_VERSION, r"^[0-9]+\.[0-9]+\.[0-9]+$")
        html = (ROOT / "Site" / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn(f'<span id="version">{launcher.CURRENT_VERSION}</span>', html)

    def test_local_debug_is_off_and_imports_leave_logging_to_the_worker(self):
        # Isolate the actual log settings without starting a downloader or opening user files.
        for platform in ("OnlyFans", "Patreon"):
            path = ROOT / "Site" / (platform + ".py")
            tree = ast.parse(path.read_text(encoding="utf-8"))
            flags = [node for node in tree.body if isinstance(node, ast.Assign)
                     and getattr(node.targets[0], "id", None) in {"DEBUG_MODE", "ENABLE_LOG_FILE"}]
            config = [node for node in tree.body if any(
                isinstance(call, ast.Call) and getattr(call.func, "attr", None) == "basicConfig"
                for call in ast.walk(node))]
            code = compile(ast.Module(body=flags + config, type_ignores=[]), str(path), "exec")
            for entrypoint in ("__main__", platform):
                with self.subTest(platform=platform, entrypoint=entrypoint):
                    logger = Mock(INFO=logging.INFO, DEBUG=logging.DEBUG)
                    env = {"__name__": entrypoint, "logging": logger, "APP_LOG_FILE": "unused.log"}
                    exec(code, env)
                    self.assertIs(env["DEBUG_MODE"], False)
                    if platform == "Patreon":
                        self.assertIs(env["ENABLE_LOG_FILE"], False)
                    if platform == "OnlyFans" and entrypoint == "__main__":
                        self.assertGreater(logger.basicConfig.call_args.kwargs["level"], logging.DEBUG)
                    else:
                        logger.basicConfig.assert_not_called()
                        logger.FileHandler.assert_not_called()

    def test_linux_defaults_to_manual_terminal(self):
        result, env = self.launch([], "posix")
        self.assertEqual(result, 0)
        self.cli.main.assert_called_once_with()
        self.web.main.assert_not_called()
        self.assertEqual(env["ONLYSNAP_AUTH_MODE"], "manual")

    def test_windows_can_explicitly_use_manual_terminal(self):
        _, env = self.launch(["--cli"], "nt")
        self.cli.main.assert_called_once_with()
        self.assertEqual(env["ONLYSNAP_AUTH_MODE"], "manual")

    def test_linux_can_explicitly_start_web_without_browser(self):
        self.launch(["--web", "--no-browser", "--port", "0"], "posix")
        self.web.main.assert_called_once_with(port=0, open_browser=False)

    def test_missing_dependency_shows_a_command_for_the_current_project(self):
        project = ROOT / "Test user's folder"
        for system in ("posix", "nt"):
            error = io.StringIO()
            fake_os = types.SimpleNamespace(name=system, environ={})
            with self.subTest(system=system), patch.object(launcher, "os", fake_os), \
                    patch.object(launcher, "__file__", str(project / "OnlySnap.py")), \
                    patch.object(sys, "path", sys.path.copy()), \
                    patch.dict(sys.modules, {"OnlySnapCLI": None}), contextlib.redirect_stderr(error):
                self.assertEqual(launcher.main(["--cli"]), 1)
                if system == "posix":
                    self.assertIn(shlex.join(["bash", str(project / "!RUN_LINUX-MAC.sh")]), error.getvalue())
                    self.assertIn(".venv", error.getvalue())
                else:
                    self.assertIn(f'"{sys.executable}" -m pip', error.getvalue())
                    self.assertIn(str(project / "Site" / "requirements.txt"), error.getvalue())

    def test_browser_automation_is_only_required_on_windows(self):
        packages = (ROOT / "Site" / "requirements.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual([line for line in packages if line.startswith("playwright")],
                         ['playwright; sys_platform == "win32"'])

    def test_rejects_invalid_or_conflicting_arguments(self):
        cases = (["--port", "70000"], ["--port", "-1"], ["--port", "abc"], ["--web", "--cli"], ["--cli", "--no-browser"], ["--cli", "--port", "8765"])
        for args in cases:
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                self.launch(args, "nt")
            self.assertEqual(error.exception.code, 2)
        self.web.main.assert_not_called()
        self.cli.main.assert_not_called()

    def test_no_browser_alone_does_not_change_linux_default(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            self.launch(["--no-browser"], "posix")
        self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
