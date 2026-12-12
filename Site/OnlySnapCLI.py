"""The original terminal hub, kept for Linux, macOS and SSH sessions."""

import asyncio
from importlib.util import find_spec
import os
import subprocess
import sys
from pathlib import Path

from textual import on
from textual.app import App, ComposeResult
from textual.containers import Container
from textual.widgets import Button, Label
from OnlySnapServices import APP_VERSION, ServiceError, auth_status, tool_status

SITE_DIR = Path(__file__).resolve().parent


def has_saved_auth(platform):
    """Check required fields locally; this does not validate a live session."""
    return bool(auth_status(platform.lower()).get("configured"))


def missing_requirements(platform):
    """Check only the modules imported by the selected terminal app."""
    required = {"colorama": "colorama"}
    if platform == "Patreon":
        required["curl_cffi"] = "curl_cffi"
    else:
        required.update({"PIL": "Pillow", "pywidevine": "pywidevine"})
        if sys.platform != "darwin" or find_spec("curl_cffi") is None:
            required["requests"] = "requests"
    return [package for module, package in required.items() if find_spec(module) is None]


class OnlySnapLauncher(App):
    CSS = """
    Screen { layout: vertical; align: center middle; background: #14232c; color: #e1edf2; }
    #container { width: 66; max-width: 95%; height: auto; max-height: 100%; overflow-y: auto; padding: 0 2; border: round #369dc3; background: #1c303c; }
    .title { text-style: bold; color: #b6eaff; content-align: center middle; width: 100%; }
    .desc { color: #acc1ce; margin-bottom: 1; content-align: center middle; width: 100%; }
    Button { width: 100%; margin: 0; }
    #btn-onlyfans { background: #087da6; color: white; }
    #btn-patreon { background: #ba6654; color: white; }
    #auth-onlyfans, #btn-exit { margin-top: 1; }
    """

    def compose(self) -> ComposeResult:
        with Container(id="container"):
            yield Label(f"ONLYSNAP / TERMINAL  v{APP_VERSION}", classes="title")
            yield Label("Choose your platform. Authentication uses manual paste.", classes="desc")
            yield Button("OnlyFans", id="btn-onlyfans")
            yield Button("Patreon", id="btn-patreon")
            yield Button("Refresh OnlyFans session", id="auth-onlyfans")
            yield Button("Refresh Patreon session", id="auth-patreon")
            yield Button("Exit", id="btn-exit")

    def on_mount(self) -> None:
        # Media tool checks can take a few seconds. Keep both platforms available.
        self.run_worker(self._check_media_tools(), exit_on_error=False)

    async def _check_media_tools(self) -> None:
        hint = ("Open Tools & setup in the web dashboard." if os.name == "nt"
                else "Use option 3 in the shell launcher to check and install supported tools.")
        try:
            tools = await asyncio.to_thread(tool_status)
        except (OSError, ServiceError, subprocess.SubprocessError):
            message = "Could not check media tools."
        else:
            issues = [item for item in tools if item["state"] != "ready"]
            if not issues:
                return
            lines = [f"{item['name']} is {'missing' if item['state'] == 'missing' else 'not working'}."
                     for item in issues]
            manual = [item["name"] for item in issues if not item["installable"]]
            if manual:
                lines.append(f"Install {', '.join(manual)} manually on this system.")
            message = "\n".join(lines)
        self.notify(f"{message}\n{hint}", title="Media tools", severity="warning", timeout=12)

    @on(Button.Pressed)
    def handle_button(self, event: Button.Pressed) -> None:
        button_id = event.button.id or ""
        if button_id == "btn-exit":
            self.exit()
            return
        platform = "OnlyFans" if button_id.endswith("onlyfans") else "Patreon"
        auth_only = button_id.startswith("auth-")
        if not auth_only and (missing := missing_requirements(platform)):
            hint = ("Choose Install requirements (2) in the shell launcher."
                    if os.name != "nt" else "Install requirements from Tools & setup.")
            self.notify(f"Missing {', '.join(missing)}. {hint}", title=platform,
                        severity="error", timeout=10)
            return
        env = os.environ.copy()
        env["ONLYSNAP_AUTH_MODE"] = "manual"
        with self.suspend():
            try:
                if auth_only or not has_saved_auth(platform):
                    print(f"\n{platform}: paste the request headers copied from your browser.")
                    cookie_script = SITE_DIR / f"cookie-{platform.lower()}.py"
                    result = subprocess.run([sys.executable, str(cookie_script), "--manual"], cwd=SITE_DIR, env=env)
                    if result.returncode != 0 or not has_saved_auth(platform):
                        input("\nSession setup was not completed. Press Enter to return...")
                        return
                if auth_only:
                    input("\nSession saved. Press Enter to return...")
                    return
                result = subprocess.run([sys.executable, str(SITE_DIR / f"{platform}.py")], cwd=SITE_DIR, env=env)
                if result.returncode:
                    input(f"\n{platform} exited with code {result.returncode}. Press Enter to return...")
            except (OSError, KeyboardInterrupt) as exc:
                print(f"\nLaunch stopped: {exc}")
                input("Press Enter to return...")


def main():
    os.environ["ONLYSNAP_AUTH_MODE"] = "manual"
    OnlySnapLauncher().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
