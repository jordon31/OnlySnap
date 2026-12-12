#!/usr/bin/env python3
"""Session helper. Linux/server use terminal paste; desktop can opt into a browser."""
from OnlySnapServices import (
    ServiceError, _auth_path, _load_json, _manual_only, capture_browser_auth,
    cookie_cli, manual_auth_cli, parse_cookies, parse_headers,
    save_auth as _save_auth,
)

PLATFORM = 'patreon'


def parse_smart(raw_text):
    return parse_headers(PLATFORM, raw_text)


def auto_scrape():
    try:
        if _manual_only():
            manual_auth_cli(PLATFORM)
        else:
            capture_browser_auth(PLATFORM, callback=lambda event: print(event["message"]))
        return _load_json(_auth_path(PLATFORM))
    except (ServiceError, EOFError, KeyboardInterrupt) as error:
        print(str(error) or "Session setup cancelled.")
        return None


def clipboard_scrape():
    """Compatibility name: paste directly, without a display or clipboard access."""
    try:
        manual_auth_cli(PLATFORM)
        return _load_json(_auth_path(PLATFORM))
    except (ServiceError, EOFError, KeyboardInterrupt) as error:
        print(str(error) or "Session setup cancelled.")
        return None


def save_auth(user_agent, cookie_str, csrf_signature=""):
    try:
        _save_auth(PLATFORM, {"user-agent": user_agent, "cookie": cookie_str,
                              "x-csrf-signature": csrf_signature})
        return True
    except ServiceError as error:
        print(str(error))
        return False


def main():
    return cookie_cli(PLATFORM)


if __name__ == "__main__":
    raise SystemExit(main())
