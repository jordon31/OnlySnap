"""Run the POSIX launcher in a disposable project with a fake Python and HOME."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "!RUN_LINUX-MAC.sh"
BASH = shutil.which("bash")
if os.name == "nt":
    # Avoid invoking a WSL shim or touching a real Linux distribution.
    git = shutil.which("git")
    candidate = Path(git).parents[1] / "bin" / "bash.exe" if git else None
    BASH = str(candidate) if candidate and candidate.is_file() else None


FAKE_PYTHON = r"""#!/usr/bin/env bash
set -eu
kind=${0##*/}
if [ "$1" = -c ]; then exit 0; fi
printf '%s|%s' "$kind" "$ONLYSNAP_AUTH_MODE" >> "$HOME/calls"
printf '|%s' "$@" >> "$HOME/calls"
printf '\n' >> "$HOME/calls"
if [ "$1" = -m ] && [ "$2" = venv ]; then
    [ "${FAIL_VENV:-0}" = 0 ] || exit 1
    mkdir -p "$3/bin"
    cp "$0" "$3/bin/python"
    chmod +x "$3/bin/python"
elif [ "$1" = -m ] && [ "$2" = pip ]; then
    [ "$kind" = python ] || exit 90
    if [ "$3" = install ]; then
        [ "${PIP_REQUIRE_VIRTUALENV:-}" = 1 ] && [ -f "$5" ] || exit 91
        exit "${FAIL_INSTALL:-0}"
    fi
    exit "${FAIL_PIP:-0}"
else
    exit "${APP_STATUS:-0}"
fi
"""


class ShellSourceTests(unittest.TestCase):
    def test_bash_source_uses_unix_line_endings(self):
        source = SCRIPT.read_bytes()
        self.assertTrue(source.startswith(b"#!/usr/bin/env bash\n"))
        self.assertNotIn(b"\r", source)


@unittest.skipUnless(BASH, "Bash is unavailable")
class ShellLauncherTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.home = self.root / "Test Home"
        self.home.mkdir()
        self.project = self.root / "Test user's ! project"
        (self.project / "Site").mkdir(parents=True)
        (self.project / "Site" / "requirements.txt").touch()
        self.script = self.project / SCRIPT.name
        shutil.copyfile(SCRIPT, self.script)
        self.bin = self.home / ".onlysnap" / "bin"
        self.python = self.root / "bin" / "python3"
        self.python.parent.mkdir()
        self.python.write_text(FAKE_PYTHON, encoding="utf-8", newline="\n")
        self.python.chmod(0o755)

    def launch(self, *args, menu="", target=None, shell="bash", **flags):
        # All paths passed to Bash are relative so Git Bash uses its own path format.
        setup = """
            export HOME="$PWD/Test Home" PATH="$PWD/bin:/usr/bin:/bin" SHELL="/bin/$1"
            shift
            [ "$(command -v python3)" = "$PWD/bin/python3" ] || exit 92
            exec bash --noprofile --norc "$@"
        """
        env = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR", "TMP", "TEMP")
               if key in os.environ}
        script = (target or self.script).relative_to(self.root).as_posix()
        # Send LF, even when Python runs on Windows and Bash runs under MSYS.
        result = subprocess.run(
            [BASH, "--noprofile", "--norc", "-c", setup, "test", shell, script, *args],
            cwd=self.root, env={**env, **flags}, input=menu.encode(), capture_output=True, timeout=15,
        )
        result.stdout = result.stdout.decode()
        result.stderr = result.stderr.decode()
        return result

    @property
    def calls(self):
        path = self.home / "calls"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def test_install_creates_environment_once_and_uses_it_immediately(self):
        result = self.launch(menu="2\n\n2\n\n1\n\n0\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("Requirements are ready"), 2, result.stderr)
        self.assertEqual(sum("|-m|venv|" in line for line in self.calls), 1)
        installs = [line for line in self.calls if "|pip|install|" in line]
        self.assertEqual(len(installs), 2)
        self.assertTrue(all(line.startswith("python|manual|") for line in installs))
        self.assertRegex(self.calls[-1], r"^python\|manual\|.*/OnlySnap\.py\|--cli$")

    def test_registered_commands_pick_up_later_environment_and_forward_arguments(self):
        result = self.launch(menu="4\n\n4\n\n2\n\n0\n", shell="zsh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.home / ".zshrc").read_text().count(".onlysnap/bin"), 1)
        result = self.launch("--web", "--no-browser", "--port", "0",
                             target=self.bin / "onlysnap", APP_STATUS="7")
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertRegex(self.calls[-1], r"^python\|manual\|.*/OnlySnap\.py\|--web\|--no-browser\|--port\|0$")
        for name in ("OnlyFans", "Patreon"):
            result = self.launch("one argument", target=self.bin / name.lower())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(self.calls[-1].endswith(f"/Site/{name}.py|one argument"))

    def test_broken_environment_is_never_overwritten_or_used_for_global_install(self):
        stale = self.project / ".venv" / "bin" / "python"
        stale.parent.mkdir(parents=True)
        stale.write_bytes(b"#!/usr/bin/env bash\nexit 1\n")
        stale.chmod(0o755)
        result = self.launch(menu="2\n\n1\n\n0\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Unusable environment", result.stderr)
        self.assertEqual(stale.read_bytes(), b"#!/usr/bin/env bash\nexit 1\n")
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(self.calls[0].startswith("python3|manual|"))

    def test_version_for_each_shortcut_uses_the_launcher_without_opening_a_platform(self):
        for name in ("onlysnap", "onlyfans", "patreon"):
            result = self.launch("--run-" + name, "--version")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(self.calls[-1].endswith("/OnlySnap.py|--version"))

    def test_previous_run_sh_forwards_flags_and_exit_status(self):
        wrapper = self.project / "run.sh"
        shutil.copyfile(SCRIPT.with_name("run.sh"), wrapper)
        result = self.launch("--web", "--no-browser", "--port", "0", target=wrapper, APP_STATUS="7")
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertTrue(self.calls[-1].endswith("/OnlySnap.py|--web|--no-browser|--port|0"))
        result = self.launch("--version", target=wrapper)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.calls[-1].endswith("/OnlySnap.py|--version"))

    def test_setup_errors_have_clear_diagnostics_and_never_report_success(self):
        for flag, error in (("FAIL_VENV", "python3-venv"), ("FAIL_PIP", "Missing pip"),
                            ("FAIL_INSTALL", "Installation failed")):
            with self.subTest(flag=flag):
                result = self.launch(menu="2\n\n0\n", **{flag: "1"})
                self.assertIn(error, result.stderr)
                self.assertNotIn("Requirements are ready", result.stdout)
                self.assertFalse(any("python3|manual|-m|pip" in line for line in self.calls))

    def test_registration_failure_does_not_claim_success(self):
        (self.home / ".zshrc").mkdir()
        result = self.launch(menu="4\n\n0\n", shell="zsh")
        self.assertIn("Cannot update", result.stderr)
        self.assertNotIn("Commands created", result.stdout)

    def test_bash_and_fish_startup_files_are_updated_only_once(self):
        bash_file = ".bash_profile" if sys.platform == "darwin" else ".bashrc"
        for shell, path, command in (("bash", bash_file, "export PATH="),
                                     ("fish", ".config/fish/config.fish", "fish_add_path")):
            with self.subTest(shell=shell):
                result = self.launch(menu="4\n\n4\n\n0\n", shell=shell)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((self.home / path).read_text().count(command), 1)


if __name__ == "__main__":
    unittest.main()
