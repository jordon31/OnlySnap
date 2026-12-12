"""Disposable, offline UI fixture using the production HTTP server and assets.

Run ``python tests/ui_fixture.py --port 8766`` and open the printed local URL.
All settings and session files are confined to a TemporaryDirectory. Creators,
downloads, Free Trials, profile images, folder selection, tool installation and browser
login are simulated. No login browser is opened. The fixture
stops automatically after 30 minutes, or when interrupted.
"""

from __future__ import annotations

import argparse
import base64
from contextlib import ExitStack
import copy
from pathlib import Path
import struct
import sys
import tempfile
import threading
import time
from unittest.mock import patch
import zlib

sys.dont_write_bytecode = True
PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "Site"))
import OnlySnapWeb as web
import OnlySnapAvatars as avatars


CREATORS = {
    "onlyfans": [
        {"id": "fixture-of-1", "username": "lumen_studio", "name": "Lumen Studio", "type": "Paid", "tierKey": "paid", "totalPosts": 24, "avatar": "https://cdn2.onlyfans.com/fixture/lumen.png"},
        {"id": "fixture-of-2", "username": "northline_journal", "name": "Northline Journal", "type": "Free", "tierKey": "free", "totalPosts": 12, "avatar": "https://cdn2.onlyfans.com/fixture/northline.png"},
        {"id": "fixture-of-3", "username": "paper_moon_lab", "name": "Paper Moon Lab", "type": "Trial", "tierKey": "trial", "totalPosts": 8, "avatar": ""},
    ],
    "patreon": [
        {"id": "fixture-pt-1", "username": "smallhours_press", "name": "Small Hours Press", "type": "Paid", "tierKey": "paid", "totalPosts": 18, "avatar": "https://c10.patreonusercontent.com/fixture/smallhours.png"},
        {"id": "fixture-pt-2", "username": "moss_and_ink", "name": "Moss & Ink", "type": "Free", "tierKey": "free", "totalPosts": 9, "avatar": "https://c10.patreonusercontent.com/fixture/moss.png"},
        {"id": "fixture-pt-3", "username": "quiet_orbit", "name": "Quiet Orbit", "type": "Trial", "tierKey": "trial", "totalPosts": 6, "avatar": ""},
    ],
}


def fictional_avatar(base, accent):
    """Generate a small raster test illustration, with no external asset access."""
    size = 64
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            head = (x - 32) ** 2 + (y - 24) ** 2 < 11 ** 2
            shoulders = ((x - 32) / 24) ** 2 + ((y - 65) / 28) ** 2 < 1
            row.extend(accent if head or shoulders else base)
        rows.append(bytes(row))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b"")


AVATARS = {
    "fixture-of-1": fictional_avatar((35, 91, 111), (172, 216, 225)),
    "fixture-of-2": fictional_avatar((119, 83, 55), (246, 206, 149)),
    "fixture-pt-1": fictional_avatar((85, 63, 111), (208, 185, 229)),
    "fixture-pt-2": fictional_avatar((60, 97, 67), (184, 216, 166)),
}

TRIAL_CREATORS = (
    ("solstice_studio", "Solstice Studio", "valid", 7),
    ("cedar_notes", "Cedar Notes", "invalid", 0),
    ("violet_atlas", "Violet Atlas", "verification", 0),
    ("studio_cinder", "Studio Cinder", "unknown", 0),
    ("summer_archive", "Summer Archive", "valid", 14),
    ("inkstone_press", "Inkstone Press", "valid", 3),
)


def fixture_avatar(service, platform, creator):
    known = next((item for item in CREATORS.get(platform, []) if item["id"] == creator.get("id")), None)
    if not known or known["id"] not in AVATARS:
        raise avatars.AvatarError("The fictional creator has no profile picture.")
    return AVATARS[known["id"]], "image/png"


def blocked(*args, **kwargs):
    raise web.services.ServiceError("UI fixture: real browser, network and process operations are disabled.")


def dependencies():
    return {"ready": True, "items": [{"id": name, "name": name, "installed": True, "optional": name == "playwright"} for name in web.DEPENDENCIES]}


def browsers():
    items = [{"id": "edge", "name": "Microsoft Edge", "available": True, "path": None},
             {"id": "chrome", "name": "Google Chrome", "available": True, "path": None}]
    return {"supported": ["chrome", "edge", "brave"], "available": items, "items": items,
            "playwright_installed": True, "autoLoginAvailable": True,
            "message": "UI fixture: browser login simulates a three-second wait and saves only a fictional session. No browser opens."}


class FixtureState(web.AppState):
    def __init__(self, creators_scenario="ready"):
        super().__init__()
        self.fixture_creators_scenario = creators_scenario
        self.fixture_reconnected = False
        self.fixture_trial_file = web.SITE / "fixture-trial-links.txt"
        self.fixture_trial_groups = []
        self.fixture_trial_checks = {}
        for index, (username, name, outcome, days) in enumerate(TRIAL_CREATORS):
            codes = [f"fixture-{username}-1"]
            if index == 0:
                codes.append(f"fixture-{username}-2")
            self.fixture_trial_groups.append({
                "key": username, "username": username, "name": name,
                "userId": str(900001 + index), "hasAvatar": index != 5,
                "avatarVersion": "fixture-1", "profileComplete": False,
                "trials": [{"code": code, "days": 0, "checked": False} for code in codes],
                "_outcome": outcome, "_days": days,
            })
        self._save_fixture_trials()

    def _save_fixture_trials(self):
        self.fixture_trial_file.parent.mkdir(parents=True, exist_ok=True)
        urls = [f"https://onlyfans.com/{group['username']}/c{trial['code']}"
                for group in self.fixture_trial_groups for trial in group["trials"]]
        self.fixture_trial_file.write_text("\n".join(urls) + ("\n" if urls else ""), encoding="utf-8")

    def _fixture_trial_stats(self):
        count = sum(len(group["trials"]) for group in self.fixture_trial_groups)
        return {"totalTxtLinks": count, "visibleLinks": count,
                "creatorCount": len(self.fixture_trial_groups), "hiddenSubscribedLinks": 0}

    def _remove_fixture_trial(self, group, code):
        group["trials"] = [trial for trial in group["trials"] if trial["code"] != code]
        self.fixture_trial_groups = [item for item in self.fixture_trial_groups if item["trials"]]
        self._save_fixture_trials()

    def trials_request(self, action, body):
        """Exercise the real HTTP/UI contracts without creating a trials worker."""
        with self.lock:
            if action == "catalog":
                needle = str(body.get("search", "")).strip().lower()
                groups = [group for group in self.fixture_trial_groups
                          if not needle or any(needle in group[key].lower() for key in ("username", "name", "userId"))]
                pages = max(1, (len(groups) + 23) // 24)
                try:
                    page = min(pages, max(1, int(body.get("page", 1))))
                except (TypeError, ValueError):
                    page = 1
                public = []
                for group in groups[(page - 1) * 24:page * 24]:
                    item = copy.deepcopy({key: value for key, value in group.items() if not key.startswith("_")})
                    known = [trial["days"] for trial in item["trials"] if trial["days"] > 0]
                    item.update(trialCount=len(item["trials"]), knownDays=max(known, default=0),
                                knownDurations=len(known), allDurationsKnown=len(known) == len(item["trials"]))
                    public.append(item)
                return 200, {"groups": public, "page": page, "pageCount": pages,
                             "filteredCreators": len(groups), "sourcePath": str(self.fixture_trial_file),
                             **self._fixture_trial_stats()}
            if action == "reload":
                self.fixture_trial_checks.clear()
                return 200, {"ok": True, **self._fixture_trial_stats()}
            if action == "avatar":
                index = next((index for index, item in enumerate(TRIAL_CREATORS) if item[0] == body.get("username")), None)
                if index is None or index == 5:
                    return 404, {"ok": False, "message": "No fictional avatar"}
                content = list(AVATARS.values())[index % len(AVATARS)]
                return 200, {"mime": "image/png", "image": base64.b64encode(content).decode("ascii")}
            if action in {"profiles", "check", "claim"} and not self.auth_status("onlyfans").get("configured"):
                raise web.APIError("Connect your OnlyFans account before checking or subscribing to trials.", 409, "auth_required")
            if action == "profiles":
                names = body.get("usernames", [])[:24]
                pending = [group for group in self.fixture_trial_groups if group["username"] in names and not group["profileComplete"]]
                for group in pending:
                    group["profileComplete"] = True
                return 200, {"ok": True, "updated": len(pending), **self._fixture_trial_stats()}
            if action not in {"check", "claim"}:
                raise web.APIError("Unsupported UI fixture trial action.", 404, "not_found")
            code = body.get("code", "")
            if action == "claim" and self.fixture_trial_checks.pop(code, 0) <= time.monotonic():
                return 409, {"ok": False, "error": "trial_check_required", "message": "Check this trial again before subscribing."}
            if action == "check":
                self.fixture_trial_checks.pop(code, None)
            group = next((group for group in self.fixture_trial_groups if any(trial["code"] == code for trial in group["trials"])), None)
            if group is None:
                return 404, {"ok": False, "message": "Trial not found"}
            outcome = group["_outcome"]
            if outcome == "invalid":
                self._remove_fixture_trial(group, code)
                return 410, {"ok": False, "invalid": True, "message": "UI FIXTURE: invalid trial removed from the disposable TXT and catalog.", "stats": self._fixture_trial_stats()}
            if outcome in {"verification", "unknown"}:
                message = "UI FIXTURE: OnlyFans requested Yoti age verification. Trial kept in TXT." if outcome == "verification" else "UI FIXTURE: unrecognized HTTP 400. Trial kept in TXT."
                return (428 if outcome == "verification" else 422), {"ok": False, "inconclusive": True, "category": outcome, "kept": True, "message": message, "stats": self._fixture_trial_stats()}
            if action == "check":
                trial = next(trial for trial in group["trials"] if trial["code"] == code)
                trial.update(days=group["_days"], checked=True)
                self.fixture_trial_checks[code] = time.monotonic() + 300
                return 200, {"ok": True, "trial": {"code": code, "days": group["_days"], "username": group["username"], "name": group["name"], "userId": group["userId"]}, "stats": self._fixture_trial_stats()}
            self._remove_fixture_trial(group, code)
            return 200, {"ok": True, "message": "UI FIXTURE: subscription simulated; no account action occurred.", "stats": self._fixture_trial_stats()}

    def snapshot(self):
        result = super().snapshot()
        result["app"].update(name="OnlySnap UI fixture", version="fixture", fixture=True,
                             creatorsScenario=self.fixture_creators_scenario)
        return result

    def run_worker(self, payload, event, job=None, timeout=None):
        if payload["action"] == "auth" and job is not None:
            self.append_log(job, "UI FIXTURE: simulating browser login. No browser, cookie capture or platform request is used.")
            if payload.get("switchAccount"):
                self.append_log(job, "UI FIXTURE: simulating a switch to another fictional account.")
            with self.lock:
                job.update(message="Simulating browser login; no browser will open…")
            if event.wait(3):
                self.append_log(job, "UI FIXTURE: simulated browser login cancelled. The previous fictional session is kept.")
                return {"status": "cancelled"}
            with self.lock:
                if event.is_set():
                    return {"status": "cancelled"}
                headers = {"user-agent": "OnlySnap UI Fixture"}
                if payload["platform"] == "onlyfans":
                    headers.update({"user-id": "789012" if payload.get("switchAccount") else "123456", "x-bc": "fictional-fixture-value", "sess": "fictional-reconnected-session-for-ui-test"})
                else:
                    headers["cookie"] = "session_id=fictional-reconnected-session-for-ui-test"
                web.services.save_auth(payload["platform"], headers, method="auto")
            self.append_log(job, "UI FIXTURE: fictional browser session saved to disposable test data.")
            return {"status": "completed"}
        if payload["action"] == "creators":
            with self.lock:
                scenario = self.fixture_creators_scenario if payload["platform"] == "onlyfans" and not self.fixture_reconnected else "ready"
            if scenario == "expired":
                event.wait(0.35)
                raise web.APIError("Your OnlyFans session has expired. Reconnect in Connections to continue.", 401, "auth_expired")
            if scenario == "verification":
                event.wait(0.35)
                raise web.APIError("OnlyFans requires Yoti age verification. Complete verification on OnlyFans, then check your session again.", 409, "verification_required")
            if scenario == "denied":
                event.wait(0.35)
                raise web.APIError("OnlyFans denied this request. Open OnlyFans in your browser, then reconnect and try again.", 403, "access_denied")
            if scenario in {"timeout", "stalled"}:
                # A slow worker respects its deadline; a stalled worker only
                # exits once the production AppState watchdog cancels it.
                event.wait(timeout if scenario == "timeout" else None)
                raise web.APIError("Loading creators timed out. Check your connection and session, then retry.", 504, "timeout")
            event.wait(0.35)
            return {"status": "completed", "creators": copy.deepcopy(CREATORS[payload["platform"]])}
        if payload["action"] != "download" or job is None:
            raise web.APIError("Unsupported UI fixture action.")
        selected = payload["creators"]
        total_ticks = 24
        self.append_log(job, "UI FIXTURE: simulating a download. No account requests or media writes occur.")
        previous_creator = None
        for tick in range(total_ticks):
            if event.wait(0.5):
                self.append_log(job, "UI FIXTURE: simulated download stopped safely.")
                return {"status": "cancelled"}
            creator_index = min(len(selected) - 1, tick * len(selected) // total_ticks)
            creator = selected[creator_index]
            if creator["id"] != previous_creator:
                self.append_log(job, "Simulating files for " + creator["name"] + ".")
                folder = web.paths.creator_directory_in(job["downloadRoot"], creator["username"])
                folder.mkdir(parents=True, exist_ok=True)
                self.record_folder(job, {"creatorId": creator["id"], "name": creator["name"], "path": str(folder)})
                previous_creator = creator["id"]
            with self.lock:
                job.update(current=creator_index, total=len(selected), creator=creator["name"],
                           progress=round((tick + 1) * 100 / total_ticks),
                           filesCurrent=tick + 1, filesTotal=total_ticks,
                           message=f"Simulated file {tick + 1} of {total_ticks}")
        with self.lock:
            job["current"] = len(selected)
        self.append_log(job, "SYNC COMPLETED.")
        self.append_log(job, "- Total files scanned: 24")
        self.append_log(job, "- New files downloaded: 24 (simulated)")
        return {"status": "completed"}

    def install_dependencies(self, job, event, group="all"):
        self.append_log(job, "UI FIXTURE: all simulated dependencies are already ready.")
        event.wait(0.25)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--lifetime", type=int, default=1800, help="automatic shutdown in seconds (30–3600)")
    parser.add_argument("--creators-scenario", choices=("ready", "expired", "verification", "denied", "timeout", "stalled"), default="ready",
                        help="OnlyFans creator response until a new fictional session is saved")
    parser.add_argument("--creators-timeout", type=float, default=3,
                        help="production creator discovery deadline in seconds for this fixture (0.1–60; default: 3)")
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    if not 30 <= args.lifetime <= 3600:
        parser.error("lifetime must be between 30 and 3600 seconds")
    if not 0.1 <= args.creators_timeout <= 60:
        parser.error("creators-timeout must be between 0.1 and 60 seconds")

    with tempfile.TemporaryDirectory(prefix="onlysnap-ui-fixture-") as temporary, ExitStack() as stack:
        root = Path(temporary)
        site = root / "Site"
        configs = site / "Configs"
        for target, name, value in ((web, "ROOT", root), (web, "SITE", site),
                                    (web.services, "ROOT", root), (web.services, "SITE_DIR", site),
                                    (web.services, "CONFIG_DIR", configs), (web.paths, "SITE", site)):
            stack.enter_context(patch.object(target, name, value))
        stack.enter_context(patch.object(avatars.AvatarService, "get", fixture_avatar))
        stack.enter_context(patch.object(web.paths, "picker_available", return_value=True))
        stack.enter_context(patch.object(web.paths, "folder_open_available", return_value=True))

        def fixture_open_folder(folder):
            folder = Path(folder).resolve()
            if not folder.is_relative_to(root) or not folder.is_dir():
                raise web.paths.PathError("UI fixture: this simulated creator folder is unavailable.")
            print("UI FIXTURE: simulated opening of a creator folder. No file manager opens.", flush=True)
            return {"opened": True, "foregroundRequested": True, "fixture": True}

        stack.enter_context(patch.object(web.paths, "open_folder", fixture_open_folder))
        picked_directory = root / "Selected downloads"
        stack.enter_context(patch.object(web.paths, "pick_directory", return_value={"cancelled": False, "path": str(picked_directory)}))
        validate_directory = web.paths.validate_directory

        def fixture_directory(value):
            normalized = web.paths.normalize_directory(value)
            if normalized and not Path(normalized).is_relative_to(root):
                raise web.paths.PathError("UI fixture: choose a download folder inside the disposable fixture directory.")
            return validate_directory(normalized)

        stack.enter_context(patch.object(web.paths, "validate_directory", fixture_directory))
        stack.enter_context(patch.object(web, "dependency_status", dependencies))
        stack.enter_context(patch.object(web, "CREATOR_LOAD_TIMEOUT", args.creators_timeout))
        stack.enter_context(patch.object(web.services, "browser_status", browsers))
        stack.enter_context(patch.object(web.services, "_manual_only", return_value=False))
        stack.enter_context(patch.object(web.services, "capture_browser_auth", blocked))
        stack.enter_context(patch.object(web.services, "_request", blocked))
        stack.enter_context(patch.object(web.services, "urlopen", blocked))
        stack.enter_context(patch.object(web.subprocess, "Popen", blocked))
        stack.enter_context(patch.object(web.webbrowser, "open", blocked))
        stack.enter_context(patch.object(web.TrialsBridge, "request", blocked))

        tool_lock = threading.Lock()
        fixture_tools = []
        for index, name in enumerate(("ffmpeg", "mp4decrypt", "N_m3u8DL-RE")):
            state = "missing" if index == 2 else "ready"
            fixture_tools.append({"id": name, "name": name, "state": state, "status": state,
                                  "path": str(root / "dmr" / name) if state == "ready" else None,
                                  "version": "fixture 1.0" if state == "ready" else "",
                                  "message": "UI fixture: simulated tool status.", "detail": "No executable is used.",
                                  "installable": True, "source": "Offline UI fixture", "required": True})

        def tools(refresh=False):
            with tool_lock:
                return copy.deepcopy(fixture_tools)

        def install_tools(tool="missing", callback=None, cancel_event=None):
            identifiers = {item["id"] for item in fixture_tools}
            if tool not in identifiers | {"missing", "all"}:
                raise web.services.ServiceError("Choose a fixture tool.")
            chosen = [item for item in tools() if tool in ("missing", "all", item["id"]) and item["state"] != "ready"]
            for item in chosen:
                if callback:
                    callback({"message": "UI FIXTURE: simulating installation of " + item["name"] + ".", "progress": 20})
                if cancel_event and cancel_event.wait(1):
                    return tools()
                with tool_lock:
                    original = next(entry for entry in fixture_tools if entry["id"] == item["id"])
                    original.update(state="ready", status="ready", path=str(root / "dmr" / item["id"]), version="fixture 1.0", success=True)
                if callback:
                    callback({"message": "UI FIXTURE: " + item["name"] + " is now simulated as ready.", "progress": 100})
            return tools() if tool in ("missing", "all") else [item for item in tools() if item["id"] == tool]

        stack.enter_context(patch.object(web.services, "tool_status", tools))
        stack.enter_context(patch.object(web.services, "install_tools", install_tools))

        web.services.save_auth("onlyfans", {"user-agent": "OnlySnap UI Fixture", "user-id": "123456", "x-bc": "fictional-fixture-value", "sess": "fictional-session-for-ui-test"})
        web.services.save_auth("patreon", {"user-agent": "OnlySnap UI Fixture", "cookie": "session_id=fictional-session-for-ui-test"})
        for platform in web.PLATFORMS:
            web.write_settings(platform, {})
        state = FixtureState(args.creators_scenario)
        web.write_settings("onlyfans", {"trial_links_file": str(state.fixture_trial_file)})
        save_auth = web.services.save_auth

        def save_fixture_auth(platform, raw, method="manual"):
            result = save_auth(platform, raw, method)
            if platform == "onlyfans":
                with state.lock:
                    state.fixture_reconnected = True
            return result

        stack.enter_context(patch.object(web.services, "save_auth", save_fixture_auth))
        server = web.create_server(args.port, state)
        shutdown = threading.Timer(args.lifetime, server.shutdown)
        shutdown.daemon = True
        shutdown.start()
        print(f"ONLYSNAP_UI_FIXTURE_READY http://127.0.0.1:{server.server_address[1]}", flush=True)
        print(f"Offline fixture. All mutable data: {root}. Automatic shutdown in {args.lifetime} seconds.", flush=True)
        print(f"OnlyFans creators: {args.creators_scenario}; deadline: {args.creators_timeout:g}s. Simulated browser login or fictional manual auth recovers the session.", flush=True)
        try:
            server.serve_forever(poll_interval=0.2)
        except KeyboardInterrupt:
            pass
        finally:
            shutdown.cancel()
            state.close()
            server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
