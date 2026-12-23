#!/usr/bin/env python3
"""OnlySnap entry point: browser on Windows, terminal on servers."""

import argparse
import os
import shlex
import sys
from pathlib import Path

CURRENT_VERSION = "1.1.1"


def _port(value):
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("port must be a number") from exc
    if not 0 <= number <= 65535:
        raise argparse.ArgumentTypeError("port must be between 0 and 65535 (0 chooses a free port)")
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description="OnlySnap local dashboard and terminal launcher")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--web", action="store_true", help="open the local browser dashboard")
    mode.add_argument("--cli", action="store_true", help="use the terminal interface with manual cookie pasting")
    parser.add_argument("--no-browser", action="store_true", help="start the web dashboard without opening a browser")
    parser.add_argument("--port", type=_port, default=None, help="local web port (default: 8765; 0: choose a free port)")
    parser.add_argument("--version", action="version", version=f"OnlySnap {CURRENT_VERSION}")
    args = parser.parse_args(argv)

    if sys.version_info < (3, 10):
        parser.error("Python 3.10 or newer is required")
    use_web = args.web or (not args.cli and os.name == "nt")
    if not use_web and (args.no_browser or args.port is not None):
        parser.error("--no-browser and --port require web mode; add --web")

    # The web server starts without third-party dependencies, so first-time
    # users can install download and browser requirements from its Tools page.
    root = Path(__file__).resolve().parent
    site_dir = str(root / "Site")
    if site_dir not in sys.path:
        sys.path.insert(0, site_dir)
    if use_web:
        from OnlySnapWeb import main as run_web
        return run_web(port=8765 if args.port is None else args.port, open_browser=not args.no_browser)

    os.environ["ONLYSNAP_AUTH_MODE"] = "manual"
    try:
        from OnlySnapCLI import main as run_cli
    except ModuleNotFoundError as exc:
        print(f"Terminal dependency missing: {exc.name}", file=sys.stderr)
        if os.name == "nt":
            print(f'Install requirements with "{sys.executable}" -m pip install -r "{root / "Site" / "requirements.txt"}"',
                  file=sys.stderr)
        else:
            command = shlex.join(["bash", str(root / "!RUN_LINUX-MAC.sh")])
            print(f"Run {command} and choose 2 to install requirements in .venv, then 1 to start.",
                  file=sys.stderr)
        return 1
    return run_cli()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nOnlySnap stopped.")
        raise SystemExit(0)
