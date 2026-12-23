#!/usr/bin/env python3
#!python3
import warnings
warnings.filterwarnings("ignore", message=".*LibreSSL.*")
warnings.filterwarnings("ignore", message=".*NotOpenSSLWarning.*")
import re
import os
import sys
import subprocess
import json
import shutil
try:
    from curl_cffi import requests as _cffi_requests

    class requests:
        """Use a fresh Chrome-impersonating client per call on every platform.

        Cloudflare/OnlyFans reject Python TLS fingerprints when the saved
        headers carry a Chrome User-Agent (HTTP 403). A shared Session would
        also keep a cookie jar that overrides the explicit Cookie header with
        server-set cookies on later calls, so module-level functions are used
        to keep the pasted session exact.
        """
        @staticmethod
        def get(*args, **kwargs):
            kwargs.setdefault("impersonate", "chrome")
            return _cffi_requests.get(*args, **kwargs)

        @staticmethod
        def post(*args, **kwargs):
            kwargs.setdefault("impersonate", "chrome")
            return _cffi_requests.post(*args, **kwargs)

        Session = _cffi_requests.Session
except ImportError:
    import requests
import time
import datetime as dt
import hashlib
import traceback
import datetime
import ctypes
import platform
import argparse
import threading
import base64
import logging
import asyncio
import webbrowser
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse, urlencode
from datetime import date
from concurrent.futures import ThreadPoolExecutor, as_completed
from colorama import init, Fore, Style
from textual.app import App, ComposeResult
from textual.containers import Container, Vertical, Horizontal
from textual.widgets import Header, Footer, Button, DataTable, Label, ProgressBar, Log, Static, Input, Select
from textual import on, work
from textual.screen import Screen, ModalScreen
from textual.containers import Grid
from pywidevine.pssh import PSSH
from PIL import Image, ImageDraw, ImageFont
from rich.text import Text
from rich.style import Style as RichStyle
from OnlySnapServices import APP_VERSION as CURRENT_VERSION, check_for_update, resolve_tool
from OnlySnapLocalMedia import LocalPostIndex
from OnlySnapSync import POST_GROUPS, SyncReport, completed_file, media_failure, read_catalog, valid_posts, write_catalog
from OnlySnapPaths import download_directory, creator_directory, validate_directory

system = platform.system()
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(BASE_DIR)
DMR_DIR = os.path.join(PROJECT_DIR, "dmr")
TEMP_RETENTION_DAYS = 7


def download_root():
    return download_directory("onlyfans", BASE_DIR).as_posix()


def profile_directory(profile=None):
    from OnlySnapSync import active_run
    creator = PROFILE if profile is None else profile
    current = active_run.get()
    if current is not None and current.creator == creator:
        return current.folder
    return creator_directory("onlyfans", creator, BASE_DIR).as_posix()


#logs
DEBUG_MODE = False
DEBUG_FILE = os.path.join(DMR_DIR, "debug.log")
APP_LOG_FILE = os.path.join(BASE_DIR, "onlysnap.log")

if __name__ == "__main__":
    # The dashboard workers have their own activity handlers.
    logging.basicConfig(
        handlers=[logging.FileHandler(APP_LOG_FILE, encoding="utf-8", delay=True)],
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(threadName)s | %(message)s",
        force=True,
    )

if system == "Windows":
    ffmpeg_fname = "ffmpeg.exe"
    downloader_fname = "N_m3u8DL-RE.exe"
    mp4decrypt_fname = "mp4decrypt.exe"
else: # linux/mac
    ffmpeg_fname = "ffmpeg"
    downloader_fname = "N_m3u8DL-RE"
    mp4decrypt_fname = "mp4decrypt"

# Share the dashboard's validated lookup: project dmr/, legacy Site/dmr/, PATH.
FFMPEG_EXE = resolve_tool("ffmpeg") or ffmpeg_fname
DOWNLOADER_EXE = resolve_tool("N_m3u8DL-RE") or downloader_fname
MP4DECRYPT_EXE = resolve_tool("mp4decrypt") or mp4decrypt_fname

# Global stop flag for module-level download functions
_global_stop = False

class DownloadManager:
    def __init__(self, log_func, clear_func=None):
        self.log = log_func
        self.clear_log = clear_func
        self.stop_requested = False
        self.force_full_scan = False

    def cancelled(self):
        return self.stop_requested or _global_stop

    def run_mass_download(self, username, progress_callback):
        global PROFILE, PROFILE_ID, PROFILE_INFO
        from OnlySnapPaths import creator_directory_in
        from OnlySnapSync import active_run, ScanStopped, SyncRun

        def check_stop():
            if self.cancelled():
                raise ScanStopped()

        token = None
        self.failure_summary = ""
        report = SyncReport()
        total_global_files = 0
        try:
            if self.clear_log:
                self.clear_log()
            check_stop()
            clean_username = username.replace("@", "").strip()
            config = load_config()
            root = download_root()
            validate_directory(root)
            
            # Settings
            disable_download_txt = config['settings']['disable_download_post_with_txt']
            download_tagged = config['settings']['download_tagged_posts']
            download_labels_option = config['settings'].get('download_labels', False)
            merge_tagged = config['settings']['merge_tagged_media']
            
            PROFILE_INFO = get_user_info(clean_username)
            PROFILE = PROFILE_INFO['username']
            PROFILE_ID = str(PROFILE_INFO["id"])
            check_stop()
            run = SyncRun(config, PROFILE, creator_directory_in(root, PROFILE).as_posix())
            token = active_run.set(run)
            assure_dir(profile_directory())
            assure_dir(profile_directory() + "/Public")
            temp_cleanup = cleanup_stale_download_temps(
                profile_directory(),
                root,
            )
            
            # Dump info
            sinf = {
                "id": PROFILE_INFO["id"],
                "name": PROFILE_INFO["name"],
                "username": PROFILE_INFO["username"],
                "about": PROFILE_INFO.get("about"),
                "joinDate": PROFILE_INFO.get("joinDate"),
                "website": PROFILE_INFO.get("website")
            }
            try: sinf["joinDate"] = datetime.datetime.strptime(sinf["joinDate"], "%Y-%m-%dT%H:%M:%S+00:00").strftime("%Y-%m-%d")
            except: pass
            with open(f"{profile_directory()}/Dump.json", 'w', encoding='utf-8') as f:
                json.dump(sinf, f, ensure_ascii=False, indent=4)

            catalog = load_post_catalog(
                PROFILE_ID,
                profile_info=PROFILE_INFO,
                force_full=self.force_full_scan,
                full_scan_days=config["settings"].get("catalog_full_scan_days", 7),
                log=self.log, cancelled=self.cancelled,
            )
            check_stop()
            public_results = download_public_files()
            count_public = len(public_results)
            for outcome in public_results:
                report.record(outcome)

            stories_list = []
            if not self.stop_requested:
                res = get_all_stories()
                if isinstance(res, dict) and 'list' in res: stories_list = res['list']
                elif isinstance(res, list): stories_list = res
                stories_list = [s for s in stories_list if isinstance(s, dict)]

            highlights_list = []
            if not self.stop_requested:
                res = get_all_highlights()
                if isinstance(res, dict) and 'list' in res: highlights_list = res['list']
                elif isinstance(res, list): highlights_list = res
                highlights_list = [h for h in highlights_list if isinstance(h, dict)]

            chats_list = []
            if not self.stop_requested:
                chats_list = get_all_chats() or []
                chats_list = [c for c in chats_list if isinstance(c, dict)]

            check_stop()
            # The API can expose the same media more than once inside stories or
            # messages. Keep one task per stable media id (or unsigned URL), so
            # concurrent workers never write the same file twice.
            stories_list = dedupe_container_media(stories_list)
            chats_list = dedupe_container_media(chats_list)

            photo_posts = catalog["photos"]
            video_posts = catalog["videos"]
            archived_posts = catalog["archived"]
            stream_posts = catalog["streams"]

            seen_post_ids = set()
            seen_post_media_keys = set()
            unique_counts = {
                'paid': 0,
                'archived': 0,
                'stream': 0,
                'video': 0,
                'photo': 0,
            }
            skipped_ads_count = 0
            final_download_list = [] 

            prioritized_lists = [
                (archived_posts, 'archived'),
                (stream_posts, 'stream'),
                (video_posts, 'video'),
                (photo_posts, 'photo')
            ]

            for current_list, category in prioritized_lists:
                if not current_list: continue
                for post in current_list:
                    check_stop()
                    if not isinstance(post, dict): continue
                    if not post.get("canViewMedia", True): continue

                    is_paid = is_paid_post(post)

                    pid = str(post.get("id"))
                    if pid in seen_post_ids: continue 
                    
                    text = post.get("text") or ""
                    tags = ["#adv", "#ad", "#advertising", "#ad24", "#ads", "spin", "#Advertisement"]
                    is_spam = any(tag in (text.lower() if text else "") for tag in tags)
                    
                    if is_spam and not download_tagged and not is_paid:
                        skipped_ads_count += 1
                        seen_post_ids.add(pid) 
                        continue

                    unique_media = []
                    for media in post.get("media", []):
                        if not media.get("canView", True):
                            continue
                        if not claim_unique_media(media, seen_post_media_keys):
                            continue
                        unique_media.append(media)

                    media_count = len(unique_media)
                    if media_count > 0:
                        seen_post_ids.add(pid) 
                        count_category = 'paid' if is_paid else category
                        unique_counts[count_category] += media_count
                        is_arch = (category == 'archived')
                        is_str = (category == 'stream')
                        unique_post = dict(post)
                        unique_post["media"] = unique_media
                        final_download_list.append((unique_post, is_arch, is_str))

            c_stories = 0
            for s in stories_list:
                if s.get("canView", True):
                    for m in s.get('media', []):
                        if m.get("canView", True):
                            c_stories += 1
            
            c_chats = 0
            for c in chats_list:
                if c.get("canView", True):
                    for m in c.get('media', []):
                        if m.get("canView", True):
                            c_chats += 1

            if highlights_list:
                self.log("...Analyzing Highlights (Please wait)...")
            highlight_tasks = collect_highlight_tasks(highlights_list, config, report)
            c_highlights_covers = sum(media is None for _, _, media in highlight_tasks)
            c_highlights_files = len(highlight_tasks) - c_highlights_covers

            total_post_files = sum(unique_counts.values())
            total_global_files = total_post_files + c_stories + c_chats + c_highlights_files + c_highlights_covers + count_public

            check_stop()

            if temp_cleanup["files"] or temp_cleanup["dirs"]:
                freed_mb = temp_cleanup["bytes"] / (1024 * 1024)
                self.log(
                    f"TEMP CLEANUP: removed {temp_cleanup['files']} partial files "
                    f"and {temp_cleanup['dirs']} abandoned folders "
                    f"older than {TEMP_RETENTION_DAYS} days ({freed_mb:.1f} MB)."
                )
            
            if total_global_files == 0:
                if report.unread_highlights:
                    self.failure_summary = report.failure_summary
                    self.log(self.failure_summary)
                    progress_callback(0, 0, "Incomplete")
                    return
                self.log(f"Profile @{PROFILE} has no content available.")
                progress_callback(100, 100, "No content")
                return

            self.log(f"--- Report for @{PROFILE} ---")
            if unique_counts['paid'] > 0:     self.log(f"PAID: {unique_counts['paid']}")
            if unique_counts['photo'] > 0:    self.log(f"PHOTOS: {unique_counts['photo']}")
            if unique_counts['video'] > 0:    self.log(f"VIDEOS: {unique_counts['video']}")
            if unique_counts['stream'] > 0:   self.log(f"STREAMS: {unique_counts['stream']}")
            if unique_counts['archived'] > 0: self.log(f"ARCHIVED: {unique_counts['archived']}")
            if c_stories > 0:  self.log(f"STORIES: {c_stories}")
            if c_chats > 0:    self.log(f"MESSAGES: {c_chats}")
            
            if c_highlights_files > 0 or c_highlights_covers > 0:
                hl_msg = f"HIGHLIGHTS: {c_highlights_files}"
                if c_highlights_covers > 0: hl_msg += f" (+ {c_highlights_covers} Covers)"
                self.log(hl_msg)

            if count_public > 0: self.log(f"PUBLIC FILES: {count_public} (Avatar/Header)")

            self.log("--------------------------------")
            self.log(f"Catalog: {total_global_files} files to check against local storage.")
            if skipped_ads_count > 0: self.log(f"Skipped {skipped_ads_count} SPAM/AD posts.")
            self.log("--------------------------------")
            
            if download_labels_option:
                self.log(f"--> Starting Labels...") 
            else:
                self.log(f"--> Starting download sync...") 

            if not disable_download_txt:
                assure_dir(f"{profile_directory()}/Media")

            def show_progress():
                progress_callback(report.present, total_global_files, f"Checking files for @{PROFILE}")

            show_progress()
            label_map = {} 
            
            if download_labels_option and not self.stop_requested:
                labels_list = get_all_labels()
                
                if labels_list:
                    for label in labels_list:
                        if self.stop_requested: break
                        lid = label.get("id")
                        lname = clean_filename(label.get("name", f"Label_{lid}")).strip()
                        if label.get("postsCount", 0) == 0: continue

                        l_posts = get_posts_from_label(lid)
                        if not l_posts: continue

                        # Check
                        has_vid = False
                        has_pic = False
                        for lp in l_posts:
                            if not lp.get("canViewMedia", True): continue
                            for m in lp.get("media", []):
                                if m['type'] == 'photo': has_pic = True
                                elif m['type'] in ['video', 'gif']: has_vid = True
                        
                        is_mixed = has_vid and has_pic
                        base_label_path = f"{profile_directory()}/Media/Labels/{lname}/"

                        for lp in l_posts:
                            pid = str(lp.get("id"))
                            label_map[pid] = {
                                "base": base_label_path,
                                "mixed": is_mixed
                            }

            check_stop()
            local_posts = LocalPostIndex(profile_directory())
            check_stop()
            # Each pool belongs to this run. No settings leak to the next creator.
            with ThreadPoolExecutor(max_workers=run.workers, initializer=active_run.set,
                                    initargs=(run,)) as executor:
                futures = {}

                def queue_media(media, source, *args, **kwargs):
                    if self.stop_requested or _global_stop:
                        return
                    protected = bool((media.get("files") or {}).get("drm")) or ".mpd" in (source or "")
                    future = executor.submit(download_media, media, *args, source_url=source,
                                             local_index=local_posts, **kwargs)
                    futures[future] = protected

                # A. CHATS -- Added DRM
                if chats_list:
                    cp = f"{profile_directory()}/Media/Chat/Photos/"
                    cv = f"{profile_directory()}/Media/Chat/Videos/"
                    for chat in chats_list:
                        if not chat.get("canView", True): continue
                        chat_id = str(chat.get("id"))
                        for media in chat.get("media", []):
                            if not media.get("canView", True): continue
                            source_url = None
                            files = media.get("files") or {}
                            cf_cookies = None
                            
                            if "drm" in files and files["drm"]:
                                source_url = files["drm"].get("manifest", {}).get("dash")
                                signature = files["drm"].get("signature", {}).get("dash", {})
                                if signature:
                                    p = signature.get("CloudFront-Policy")
                                    s = signature.get("CloudFront-Signature")
                                    k = signature.get("CloudFront-Key-Pair-Id")
                                    if p and s and k: 
                                        cf_cookies = f"CloudFront-Policy={p}; CloudFront-Signature={s}; CloudFront-Key-Pair-Id={k}"
                            
                            if not source_url:
                                source_url = (files.get("full") or {}).get("url") or (files.get("preview") or {}).get("url")

                            p = cv if media["type"] in ["video", "gif"] else cp
                            queue_media(media, source_url, False, path=p, post_id=chat_id,
                                        specific_cookies=cf_cookies, is_chat=True)

                # B. STORIES
                if stories_list:
                    for story in stories_list:
                        if not story.get("canView", True): continue
                        for media in story.get("media", []):
                            if not media.get("canView", True): continue
                            src = ((media.get("files") or {}).get("full") or {}).get("url")
                            queue_media(media, src, False, path=f"{profile_directory()}/Media/Stories/")

                for source, destination, item in highlight_tasks:
                    if item is None:
                        futures[executor.submit(download_extra, source, destination)] = False
                    else:
                        queue_media(item, source, False, path=destination)

                # D. POSTS (STANDARD + LABEL OVERRIDE)
                for post, is_arch, is_str in final_download_list:
                    if self.stop_requested: break
                    
                    pid = str(post.get("id"))
                    text = post.get("text") or ""
                    
                    post_ts_unix = float(post.get("postedAtPrecise", time.time()))
                    post_date = dt.datetime.fromtimestamp(post_ts_unix)
                    post_date_str = post_date.strftime('%Y-%m-%dT%H_%M_%S')

                    contains_tags = any(tag in (text.lower()) for tag in ["#adv", "#ad", "spin", "Advertisement"])        
                    path_override = None
                    is_in_label = False
                    paid_post = is_paid_post(post)

                    # Paid posts always have their own flat media folders.
                    if paid_post:
                        path_override = "PAID_SPLIT"

                    # Check Tagged
                    elif download_tagged and contains_tags:
                        base_tag = f"{profile_directory()}/Media/Tag-Post"
                        if merge_tagged: path_override = f"{base_tag}/"
                        else: path_override = "TAG_SPLIT"
                    
                    # Check Label (if active via settings)
                    elif pid in label_map:
                        is_in_label = True
                        l_info = label_map[pid]
                        base_label = l_info['base']
                        if l_info['mixed']:
                            path_override = "LABEL_MIXED|" + base_label
                        else:
                            path_override = base_label

                    if not disable_download_txt and text:
                        txt_dir = None
                        if paid_post:
                            # Paid contains only the requested Photo/Video folders.
                            pass
                        elif is_in_label:
                            txt_dir = label_map[pid]['base']
                        elif path_override == "TAG_SPLIT" or (download_tagged and contains_tags):
                             txt_dir = f"{profile_directory()}/Media/Posts/{post_date_str}"
                        elif path_override is None: # Standard Post
                             txt_dir = f"{profile_directory()}/Media/Posts/{post_date_str}"
                        
                        if txt_dir:
                            assure_dir(txt_dir)
                            with open(f"{txt_dir}/_text.txt", "w", encoding='utf-8') as f: f.write(text)

                    for media in post.get("media", []):
                        current_media_path = None

                        if path_override == "PAID_SPLIT":
                            current_media_path = get_paid_media_path(
                                PROFILE,
                                media.get("type"),
                            )
                        elif path_override == "TAG_SPLIT":
                            current_media_path = f"{profile_directory()}/Media/Tag-Post/{media['type']}s/"
                        elif path_override and path_override.startswith("LABEL_MIXED|"):
                            real_base = path_override.split("|")[1]
                            if media['type'] == 'photo': current_media_path = real_base + "Photos/"
                            elif media['type'] in ['video', 'gif']: current_media_path = real_base + "Videos/"
                            else: current_media_path = real_base
                        else:
                            current_media_path = path_override         
                        # URL & DRM
                        source_url = None
                        files = media.get("files") or {}
                        cf_cookies = None
                        if "drm" in files and files["drm"]:
                            source_url = files["drm"].get("manifest", {}).get("dash")
                            signature = files["drm"].get("signature", {}).get("dash", {})
                            if signature:
                                p = signature.get("CloudFront-Policy")
                                s = signature.get("CloudFront-Signature")
                                k = signature.get("CloudFront-Key-Pair-Id")
                                if p and s and k: cf_cookies = f"CloudFront-Policy={p}; CloudFront-Signature={s}; CloudFront-Key-Pair-Id={k}"
                        if not source_url:
                            source_url = (files.get("source") or {}).get("url") or (files.get("full") or {}).get("url")

                        queue_media(media, source_url, is_arch, current_media_path, post_date,
                                    is_str, post_id=pid, specific_cookies=cf_cookies)

                for future in as_completed(futures):
                    if self.cancelled():
                        for pending in futures:
                            pending.cancel()
                        break
                    try:
                        outcome = future.result()
                    except Exception as exc:
                        logging.error("Download worker failed: %s", type(exc).__name__)
                        outcome = None
                    report.record(outcome, futures[future])
                    if outcome is not None:
                        show_progress()

            if self.stop_requested or _global_stop:
                progress_callback(report.present, total_global_files, "Stopped")
                return

            self.log("------------------------------------------------")
            self.log(f"- Total files scanned: {total_global_files}")
            self.log(f"- Already present: {report.existing}")
            self.log(f"- New files downloaded: {report.downloaded}")
            self.log(f"- Failed: {report.failed} ({report.protected_failed} DRM)")
            self.failure_summary = report.failure_summary
            if self.failure_summary:
                if report.unread_highlights:
                    self.log(f"- Highlight collections unavailable: {report.unread_highlights}")
                self.log("SYNC INCOMPLETE.")
                progress_callback(report.present, total_global_files, "Incomplete")
            else:
                self.log("SYNC COMPLETED." if report.downloaded else "All files are already up to date.")
                progress_callback(report.present, total_global_files, "Completed")
            self.log("------------------------------------------------")

        except ScanStopped:
            self.stop_requested = True
            self.log("Stopped by user.")
            progress_callback(report.present, total_global_files, "Stopped")
        except Exception as e:
            self.failure_summary = f"Sync interrupted ({type(e).__name__}). Check the activity log."
            self.log(f"CRITICAL ERROR: {str(e)}")
            traceback.print_exc()
        finally:
            self.force_full_scan = False
            if token is not None:
                active_run.reset(token)


class SettingsScreen(Screen):
    """Edit a draft. Only validate and create the chosen folder on Save."""

    BINDINGS = [("escape", "cancel", "Cancel"), ("f2", "save", "Save")]
    TEXT_FIELDS = (
        ("download_directory", "Download folder (absolute path, blank for default)"),
        ("custom_filename_prefix", "Filename prefix"),
        ("watermark_text", "Photo watermark (optional)"),
        ("trial_links_file", "Free trial TXT path (blank for auto-detect)"),
    )
    NUMBERS = (
        ("thread_workers_count", "Concurrent downloads", 5, 20),
        ("catalog_full_scan_days", "Full post scan interval in days", 7, 365),
    )
    FLAGS = (
        ("use_month_names", "Use month names (Jan, Feb)"),
        ("use_month_numbers", "Use month numbers (01, 02)"),
        ("no_year_folders", "Disable year folders"),
        ("disable_cover_highlights", "Skip highlight covers"),
        ("disable_folder_highlights", "Flatten highlight folders"),
        ("disable_download_post_with_txt", "Skip post text"),
        ("download_tagged_posts", "Include tagged posts"),
        ("merge_tagged_media", "Merge tagged media in one folder"),
        ("download_labels", "Include custom lists"),
    )
    CSS = """
    SettingsScreen { align: center middle; background: rgba(0,0,0,0.7); }
    #settings_container {
        width: 90%; max-width: 90; height: 95%; padding: 0 1;
        background: #1f1d2e; border: heavy #c4a7e7;
    }
    #settings_fields { height: 1fr; overflow-y: auto; }
    #settings_fields Label { color: #ebbcba; margin-top: 1; }
    #settings_feedback { color: #eb6f92; width: 100%; }
    #settings_buttons { height: auto; }
    #settings_buttons Button { width: 1fr; min-width: 1; }
    #save_settings { background: #31748f; margin-right: 1; }
    """

    def compose(self) -> ComposeResult:
        settings = load_config().get("settings", {})
        with Vertical(id="settings_container"):
            yield Label("ONLYFANS SETTINGS", classes="info_sub")
            with Container(id="settings_fields"):
                for key, label, default, limit in self.NUMBERS:
                    yield Label(f"{label} (1-{limit})")
                    yield Input(value=str(settings.get(key, default)), id=key)
                for key, label in self.TEXT_FIELDS:
                    yield Label(label)
                    yield Input(value=str(settings.get(key, "")), id=key)
                for key, label in self.FLAGS:
                    yield Label(label)
                    yield Select([("Yes", "true"), ("No", "false")],
                                 value="true" if settings.get(key, False) else "false",
                                 allow_blank=False, id=key)
            yield Label("", id="settings_feedback", markup=False)
            with Horizontal(id="settings_buttons"):
                yield Button("Save (F2)", id="save_settings")
                yield Button("Cancel (Esc)", id="cancel_settings")

    @on(Button.Pressed, "#cancel_settings")
    def action_cancel(self):
        self.dismiss()

    def _invalid(self, key, message):
        self.query_one("#settings_feedback").update(message)
        self.query_one("#" + key).focus()

    @on(Button.Pressed, "#save_settings")
    def action_save(self):
        changes = {}
        for key, label, _, limit in self.NUMBERS:
            value = self.query_one("#" + key).value.strip()
            if not value.isdecimal() or len(value) > 3 or not 1 <= int(value) <= limit:
                self._invalid(key, f"{label} must be between 1 and {limit}.")
                return
            changes[key] = int(value)
        for key, _ in self.TEXT_FIELDS:
            changes[key] = self.query_one("#" + key).value.strip()
        for key, _ in self.FLAGS:
            changes[key] = self.query_one("#" + key).value == "true"
        prefix = changes["custom_filename_prefix"]
        if re.search(r'[<>:"/\\|?*\x00-\x1f]', prefix) or ".." in prefix:
            self._invalid("custom_filename_prefix", "The filename prefix cannot contain path characters.")
            return
        try:
            changes["download_directory"] = validate_directory(changes["download_directory"])
        except (ValueError, OSError, RuntimeError) as exc:
            self._invalid("download_directory", str(exc))
            return
        try:
            config = load_config()
            config["settings"].update(changes)
            save_config(config)
        except Exception as exc:
            self.query_one("#settings_feedback").update(f"Could not save settings ({type(exc).__name__}).")
            return
        self.dismiss()
        self.app.log_msg("Settings saved. They will apply to the next download.")


class TrialClaimConfirmScreen(ModalScreen):
    """Final confirmation before the claim POST changes the user account."""

    BINDINGS = [("escape", "cancel", "Cancel")]
    CSS = """
    TrialClaimConfirmScreen {
        align: center middle;
        background: rgba(0, 0, 0, 0.72);
    }
    #claim_confirm_box {
        width: 68;
        height: auto;
        background: #1f1d2e;
        border: heavy #f6c177;
        padding: 2 3;
    }
    #claim_confirm_title { color: #ebbcba; text-style: bold; margin-bottom: 1; }
    #claim_confirm_text { color: #e0def4; margin-bottom: 1; }
    #claim_confirm_warning { color: #f6c177; margin-bottom: 1; }
    #claim_confirm_buttons { height: auto; }
    #claim_confirm_buttons > Button { width: 1fr; margin-right: 1; }
    #confirm_claim { background: #31748f; color: #e0def4; text-style: bold; }
    #cancel_claim { background: #6e6a86; color: #e0def4; margin-right: 0; }
    """

    def __init__(self, creator_name, username, days, code):
        super().__init__()
        self.creator_name = creator_name
        self.username = username
        self.days = int(days or 0)
        self.code = code

    def compose(self) -> ComposeResult:
        with Container(id="claim_confirm_box"):
            yield Label("CONFIRM FREE TRIAL", id="claim_confirm_title")
            yield Label(
                f"{self.creator_name}  (@{self.username})\n"
                f"Duration: {trial_format_days(self.days)}\n"
                f"Code: {self.code}",
                id="claim_confirm_text",
            )
            yield Label(
                "This sends /trials/claim and changes your OnlyFans subscriptions.",
                id="claim_confirm_warning",
            )
            with Horizontal(id="claim_confirm_buttons"):
                yield Button("SUBSCRIBE FREE", id="confirm_claim")
                yield Button("CANCEL", id="cancel_claim")

    @on(Button.Pressed, "#confirm_claim")
    def confirm(self):
        self.dismiss(True)

    @on(Button.Pressed, "#cancel_claim")
    def cancel(self):
        self.dismiss(False)

    def action_cancel(self):
        self.dismiss(False)


class FreeTrialsScreen(Screen):
    """Searchable trial catalog with an on-demand check and claim flow."""

    BINDINGS = [("escape", "back", "Back"), ("r", "refresh_trials", "Refresh")]
    PAGE_SIZE = 20

    CSS = """
    FreeTrialsScreen {
        background: #191724;
        color: #e0def4;
    }
    #trial_shell { width: 100%; height: 100%; layout: horizontal; }
    #trial_left {
        width: 58%;
        height: 100%;
        padding: 1;
        background: #1f1d2e;
        border-right: heavy #ebbcba;
    }
    #trial_right { width: 42%; height: 100%; padding: 1 2; }
    #trial_topbar, #trial_pager, #trial_actions { height: auto; margin-bottom: 1; }
    #trial_topbar > Button { width: 16; margin-right: 1; }
    #trial_search { width: 1fr; }
    #trial_source { color: #6e6a86; height: 1; margin-bottom: 1; }
    #trial_stats { color: #9ccfd8; margin-bottom: 1; }
    #trial_table { height: 1fr; background: #1f1d2e; border: none; }
    #trial_pager > Button { width: 12; margin-right: 1; }
    #trial_page { width: 1fr; content-align: center middle; color: #f6c177; }
    #trial_avatar {
        width: 20;
        height: 10;
        content-align: center middle;
        background: #26233a;
        border: round #c4a7e7;
        margin: 1 0;
    }
    #trial_name { color: #ebbcba; text-style: bold; margin-bottom: 1; }
    #trial_meta { color: #9ccfd8; margin-bottom: 1; }
    #trial_duration {
        color: #f6c177;
        text-style: bold;
        background: #26233a;
        border: solid #f6c177;
        padding: 1;
        margin-bottom: 1;
    }
    #trial_picker { margin-bottom: 1; }
    #trial_hint { color: #908caa; margin-bottom: 1; }
    #trial_claim { width: 1fr; background: #31748f; color: #e0def4; text-style: bold; }
    #trial_close { width: 14; margin-left: 1; }
    #trial_activity {
        height: 1fr;
        min-height: 8;
        background: #191724;
        border: solid #6e6a86;
        margin-top: 1;
    }
    """

    def __init__(self, subscriptions=None):
        super().__init__()
        subscriptions = subscriptions or []
        self.subscribed_usernames = {
            str(sub.get("username", "")).lower()
            for sub in subscriptions
            if sub.get("username")
        }
        self.subscribed_ids = {
            str(sub.get("id")) for sub in subscriptions if sub.get("id")
        }
        self.catalog = {}
        self.total_txt_links = 0
        self.groups = []
        self.visible_groups = []
        self.current_page = 0
        self.selected_group_key = None
        self.selected_trial_url = None
        self.claimed_any = False
        self.claimed_creator_keys = set()
        self.profile_attempted = set()

    def compose(self) -> ComposeResult:
        with Container(id="trial_shell"):
            with Vertical(id="trial_left"):
                with Horizontal(id="trial_topbar"):
                    yield Button("< SUBSCRIPTIONS", id="trial_back")
                    yield Button("RELOAD TXT", id="trial_refresh")
                    yield Input(
                        placeholder="Search name, username or creator ID...",
                        id="trial_search",
                    )
                yield Label("Trial source", id="trial_source")
                yield Label("Loading links from TXT...", id="trial_stats")
                yield DataTable(id="trial_table", zebra_stripes=True)
                with Horizontal(id="trial_pager"):
                    yield Button("< PREV", id="trial_prev")
                    yield Label("Page 1 / 1", id="trial_page")
                    yield Button("NEXT >", id="trial_next")

            with Vertical(id="trial_right"):
                yield Label("FREE TRIAL DETAILS", classes="info_sub")
                yield Static(trial_avatar_placeholder(), id="trial_avatar")
                yield Label("Select a creator", id="trial_name")
                yield Label("Creator ID: -", id="trial_meta")
                yield Label("Total duration: -", id="trial_duration")
                yield Label("AVAILABLE TRIALS", classes="info_sub")
                yield Select([], prompt="Select a trial", id="trial_picker")
                yield Label(
                    "Multiple codes stay grouped here. Select one to extend the subscription.",
                    id="trial_hint",
                )
                with Horizontal(id="trial_actions"):
                    yield Button("CHECK + SUBSCRIBE", id="trial_claim", disabled=True)
                    yield Button("CLOSE", id="trial_close")
                yield Log(id="trial_activity")

    def on_mount(self):
        table = self.query_one("#trial_table", DataTable)
        table.cursor_type = "row"
        table.add_column("Photo", key="photo", width=12)
        table.add_column("Creator", key="creator", width=25)
        table.add_column("ID", key="creator_id", width=12)
        table.add_column("Trials", key="trial_count", width=8)
        table.add_column("Total", key="total_days", width=18)

        try:
            source = trial_links_path()
            self.query_one("#trial_source", Label).update(f"Source: {source}")
            self._reload_catalog_from_txt()
            self._log(
                "TXT loaded. A trial is checked only when CHECK + SUBSCRIBE is pressed."
            )
        except Exception as exc:
            self._set_status(f"Cannot load trials: {exc}")
            self._log(f"ERROR: {exc}")


    def _reload_catalog_from_txt(self):
        urls = trial_load_urls()
        self.total_txt_links = len(urls)
        cached = trial_load_cache()
        scraped_metadata = trial_load_scraped_metadata()
        catalog = {}
        for url in urls:
            parsed = trial_parse_url(url)
            old = cached.get(url)
            old = old if isinstance(old, dict) else {}
            scraped = scraped_metadata.get(url)
            scraped = scraped if isinstance(scraped, dict) else {}
            username = str(
                old.get("username")
                or parsed.get("username")
                or scraped.get("username")
                or ""
            ).lower()
            catalog[url] = {
                "url": url,
                "code": parsed.get("code", ""),
                "valid": None,
                "checked_at": 0,
                "days": 0,
                "user_id": str(old.get("user_id") or ""),
                "username": username,
                "name": str(
                    old.get("name") or scraped.get("name") or username
                ),
                "avatar": str(
                    old.get("avatar")
                    or scraped.get("avatar")
                    or scraped.get("linkPhoto")
                    or ""
                ),
                "already_subscribed": False,
            }
        self.catalog = catalog
        self._drop_subscribed_from_catalog()
        self._rebuild_groups()
        self._refresh_table(load_avatars=True)
        self._update_trial_status()

    def _update_trial_status(self):
        hidden = max(0, self.total_txt_links - len(self.catalog))
        self._set_status(
            f"TXT: {self.total_txt_links} trial links | displayed: "
            f"{len(self.catalog)} links grouped into {len(self.groups)} creators | "
            f"{hidden} subscribed hidden"
        )

    def _log(self, message):
        try:
            self.query_one("#trial_activity", Log).write_line(f"[*] {message}")
        except Exception:
            pass

    def _set_status(self, message):
        try:
            self.query_one("#trial_stats", Label).update(message)
        except Exception:
            pass

    def _drop_subscribed_from_catalog(self):
        # Permetti i trial anche se già abbonato: OnlyFans aggiunge giorni gratis!
        pass

    def _rebuild_groups(self):
        grouped = {}
        for record in self.catalog.values():
            username = str(record.get("username", "")).lower()
            user_id = str(record.get("user_id", ""))
            key = username or user_id
            if not key:
                continue
            group = grouped.setdefault(
                key,
                {
                    "key": key,
                    "user_id": user_id or "-",
                    "username": username,
                    "name": record.get("name") or username,
                    "avatar": record.get("avatar") or "",
                    "trials": [],
                },
            )
            group["trials"].append(record)
            if user_id:
                group["user_id"] = user_id
            if record.get("avatar"):
                group["avatar"] = record["avatar"]
            if record.get("name"):
                group["name"] = record["name"]

        for group in grouped.values():
            group["trials"].sort(
                key=lambda item: (-int(item.get("days", 0)), item.get("code", ""))
            )
            known_days = [
                int(item.get("days", 0) or 0)
                for item in group["trials"]
                if int(item.get("days", 0) or 0) > 0
            ]
            group["total_days"] = sum(known_days)
            group["known_durations"] = len(known_days)
        self.groups = sorted(
            grouped.values(),
            key=lambda item: (item.get("name", "").lower(), item.get("username", "")),
        )

    def _filtered_groups(self):
        search = self.query_one("#trial_search", Input).value.strip().lower()
        if not search:
            return self.groups
        return [
            group
            for group in self.groups
            if search in group.get("username", "").lower()
            or search in group.get("name", "").lower()
            or search in str(group.get("user_id", "")).lower()
        ]

    def _refresh_table(self, load_avatars=False):
        table = self.query_one("#trial_table", DataTable)
        filtered = self._filtered_groups()
        page_count = max(1, (len(filtered) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        self.current_page = max(0, min(self.current_page, page_count - 1))
        start = self.current_page * self.PAGE_SIZE
        self.visible_groups = filtered[start : start + self.PAGE_SIZE]
        table.clear()

        for group in self.visible_groups:
            creator_text = Text()
            creator_text.append(f"@{group['username']}\n", style="bold #ebbcba")
            creator_text.append(str(group.get("name") or ""), style="#9ccfd8")
            table.add_row(
                trial_avatar_placeholder(small=True),
                creator_text,
                str(group.get("user_id") or "-"),
                str(len(group["trials"])),
                (
                    trial_format_days(group.get("total_days", 0))
                    if group.get("known_durations") == len(group["trials"])
                    else "Check on click"
                ),
                key=str(group["key"]),
                height=5,
            )

        self.query_one("#trial_page", Label).update(
            f"Page {self.current_page + 1} / {page_count}  -  {len(filtered)} creators"
        )
        self.query_one("#trial_prev", Button).disabled = self.current_page == 0
        self.query_one("#trial_next", Button).disabled = self.current_page >= page_count - 1

        if load_avatars and self.visible_groups:
            self.load_visible_avatars()

            self.load_visible_profiles()
    @work(thread=True, exclusive=True, group="trial-profiles")
    def load_visible_profiles(self):
        updates = []
        for group in list(self.visible_groups):
            username = str(group.get("username") or "").lower()
            if (
                not username
                or username in self.profile_attempted
                or (
                    group.get("user_id")
                    and group.get("user_id") != "-"
                    and group.get("avatar")
                )
            ):
                continue
            self.profile_attempted.add(username)
            first_url = (
                group.get("trials", [{}])[0].get("url")
                if group.get("trials")
                else f"https://onlyfans.com/{username}"
            )
            status, profile = trial_get_profile(username, first_url)
            if status == 200 and isinstance(profile, dict):
                updates.append((username, profile))
        if updates:
            self.app.call_from_thread(self._profiles_ready, updates)

    def _profiles_ready(self, updates):
        for username, profile in updates:
            thumbs = profile.get("avatarThumbs")
            thumbs = thumbs if isinstance(thumbs, dict) else {}
            if (
                profile.get("subscribedBy")
                and not profile.get("subscribedByExpire", False)
            ):
                self.subscribed_usernames.add(username)
            for record in self.catalog.values():
                if str(record.get("username") or "").lower() != username:
                    continue
                record["user_id"] = str(
                    profile.get("id") or record.get("user_id") or ""
                )
                record["name"] = str(
                    profile.get("name")
                    or profile.get("displayName")
                    or record.get("name")
                    or username
                )
                record["avatar"] = str(
                    thumbs.get("c144")
                    or profile.get("avatar")
                    or thumbs.get("c50")
                    or record.get("avatar")
                    or ""
                )
        self._drop_subscribed_from_catalog()
        self._rebuild_groups()
        self._refresh_table(load_avatars=True)
        self._update_trial_status()
        if self.selected_group_key:
            self._show_group(self.selected_group_key)

    @work(thread=True, exclusive=True, group="trial-avatars")
    def load_visible_avatars(self):
        for group in list(self.visible_groups):
            avatar_url = group.get("avatar")
            if not avatar_url:
                continue
            avatar = trial_render_avatar(avatar_url, size=5)
            self.app.call_from_thread(
                self._avatar_ready, str(group["key"]), avatar
            )

    def _avatar_ready(self, group_key, avatar):
        try:
            self.query_one("#trial_table", DataTable).update_cell(
                group_key, "photo", avatar, update_width=False
            )
        except Exception:
            pass
        if self.selected_group_key == group_key:
            self.query_one("#trial_avatar", Static).update(
                trial_render_avatar(
                    next(
                        (
                            group.get("avatar")
                            for group in self.groups
                            if str(group["key"]) == group_key
                        ),
                        "",
                    ),
                    size=8,
                )
            )

    def _show_group(self, group_key):
        group = next(
            (item for item in self.groups if str(item["key"]) == str(group_key)),
            None,
        )
        if not group:
            self._clear_detail()
            return
        self.selected_group_key = str(group["key"])
        self.query_one("#trial_name", Label).update(
            f"{group.get('name') or group['username']}  (@{group['username']})"
        )
        self.query_one("#trial_meta", Label).update(
            f"Creator ID: {group.get('user_id') or '-'} | "
            f"Available codes: {len(group['trials'])}"
        )
        known_count = int(group.get("known_durations", 0))
        if known_count == len(group["trials"]):
            duration_text = trial_format_days(group.get("total_days", 0))
        elif known_count:
            duration_text = (
                f"{trial_format_days(group.get('total_days', 0))} known; "
                f"{len(group['trials']) - known_count} to check"
            )
        else:
            duration_text = "check when you subscribe"
        self.query_one("#trial_duration", Label).update(
            f"Total duration: {duration_text}"
        )
        options = []
        for record in group["trials"]:
            code = record.get("code", "")
            options.append(
                (
                    (
                        trial_format_days(record.get("days", 0))
                        if int(record.get("days", 0) or 0) > 0
                        else "Not checked"
                    ) + "  |  "
                    f"{code[:10]}...{code[-5:]}",
                    record["url"],
                )
            )
        picker = self.query_one("#trial_picker", Select)
        picker.set_options(options)
        self.selected_trial_url = options[0][1] if options else None
        if self.selected_trial_url:
            picker.value = self.selected_trial_url
        self.query_one("#trial_claim", Button).disabled = not bool(options)
        self.query_one("#trial_avatar", Static).update(trial_avatar_placeholder())
        if group.get("avatar"):
            self.load_detail_avatar(group.get("avatar"), str(group["key"]))

    def _clear_detail(self):
        self.selected_group_key = None
        self.selected_trial_url = None
        self.query_one("#trial_name", Label).update("Select a creator")
        self.query_one("#trial_meta", Label).update("Creator ID: -")
        self.query_one("#trial_duration", Label).update("Total duration: -")
        self.query_one("#trial_picker", Select).set_options([])
        self.query_one("#trial_claim", Button).disabled = True
        self.query_one("#trial_avatar", Static).update(trial_avatar_placeholder())

    @work(thread=True, exclusive=True, group="trial-detail-avatar")
    def load_detail_avatar(self, avatar_url, group_key):
        avatar = trial_render_avatar(avatar_url, size=8)
        if self.selected_group_key == group_key:
            self.app.call_from_thread(
                self.query_one("#trial_avatar", Static).update, avatar
            )

    @on(DataTable.RowSelected, "#trial_table")
    def creator_selected(self, event):
        self._show_group(str(event.row_key.value))

    @on(Input.Changed, "#trial_search")
    def search_changed(self):
        self.current_page = 0
        self._refresh_table(load_avatars=True)

    @on(Select.Changed, "#trial_picker")
    def trial_changed(self, event):
        if event.value is not Select.BLANK:
            self.selected_trial_url = str(event.value)

    @on(Button.Pressed, "#trial_prev")
    def previous_page(self):
        self.current_page = max(0, self.current_page - 1)
        self._refresh_table(load_avatars=True)

    @on(Button.Pressed, "#trial_next")
    def next_page(self):
        self.current_page += 1
        self._refresh_table(load_avatars=True)

    @on(Button.Pressed, "#trial_refresh")
    def refresh_trials_button(self):
        self.profile_attempted.clear()
        self._reload_catalog_from_txt()
        self._log("TXT reloaded. No trial validity checks were sent.")

    def action_refresh_trials(self):
        self.refresh_trials_button()

    @on(Button.Pressed, "#trial_claim")
    def prepare_claim(self):
        if not self.selected_trial_url:
            return
        self.query_one("#trial_claim", Button).disabled = True
        self._log("Checking selected trial immediately before subscription...")
        self.verify_before_claim(self.selected_trial_url)

    @work(thread=True, exclusive=True, group="trial-preclaim")
    def verify_before_claim(self, url):
        status, payload, error = trial_check_url(url)
        if status == 200:
            record = trial_record_from_check(url, payload)
            record_key = str(record.get("username") or record.get("user_id") or "").lower()
            if (
                record.get("already_subscribed")
                and record_key not in self.claimed_creator_keys
            ):
                self.app.call_from_thread(self._already_subscribed, url, record)
            else:
                self.app.call_from_thread(
                    self._open_claim_confirmation, url, record
                )
        elif int(status or 0) in (400, 404, 410) and trial_response_is_definitive_invalid(
            status, payload, error
        ):
            trial_remove_url(url, reason="invalid")
            trial_delete_cached_url(url)
            self.app.call_from_thread(self._invalid_before_claim, url)
        else:
            safe_error = (
                trial_inconclusive_400_message(error, payload)
                if status == 400
                else error
            )
            self.app.call_from_thread(
                self._claim_check_failed, status, safe_error
            )

    def _open_claim_confirmation(self, url, record):
        self.catalog[url] = record
        group_key = str(record.get("username") or record.get("user_id") or "").lower()
        self._rebuild_groups()
        self._refresh_table(load_avatars=True)
        if group_key:
            self._show_group(group_key)
        self.selected_trial_url = url
        try:
            self.query_one("#trial_picker", Select).value = url
        except Exception:
            pass
        code = record.get("code", "")
        self.app.push_screen(
            TrialClaimConfirmScreen(
                record.get("name") or record.get("username") or "Creator",
                record.get("username") or "unknown",
                record.get("days", 0),
                code,
            ),
            self._claim_confirmation_result,
        )

    def _claim_confirmation_result(self, confirmed):
        if confirmed and self.selected_trial_url:
            self._log("Confirmation received. Sending trial claim...")
            self.claim_selected_trial(self.selected_trial_url)
        else:
            self.query_one("#trial_claim", Button).disabled = False
            self._log("Subscription cancelled.")

    @work(thread=True, exclusive=True, group="trial-claim")
    def claim_selected_trial(self, url):
        status, payload, error = trial_claim_url(url)
        if status == 200:
            trial_delete_cached_url(url)
            self.app.call_from_thread(self._claim_succeeded, url, payload)
        elif int(status or 0) in (400, 404, 410) and trial_response_is_definitive_invalid(
            status, payload, error
        ):
            trial_remove_url(url, reason="invalid")
            trial_delete_cached_url(url)
            self.app.call_from_thread(self._invalid_before_claim, url)
        else:
            safe_error = (
                trial_inconclusive_400_message(error, payload)
                if status == 400
                else error
            )
            self.app.call_from_thread(self._claim_failed, status, safe_error)

    def _claim_succeeded(self, url, payload):
        self.claimed_any = True
        self.total_txt_links = max(0, self.total_txt_links - 1)
        self.catalog.pop(url, None)
        self._rebuild_groups()
        expire_date = (
            payload.get("user", {}).get("subscribedByExpireDate")
            if isinstance(payload, dict)
            else None
        )
        self._log(
            "SUBSCRIBED successfully"
            + (f" - expires {expire_date}" if expire_date else "")
        )
        previous_key = self.selected_group_key
        if previous_key:
            self.claimed_creator_keys.add(previous_key)
        self._refresh_table(load_avatars=True)
        self._update_trial_status()
        if previous_key and any(
            str(group["key"]) == previous_key for group in self.groups
        ):
            self._show_group(previous_key)
        else:
            self._clear_detail()
        self.query_one("#trial_claim", Button).disabled = not bool(
            self.selected_trial_url
        )

    def _already_subscribed(self, url, record=None):
        record = record or self.catalog.get(url, {})
        username = str(record.get("username", "")).lower()
        if username:
            self.subscribed_usernames.add(username)
        self._drop_subscribed_from_catalog()
        self._rebuild_groups()
        self._refresh_table(load_avatars=True)
        self._update_trial_status()
        self._clear_detail()
        self._log("Creator hidden because this account is already subscribed.")

    def _invalid_before_claim(self, url):
        self.catalog.pop(url, None)
        self.total_txt_links = max(0, self.total_txt_links - 1)
        self._rebuild_groups()
        self._refresh_table(load_avatars=True)
        self._update_trial_status()
        self._show_group(self.selected_group_key) if self.selected_group_key else None
        self.query_one("#trial_claim", Button).disabled = not bool(
            self.selected_trial_url
        )
        self._log("Trial is no longer valid: removed from TXT and interface.")

    def _claim_check_failed(self, status, error):
        self.query_one("#trial_claim", Button).disabled = False
        self._log(f"Check failed (HTTP {status or '-'}): {error or 'unknown error'}")

    def _claim_failed(self, status, error):
        self.query_one("#trial_claim", Button).disabled = False
        self._log(f"Claim failed (HTTP {status or '-'}): {error or 'unknown error'}")

    @on(Button.Pressed, "#trial_back")
    @on(Button.Pressed, "#trial_close")
    def close_trials(self):
        self.action_back()

    def action_back(self):
        self.app.pop_screen()
        if self.claimed_any:
            try:
                self.app.refresh_list()
            except Exception:
                pass

class OnlySnapTUI(App):
    BINDINGS = [
        ("f2", "settings", "Settings"),
        ("f5", "refresh_creators", "Creators"),
        ("f6", "toggle_scan", "Rescan"),
        ("f8", "start_download", "Start"),
        ("f9", "stop_download", "Stop"),
    ]
    CSS = """
    Screen { layout: horizontal; background: #191724; color: #e0def4; }
    #sidebar {
        width: 40%; min-width: 35; height: 100%; padding: 0 1;
        background: #1f1d2e; border-right: heavy #ebbcba;
    }
    .info_sub { color: #f6c177; text-style: bold; }
    Input, SelectCurrent { border: solid #c4a7e7; background: #26233a; color: #e0def4; }
    #users_table { height: 1fr; min-height: 3; border: none; background: #1f1d2e; color: #9ccfd8; }
    #main_panel { width: 1fr; height: 100%; padding: 0 1; }
    #info_box { background: #26233a; border: solid #c4a7e7; padding: 0 1; height: auto; }
    #lbl_user { color: #ebbcba; text-style: bold; }
    #lbl_status { color: #9ccfd8; }
    #progress_bar { width: 100%; height: 1; }
    #force_full_scan { width: 100%; height: auto; }
    #buttons_container { height: auto; }
    #buttons_container Button { width: 1fr; min-width: 1; }
    #btn_dl { background: #31748f; color: #e0def4; margin-right: 1; }
    #btn_stop { background: #eb6f92; color: #e0def4; }
    #btn_refresh { width: 100%; background: #c4a7e7; color: #191724; }
    #bottom_buttons { height: 1; }
    #bottom_buttons Button {
        width: 1fr; min-width: 1; height: 1; padding: 0;
        border: none; color: #191724; text-style: bold;
    }
    #btn_settings { margin-right: 1; background: #9ccfd8; }
    #btn_trials { margin-right: 1; background: #f6c177; }
    #btn_telegram { background: #28a8ea; }
    #log_console {
        width: 100%; height: 1fr; min-height: 3; border: solid #ebbcba;
        background: #191724; overflow-y: scroll; scrollbar-color: #ebbcba #191724;
    }
    """

    def compose(self) -> ComposeResult:
        from textual.widgets import Checkbox

        with Container(id="sidebar"):
            yield Label("CREATORS", classes="info_sub")
            yield Input(placeholder="Search creators...", id="search_input")
            yield Select([("All memberships", "all"), ("Paid", "Paid"), ("Free", "Free"), ("Trial", "Trial")],
                         value="all", allow_blank=False, id="filter_type")
            yield DataTable(id="users_table")
            yield Button("Refresh creators", id="btn_refresh")
            with Horizontal(id="bottom_buttons"):
                yield Button("Settings", id="btn_settings")
                yield Button("Trials", id="btn_trials")
                yield Button("Telegram", id="btn_telegram")

        with Container(id="main_panel"):
            with Vertical(id="info_box"):
                yield Label("Select a creator and press Enter", id="lbl_user", markup=False)
                yield Label("Status: Waiting", id="lbl_status", markup=False)
            yield ProgressBar(total=100, show_eta=False, id="progress_bar")
            yield Checkbox("Rescan all posts once", id="force_full_scan", disabled=True)
            with Horizontal(id="buttons_container"):
                yield Button("Start download", id="btn_dl", disabled=True)
                yield Button("Stop", id="btn_stop", disabled=True)
            yield Log(id="log_console", auto_scroll=True)
        yield Footer()

    def on_mount(self):
        self.title = f"OnlySnap TUI v{CURRENT_VERSION}"
        self._creator_screen = self.screen
        self._ui_thread = threading.get_ident()
        self._refreshing_creators = self._downloading = False
        self.selected_username = None
        self._selected_id = None
        self.all_subs = load_from_cache() or []
        table = self.query_one("#users_table")
        table.cursor_type = "row"
        table.add_columns("Username", "Type")
        self.update_table()
        if self.all_subs:
            self.log_msg(f"Loaded {len(self.all_subs)} cached creators.")
        self.refresh_list()
        self.run_worker(self.check_updates, thread=True)

    def check_action(self, action, parameters):
        # The app's shortcuts must not start work behind a settings or trial screen.
        if action in {"settings", "refresh_creators", "toggle_scan", "start_download", "stop_download"}:
            return self.screen is getattr(self, "_creator_screen", None)
        return super().check_action(action, parameters)

    def log_msg(self, text):
        if threading.get_ident() != self._ui_thread:
            self.call_from_thread(self.log_msg, text)
            return
        from textwrap import wrap

        log = self._creator_screen.query_one("#log_console")
        width = max(20, (log.content_size.width or 40) - 2)
        for line in str(text).splitlines():
            for part in wrap(line, width, initial_indent="* ", subsequent_indent="  "):
                log.write_line(part)

    def refresh_list(self):
        if self._refreshing_creators or self._downloading:
            return
        self._refreshing_creators = True
        self._creator_screen.query_one("#btn_refresh").disabled = True
        self.log_msg("Refreshing subscriptions...")
        self._fetch_creators()

    @work(thread=True, group="creator-list")
    def _fetch_creators(self):
        try:
            creators = fetch_and_cache_subs()
        except Exception as exc:
            self.call_from_thread(self._finish_refresh, None, type(exc).__name__)
        else:
            self.call_from_thread(self._finish_refresh, creators)

    def _finish_refresh(self, creators, error=None):
        self._refreshing_creators = False
        self._creator_screen.query_one("#btn_refresh").disabled = self._downloading
        if creators is None:
            self.log_msg(f"Could not refresh creators ({error}). Keeping the previous list. Press F5 to retry.")
            return
        self.all_subs = creators
        # A background refresh can finish while a cached creator is syncing.
        # Keep that target fixed until reset_ui applies the latest list.
        if not self._downloading:
            self.update_table()
        self.log_msg(f"Synced {len(self.all_subs)} creators.")

    def update_table(self):
        if not hasattr(self, "_creator_screen") or self._downloading:
            return
        query = self._creator_screen.query_one
        table = query("#users_table")
        search = query("#search_input").value.strip().casefold()
        membership = query("#filter_type").value
        table.clear()
        self._visible_creators = {}
        for sub in self.all_subs:
            name = sub.get("username") or ""
            tier = sub.get("type", "Paid")
            if not name or name in self._visible_creators or search not in name.casefold():
                continue
            if membership != "all" and membership != tier:
                continue
            self._visible_creators[name] = str(sub["id"])
            table.add_row(name, tier, key=name)
            if name == self.selected_username and self._visible_creators[name] == self._selected_id:
                table.move_cursor(row=len(self._visible_creators) - 1, animate=False)
        if self.selected_username and self._visible_creators.get(self.selected_username) != self._selected_id:
            self.selected_username = self._selected_id = None
            query("#lbl_user").update("Select a creator and press Enter")
            query("#force_full_scan").value = False
        query("#btn_dl").disabled = query("#force_full_scan").disabled = not self.selected_username

    def check_updates(self):
        check_for_update(self.log_msg)

    @on(Input.Changed, "#search_input")
    @on(Select.Changed, "#filter_type")
    def on_filter_change(self):
        self.update_table()

    @on(DataTable.RowSelected, "#users_table")
    def user_selected(self, event):
        name = event.row_key.value
        if self._downloading or name not in self._visible_creators:
            return
        if self.selected_username != name:
            self.query_one("#force_full_scan").value = False
        self.selected_username = name
        self._selected_id = self._visible_creators[name]
        self.query_one("#progress_bar").update(total=100, progress=0)
        self.query_one("#lbl_status").update("Status: Waiting")
        self.query_one("#lbl_user").update(f"Target: @{name}")
        self.query_one("#btn_dl").disabled = self.query_one("#force_full_scan").disabled = False
        self.log_msg(f"Selected: {name}")

    def action_toggle_scan(self):
        scan = self.query_one("#force_full_scan")
        if not scan.disabled:
            scan.value = not scan.value

    def _lock_download(self, running):
        self._downloading = running
        for key in ("search_input", "filter_type", "users_table", "btn_settings", "btn_trials"):
            self.query_one("#" + key).disabled = running
        self.query_one("#btn_refresh").disabled = running or self._refreshing_creators
        self.query_one("#btn_stop").disabled = not running
        self.query_one("#btn_dl").disabled = self.query_one("#force_full_scan").disabled = running or not self.selected_username

    @on(Button.Pressed, "#btn_dl")
    def action_start_download(self):
        global _global_stop
        if self._downloading or not self.selected_username:
            return
        _global_stop = False
        self.query_one("#log_console").clear()
        self.query_one("#progress_bar").update(total=100, progress=0)
        self.query_one("#lbl_status").update("Status: Analyzing...")
        self.downloader = DownloadManager(self.log_msg)
        scan = self.query_one("#force_full_scan")
        self.downloader.force_full_scan = scan.value
        scan.value = False
        self._lock_download(True)
        self.run_worker(self.download_task, thread=True, group="download")

    @on(Button.Pressed, "#btn_refresh")
    def action_refresh_creators(self):
        self.refresh_list()

    @on(Button.Pressed, "#btn_settings")
    def action_settings(self):
        if not self._downloading:
            self.push_screen(SettingsScreen())

    @on(Button.Pressed, "#btn_trials")
    def open_free_trials(self):
        subscriptions = self.all_subs
        mode = trial_requested_ui_mode()
        if mode == "tui":
            self.log_msg("Opening Free Trials in terminal mode.")
            self.push_screen(FreeTrialsScreen(subscriptions))
            return

        try:
            from OnlyFansTrialsWeb import (
                graphical_session_available,
                launch_free_trials_web,
            )

            if mode == "auto" and not graphical_session_available():
                self.log_msg(
                    "Headless Linux session detected: using terminal Free Trials."
                )
                self.push_screen(FreeTrialsScreen(subscriptions))
                return

            callbacks = {
                "load_urls": trial_load_urls,
                "load_cache": trial_load_cache,
                "load_metadata": trial_load_scraped_metadata,
                "save_cache": trial_save_cache,
                "parse_url": trial_parse_url,
                "get_profile": trial_get_profile,
                "check_url": trial_check_url,
                "claim_url": trial_claim_url,
                "is_definitive_invalid": trial_response_is_definitive_invalid,
                "classify_400": trial_classify_400,
                "format_400_message": trial_inconclusive_400_message,
                "record_from_check": trial_record_from_check,
                "remove_url": trial_remove_url,
                "delete_cached_url": trial_delete_cached_url,
                "fetch_avatar": trial_fetch_avatar_bytes,
            }
            handle, opened = launch_free_trials_web(
                callbacks,
                subscriptions=subscriptions,
                open_browser=True,
            )
            if opened:
                self.log_msg(
                    "Free Trials opened in the local browser with full photos."
                )
            elif mode == "auto":
                self.log_msg(
                    "No graphical browser found: using terminal Free Trials."
                )
                self.push_screen(FreeTrialsScreen(subscriptions))
            else:
                self.log_msg(f"Open this local URL: {handle.url}")
        except Exception as exc:
            self.log_msg(f"Web Free Trials unavailable: {exc}")
            self.log_msg("Falling back to terminal mode.")
            self.push_screen(FreeTrialsScreen(subscriptions))

    @on(Button.Pressed, "#btn_telegram")
    def open_telegram(self):
        try:
            webbrowser.open("https://t.me/OnlySnap0")
        except:
            pass

    def download_task(self):
        try:
            def update_ui(curr, total, msg):
                self.call_from_thread(self.update_progress, curr, total, msg)
            self.downloader.run_mass_download(self.selected_username, update_ui)
        except Exception as exc:
            self.downloader.failure_summary = f"Download failed ({type(exc).__name__})."
            self.log_msg(self.downloader.failure_summary)
        finally:
            self.call_from_thread(self.reset_ui)

    def update_progress(self, curr, total, msg):
        self.query_one("#progress_bar").update(total=max(1, total), progress=curr)
        self.query_one("#lbl_status").update(f"{msg} - Files: {curr}/{total}")

    def reset_ui(self):
        self._lock_download(False)
        self.update_table()
        if self.downloader.stop_requested:
            status = "Stopped by user"
        elif getattr(self.downloader, "failure_summary", ""):
            status = "Incomplete"
        else:
            status = "Completed"
        self.query_one("#lbl_status").update(f"Status: {status}")
        self.query_one("#log_console").scroll_end(animate=False, force=True, immediate=True)

    @on(Button.Pressed, "#btn_stop")
    def action_stop_download(self):
        global _global_stop
        if self._downloading and not self.downloader.stop_requested:
            self.downloader.stop_requested = True
            _global_stop = True
            self.query_one("#btn_stop").disabled = True
            self.query_one("#lbl_status").update("Status: Stopping...")
            self.log_msg("Stopping requested...")


if system == "Windows":
    ctypes.windll.kernel32.SetConsoleTitleW("OnlySnap") #Title Application Windows
elif system == "Darwin":
    sys.stdout.write(f"\x1b]2;{'OnlySnap'}\x07") #Title Application MAC
    sys.stdout.flush()
else:
    sys.stdout.write(f"\033]0;{'OnlySnap'}\a") #Title Application Linux
    sys.stdout.flush()

# api info
URL = "https://onlyfans.com"
API_URL = "/api2/v2"
APP_TOKEN = "33d57ade8c02dbc5a333db99ff9ae26a"
# Large creators' post pages can take 10-30+ seconds to arrive. Keep normal
# API calls fast, but allow post collections the time they actually need.
POST_PAGE_TIMEOUT = 90

# Signing rules extracted from the matching official web-client revision.  The
# public dynamic-rules mirror can lag behind a client rollout, so prefer this
# revision-matched fallback when Auth.json was captured from that build.
CAPTURED_DYNAMIC_RULESETS = {
    "202609171554-a5a528bc87": {
        "static_param": "1n9nB8zA91Eo8Ku4rnPbwTKf81YB9cOp",
        "format": "65335:{}:{:x}:6aac0d65",
        # Only the sum is significant; duplicate indexes are intentional.
        "checksum_indexes": [
            2, 2, 3, 4, 4, 4, 6, 6, 7, 8, 9, 10, 13, 13, 15, 15,
            16, 16, 17, 19, 20, 20, 22, 24, 25, 25, 26, 28, 30, 33,
            37, 39,
        ],
        "checksum_constant": 148,
        "app_token": APP_TOKEN,
    },
    "202612221514-55f128706a": {
        "static_param": "K0uTqWktokZMEB3fKr8gxUYJ2uKFPddt",
        "format": "70042:{}:{:x}:6b2a93ea",
        # Only the sum is significant; duplicate indexes are intentional.
        "checksum_indexes": [
            1, 2, 2, 3, 5, 6, 6, 8, 9, 11, 15, 18, 19, 19,
            20, 21, 23, 24, 26, 28, 28, 30, 31, 31, 33, 34, 37,
            38, 38, 38, 38, 38,
        ],
        "checksum_constant": -60,
        "app_token": APP_TOKEN,
    },
}
DYNAMIC_RULES_URL = (
    "https://raw.githubusercontent.com/"
    "DATAHOARDERS/dynamic-rules/main/onlyfans.json"
)
# The web client fetches x-hash from /hash/?u=<user-id> (10s cache) without
# credentials. A saved x-hash is bound to the client IP at fetch time; sending
# an old one makes OnlyFans sign CDN URLs for the previous IP, so CloudFront
# rejects them with HTTP 403.
# x-bc is different: the web client fetches /key/ once, stores it in
# localStorage ("bcTokenSha") and mirrors it in the fp cookie, then reuses it
# on every request. It is part of the saved session identity; replacing it
# with a new /key/ token makes OnlyFans reject the session with HTTP 400
# code 301 "Wrong user." and invalidate the browser login.
CDN_HASH_URL = "https://cdn2.onlyfans.com/hash/"
CDN_KEY_URL = "https://cdn2.onlyfans.com/key/"
CDN_HASH_TTL = 10.0
CDN_KEY_TTL = 600.0

# user info from /users/me
USER_INFO = {}

# target profile
PROFILE = ""
# profile data from /users/<profile>
PROFILE_INFO = {}
PROFILE_ID = ""

def clean_up_empty_folder(folder_path):
    try:
        if os.path.exists(folder_path) and os.path.isdir(folder_path):
            if not os.listdir(folder_path):
                os.rmdir(folder_path)
    except Exception:
        pass

def assure_dir(path):
    if not os.path.isdir(path):
        os.makedirs(path, exist_ok=True)


def cleanup_stale_download_temps(
    profile_root,
    allowed_profiles_root,
    retention_days=TEMP_RETENTION_DAYS,
):
    """Remove only abandoned downloader state contained by one profile."""
    result = {"files": 0, "dirs": 0, "bytes": 0, "kept": 0, "errors": 0}

    try:
        allowed_root = os.path.realpath(os.path.abspath(allowed_profiles_root))
        cleanup_root = os.path.realpath(os.path.abspath(profile_root))
        if (
            cleanup_root == allowed_root
            or os.path.commonpath([cleanup_root, allowed_root]) != allowed_root
            or not os.path.isdir(cleanup_root)
        ):
            return result
    except (OSError, ValueError):
        return result

    cutoff = time.time() - (max(float(retention_days), 0) * 86400)
    temp_prefixes = ("temp_dl_", "temp_mux_")

    def is_safe_candidate(candidate):
        try:
            resolved = os.path.realpath(os.path.abspath(candidate))
            return (
                resolved != cleanup_root
                and os.path.commonpath([resolved, cleanup_root]) == cleanup_root
            )
        except (OSError, ValueError):
            return False

    def get_latest_mtime_and_size(candidate):
        latest_mtime = os.path.getmtime(candidate)
        total_size = os.path.getsize(candidate) if os.path.isfile(candidate) else 0
        if os.path.isdir(candidate):
            for current_root, dir_names, file_names in os.walk(
                candidate,
                topdown=True,
                followlinks=False,
            ):
                for name in dir_names + file_names:
                    nested = os.path.join(current_root, name)
                    try:
                        latest_mtime = max(latest_mtime, os.path.getmtime(nested))
                        if os.path.isfile(nested):
                            total_size += os.path.getsize(nested)
                    except OSError:
                        continue
        return latest_mtime, total_size

    for current_root, dir_names, file_names in os.walk(
        cleanup_root,
        topdown=True,
        followlinks=False,
    ):
        for dir_name in list(dir_names):
            if not dir_name.lower().startswith(temp_prefixes):
                continue

            # Never descend into downloader state, whether retained or removed.
            dir_names.remove(dir_name)
            candidate = os.path.join(current_root, dir_name)
            if not is_safe_candidate(candidate) or os.path.islink(candidate):
                result["kept"] += 1
                continue

            try:
                latest_mtime, total_size = get_latest_mtime_and_size(candidate)
                if latest_mtime >= cutoff:
                    result["kept"] += 1
                    continue
                shutil.rmtree(candidate)
                result["dirs"] += 1
                result["bytes"] += total_size
            except OSError:
                result["errors"] += 1
                logging.exception("Unable to remove stale temp folder: %s", candidate)

        for file_name in file_names:
            lowered = file_name.lower()
            if not (lowered.endswith(".part") or lowered.endswith(".part.mp4")):
                continue

            candidate = os.path.join(current_root, file_name)
            if not is_safe_candidate(candidate) or os.path.islink(candidate):
                result["kept"] += 1
                continue

            try:
                latest_mtime, total_size = get_latest_mtime_and_size(candidate)
                if latest_mtime >= cutoff:
                    result["kept"] += 1
                    continue
                os.remove(candidate)
                result["files"] += 1
                result["bytes"] += total_size
            except OSError:
                result["errors"] += 1
                logging.exception("Unable to remove stale partial file: %s", candidate)

    logging.info(
        "Temporary download cleanup: root=%s files=%s dirs=%s kept=%s errors=%s bytes=%s",
        cleanup_root,
        result["files"],
        result["dirs"],
        result["kept"],
        result["errors"],
        result["bytes"],
    )
    return result

def create_auth():
    import shutil
    current_dir = os.path.dirname(os.path.abspath(__file__))
    auth_file_path = os.path.join(current_dir, "Configs", "OnlyFans", "Auth.json")
    example_path = auth_file_path + ".example"

    if not os.path.exists(auth_file_path):
        if os.path.exists(example_path):
            shutil.copyfile(example_path, auth_file_path)
            
    try:
        with open(auth_file_path) as f:
            ljson = json.load(f)
    except Exception:
        raise Exception("Missing Auth.json (Please configure it in Site/Configs/OnlyFans)")

    # Never forward the browser's Cloudflare cookies (__cf_bm/_cfuvid): they are
    # bound to the browser TLS/JS session and a copied value from a different
    # client stack can make Cloudflare answer 403. The API needs the OnlyFans
    # session cookies only.
    cookies = {
        "sess": ljson.get("sess"),
        "auth_id": ljson.get("user-id"),
        "st": ljson.get("st"),
        "lang": ljson.get("lang") or "en",
        "fp": ljson.get("fp"),
    }
    if ljson.get("csrf"):
        cookies["csrf"] = ljson["csrf"]
    
    cookie_str = "; ".join([f"{k}={v}" for k, v in cookies.items() if v])

    return {
        "Accept": "application/json, text/plain, */*",
        "User-Agent": ljson["user-agent"],
        "Accept-Encoding": "gzip, deflate",
        "Referer": "https://onlyfans.com/",
        "user-id": ljson["user-id"],
        # Keep the browser's stored bcTokenSha: rotating x-bc breaks the
        # session identity and causes "Wrong user." (400/301).
        "x-bc": ljson["x-bc"],
        "x-of-rev": ljson.get("x-of-rev", ""),
        # Deliberately do not load the saved x-hash: it expires and is tied to
        # the IP that fetched it. build_signed_headers refreshes it per request.
        "x-hash": "",
        "Cookie": cookie_str,
        "app-token": APP_TOKEN,
    }

def save_config(config):
    config_path = os.path.join(BASE_DIR, "Configs", "OnlyFans", "Config.json")
    write_catalog(config_path, config, indent=4)


def load_config():
    from OnlySnapSync import active_run
    current = active_run.get()
    if current is not None:
        return current.config
    config_path = os.path.join(BASE_DIR, "Configs", "OnlyFans", "Config.json")
    example_path = config_path + ".example"
    
    if not os.path.exists(config_path):
        if os.path.exists(example_path):
            shutil.copyfile(example_path, config_path)
            
    try:
        with open(config_path, encoding="utf-8") as f:
            config = json.load(f)
    except Exception:
        raise Exception("Missing Config.json (Please configure it in Site/Configs/OnlyFans)")
        
    return config

CONFIG = load_config()
NUM_THREADS = CONFIG["settings"].get("thread_workers_count", 5)
if type(NUM_THREADS) is not int or not 1 <= NUM_THREADS <= 20:
    NUM_THREADS = 5

def check_and_clear_cache_if_user_id_changed():
    """Keep the CLI entry point, but switch catalogs without deleting any files."""
    global CACHE_DIR, CACHE_FILE
    from OnlySnapAccountCache import catalog_directory

    site = os.path.dirname(os.path.abspath(__file__))
    CACHE_DIR = str(catalog_directory(site, globals().get("API_HEADER")))
    CACHE_FILE = os.path.join(CACHE_DIR, "subs_cache.json")

check_and_clear_cache_if_user_id_changed()

def convert_to_mp4(input_path):
    if not os.path.exists(input_path): return
    if input_path.endswith(".mp4"): return

    output_path = os.path.splitext(input_path)[0] + ".mp4"
    try:
        subprocess.run([FFMPEG_EXE, "-y", "-i", input_path, "-c", "copy", "-strict", "experimental", output_path],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
            os.remove(input_path)
    except Exception:
        pass

_api_sign_lock = threading.Lock()
_cdn_token_lock = threading.Lock()
_cdn_token_cache = {
    "hash": {"cache_key": "", "value": "", "expires": 0.0},
    "key": {"cache_key": "", "value": "", "expires": 0.0},
}
_profile_cache_lock = threading.RLock()
_trial_file_lock = threading.Lock()
_trial_cache_lock = threading.Lock()
_trial_avatar_lock = threading.Lock()
_trial_avatar_cache = {}


def _dynamic_rules_are_valid(rules):
    return isinstance(rules, dict) and all(
        key in rules
        for key in (
            "static_param",
            "format",
            "checksum_indexes",
            "checksum_constant",
        )
    )


def _captured_dynamic_rules(revision):
    rules = CAPTURED_DYNAMIC_RULESETS.get(revision)
    if not rules:
        return None
    result = dict(rules)
    # The x-of-rev header must describe the ruleset used to sign the request.
    result["x-of-rev"] = revision
    return result


def _revision_is_newer(candidate, current):
    return bool(candidate) and (not current or str(candidate) > str(current))


def load_dynamic_rules():
    """Pick a ruleset whose revision matches the header we will send.

    OnlyFans rejects requests signed with an outdated revision (403/400) and
    can invalidate the browser session afterwards. Captured rulesets are tied
    to a known x-of-rev; the public mirror often lags behind and does not
    declare a revision, so an undated mirror entry is never preferred over a
    captured ruleset. The saved Auth.json revision may also be older than the
    current web build, so the newest captured revision wins.
    """
    try:
        revision = str(API_HEADER.get("x-of-rev", "")).strip()
    except Exception:
        revision = ""
    captured_revisions = sorted(CAPTURED_DYNAMIC_RULESETS)
    newest_revision = captured_revisions[-1] if captured_revisions else ""

    # Saved headers from a newer web build than anything captured: accept only
    # a mirror entry that names that (or a newer) revision.
    if _revision_is_newer(revision, newest_revision):
        try:
            downloaded = requests.get(DYNAMIC_RULES_URL, timeout=5).json()
            if _dynamic_rules_are_valid(downloaded):
                downloaded_revision = str(downloaded.get("x-of-rev", "")).strip()
                if _revision_is_newer(downloaded_revision, newest_revision):
                    result = dict(downloaded)
                    result["x-of-rev"] = downloaded_revision
                    return result
        except Exception:
            pass

    if newest_revision:
        return _captured_dynamic_rules(newest_revision)

    # Kept for completeness if the bundled table is ever emptied.
    try:
        downloaded = requests.get(DYNAMIC_RULES_URL, timeout=5).json()
        if _dynamic_rules_are_valid(downloaded):
            result = dict(downloaded)
            if revision:
                result["x-of-rev"] = revision
            return result
    except Exception:
        pass
    return dict(next(reversed(CAPTURED_DYNAMIC_RULESETS.values())))


def _fetch_cdn_token(url):
    """Fetch a short-lived browser token from the unauthenticated CDN endpoint."""
    headers = {
        "User-Agent": str(API_HEADER.get("User-Agent") or "Mozilla/5.0"),
        "Accept": "*/*",
    }
    try:
        response = requests.get(url, headers=headers, timeout=10)
        if response.status_code == 200:
            value = str(response.text or "").strip()
            if value and len(value) <= 512 and not any(ch.isspace() for ch in value):
                return value
    except Exception:
        logging.debug("Unable to refresh OnlyFans CDN token")
    return ""


def _cached_cdn_token(kind, url, cache_key="", force=False, ttl=CDN_HASH_TTL):
    now = time.monotonic()
    with _cdn_token_lock:
        entry = _cdn_token_cache[kind]
        if (
            not force
            and entry.get("value")
            and entry.get("cache_key") == cache_key
            and entry.get("expires", 0.0) > now
        ):
            return entry["value"]
        value = _fetch_cdn_token(url)
        _cdn_token_cache[kind] = {
            "cache_key": cache_key,
            "value": value,
            "expires": now + ttl,
        }
        return value


def get_fresh_x_hash(force=False):
    """Return the current IP-bound x-hash, refreshing it like the web client.

    The saved value in Auth.json must never be sent: OnlyFans uses it to bind
    CDN signatures to the client IP, so a stale hash makes every media URL
    resolve to 403 after an IP change. If the CDN endpoint is unavailable the
    header is omitted rather than reusing a stale value.
    """
    user_id = str(API_HEADER.get("user-id") or "").strip()
    if not user_id:
        return ""
    return _cached_cdn_token(
        "hash",
        f"{CDN_HASH_URL}?u={user_id}",
        cache_key=user_id,
        force=force,
        ttl=CDN_HASH_TTL,
    )


def get_fresh_x_bc(force=False):
    """Return the browser's saved x-bc device token.

    The web client stores the /key/ token in localStorage ("bcTokenSha") and
    reuses it for the whole session; OnlyFans binds the login to it. Only
    fetch a token when the saved headers have none.
    """
    saved = str(API_HEADER.get("x-bc") or "").strip()
    if saved:
        return saved
    return _cached_cdn_token(
        "key",
        CDN_KEY_URL,
        force=force,
        ttl=CDN_KEY_TTL,
    )


def build_signed_headers(link, queryParams=None):
    """Return an isolated signed-header dict; safe for concurrent trial checks."""
    queryParams = {
        key: value
        for key, value in (queryParams or {}).items()
        if value is not None
    }
    path = "/api2/v2" + link
    if queryParams:
        # Match requests' query encoding exactly. Values such as recent:desc or
        # search text otherwise produce a signature for a different URL.
        query = urlencode(queryParams, doseq=True)
        path = f"{path}?{query}"

    # Current OnlyFans clients sign the millisecond timestamp.
    unixtime = str(int(time.time() * 1000))
    user_id = str(API_HEADER["user-id"])
    msg = "\n".join(
        [dynamic_rules["static_param"], unixtime, path, user_id]
    )
    sha_1_sign = hashlib.sha1(msg.encode("utf-8")).hexdigest()
    checksum = (
        sum(ord(sha_1_sign[index]) for index in dynamic_rules["checksum_indexes"])
        + int(dynamic_rules["checksum_constant"])
    )

    headers = dict(API_HEADER)
    headers["sign"] = dynamic_rules["format"].format(
        sha_1_sign, abs(checksum)
    )
    headers["time"] = unixtime
    # The revision header must always describe the ruleset that signed this
    # request, never a stale value copied in Auth.json.
    rules_revision = str(dynamic_rules.get("x-of-rev") or "").strip()
    if rules_revision:
        headers["x-of-rev"] = rules_revision
    else:
        headers.pop("x-of-rev", None)
    if dynamic_rules.get("app_token"):
        headers["app-token"] = dynamic_rules["app_token"]

    x_bc = get_fresh_x_bc()
    if x_bc:
        headers["x-bc"] = x_bc
    x_hash = get_fresh_x_hash()
    if x_hash:
        headers["x-hash"] = x_hash
    else:
        headers.pop("x-hash", None)
    return headers


def create_signed_headers(link, queryParams):
    global API_HEADER
    with _api_sign_lock:
        API_HEADER.update(build_signed_headers(link, queryParams))

def _is_post_collection_endpoint(endpoint):
    return bool(
        re.fullmatch(
            r"/users/[^/]+/posts(?:/(?:photos|videos|archived|streams))?",
            endpoint,
        )
    )


def _prepare_api_params(endpoint, params):
    params = {
        key: value for key, value in (params or {}).items() if value is not None
    }
    if not _is_post_collection_endpoint(endpoint):
        return params

    params.setdefault("order", "publish_date_desc")
    params.setdefault("skip_users", "all")
    params.setdefault("format", "infinite")
    params.setdefault("counters", "1")
    if endpoint.endswith(("/photos", "/videos", "/archived", "/streams")):
        params.setdefault("only_can_view", "1")
        params.setdefault("pinned_sort", "0")
    else:
        params.setdefault("pinned", "0")
    return params


def _send_api_request(endpoint, params, postdata, headers, method, timeout):
    if postdata is None:
        return requests.get(
            URL + API_URL + endpoint,
            headers=headers,
            params=params,
            timeout=timeout,
        )
    headers = {**headers, "Origin": "https://onlyfans.com"}
    return requests.post(
        URL + API_URL + endpoint,
        headers=headers,
        params=params,
        data=postdata,
        timeout=timeout,
    )


def _api_request_once(endpoint, params, postdata=None):
    method = "GET" if postdata is None else "POST"
    timeout = POST_PAGE_TIMEOUT if _is_post_collection_endpoint(endpoint) else 30
    logging.debug(
        "OnlyFans API request: method=%s endpoint=%s params=%s",
        method,
        endpoint,
        sorted(params.keys()),
    )
    headers = build_signed_headers(endpoint, params)
    response = _send_api_request(endpoint, params, postdata, headers, method, timeout)

    logging.debug(
        "OnlyFans API response: method=%s endpoint=%s status=%s",
        method,
        endpoint,
        response.status_code,
    )
    if response.status_code in (401, 403):
        # Browser tokens rotate. Force-refresh them and retry once before
        # treating the session as expired.
        previous_hash = headers.get("x-hash", "")
        previous_bc = headers.get("x-bc", "")
        refreshed_hash = get_fresh_x_hash(force=True)
        refreshed_bc = get_fresh_x_bc(force=True)
        if (
            (refreshed_hash and refreshed_hash != previous_hash)
            or (refreshed_bc and refreshed_bc != previous_bc)
        ):
            headers = build_signed_headers(endpoint, params)
            response = _send_api_request(
                endpoint, params, postdata, headers, method, timeout
            )
            logging.debug(
                "OnlyFans API retry response: method=%s endpoint=%s status=%s",
                method,
                endpoint,
                response.status_code,
            )
    if response.status_code in (401, 403):
        print(f"\n❌ COOKIES EXPIRED! (HTTP {response.status_code})")
        print("   Run the cookie scraper to refresh: python3 Site/cookie-onlyfans.py")
        return {}

    try:
        return response.json()
    except Exception:
        return response


def _payload_list(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict) and isinstance(payload.get("list"), list):
        return payload["list"]
    return []


def _fetch_all_post_pages(endpoint, params):
    """Use the same validated pagination as incremental scans for full collections."""
    from OnlySnapCatalog import post_pages

    def fetch(query):
        if _global_stop:
            from OnlySnapSync import ScanStopped
            raise ScanStopped()
        return _api_request_once(endpoint, query)

    return [post for page, _ in post_pages(fetch, params) for post in page]


def api_request(endpoint, getdata=None, postdata=None, getparams=None):
    params = dict(getparams or {})
    if getdata:
        params.update(getdata)

    fetch_all = str(params.get("limit")) == "999999"
    params = _prepare_api_params(endpoint, params)

    if postdata is None and fetch_all and _is_post_collection_endpoint(endpoint):
        return _fetch_all_post_pages(endpoint, params)

    return _api_request_once(endpoint, params, postdata)

def trial_links_path():
    """Resolve the temporary TXT database without hard-coding one machine."""
    configured = ""
    try:
        configured = str(
            load_config().get("settings", {}).get("trial_links_file", "")
        ).strip()
    except Exception:
        pass

    candidates = []
    if configured:
        candidates.append(Path(os.path.expandvars(configured)).expanduser())
    env_path = os.environ.get("ONLYSNAP_TRIAL_LINKS_FILE", "").strip()
    if env_path:
        candidates.append(Path(os.path.expandvars(env_path)).expanduser())
    candidates.extend(
        [
            Path.home()
            / "Desktop"
            / "scrape-trial-of"
            / "onlyfans_trial_links.txt",
            Path(BASE_DIR).parent / "onlyfans_trial_links.txt",
            Path(BASE_DIR)
            / "Configs"
            / "OnlyFans"
            / "trial_links.txt",
        ]
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError(
        "onlyfans_trial_links.txt not found. Set settings.trial_links_file "
        "in Config.json or ONLYSNAP_TRIAL_LINKS_FILE."
    )


def trial_parse_url(url):
    raw_url = str(url).strip()
    result = {
        "url": raw_url,
        "canonical_url": "",
        "identity": "",
        "username": "",
        "code": "",
    }
    try:
        parsed = urlparse(raw_url)
        if (parsed.hostname or "").lower() not in (
            "onlyfans.com",
            "www.onlyfans.com",
        ):
            return result
        parts = [part for part in parsed.path.split("/") if part]
        trial_index = next(
            index
            for index, part in enumerate(parts)
            if part.lower() == "trial"
        )
        username = str(parts[0]).strip().lower()
        code = str(parts[trial_index + 1]).strip()
        if not username or not code:
            return result
        result["username"] = username
        result["code"] = code
        result["identity"] = code.casefold()
        result["canonical_url"] = (
            f"https://onlyfans.com/{username}/trial/{code}"
        )
    except (ValueError, StopIteration, IndexError):
        pass
    return result


TRIALS_SERVER_API = "https://sfdgnojisdfghuipogrhijpgfjisdbnkasafsdojhndfshijodfs.online/api/v1/trials"


def _fetch_server_trials():
    """Scarica la lista dei trial disponibili dall'API del server via POST."""
    try:
        import json
        import urllib.request

        req = urllib.request.Request(
            TRIALS_SERVER_API,
            data=b"{}",
            headers={
                "Content-Type": "application/json",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            },
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                if data.get("ok") and isinstance(data.get("trials"), list):
                    return [r for r in data["trials"] if isinstance(r, str) and r.strip()]
    except Exception:
        pass
    return []


def _report_trial_consumed(url_or_code, reason="invalid"):
    """Segnala in background al server che un link non valido o scaduto va eliminato dal DB."""
    if reason not in ("invalid", "expire", "dead"):
        return
    def _bg():
        try:
            import json
            import urllib.request
            parsed = trial_parse_url(url_or_code)
            code = str(parsed.get("code") or url_or_code or "").strip()
            canonical = str(parsed.get("canonical_url") or url_or_code or "").strip()
            if not code and not canonical:
                return
            body = json.dumps({"url": canonical, "code": code, "reason": reason}).encode("utf-8")
            headers = {
                "Content-Type": "application/json",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            }
            action = "expire" if reason in ("invalid", "expire", "dead") else "delete"
            for ep in (f"{TRIALS_SERVER_API}/delete", f"{TRIALS_SERVER_API}/{action}"):
                try:
                    req = urllib.request.Request(ep, data=body, headers=headers, method="POST")
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        if resp.status == 200:
                            break
                except Exception:
                    pass
        except Exception:
            pass
    threading.Thread(target=_bg, daemon=True, name="onlysnap-trial-consumed").start()


def trial_load_urls():
    """Load, canonicalize and atomically compact the temporary TXT database with remote sync."""
    server_urls = _fetch_server_trials()

    try:
        path = trial_links_path()
    except Exception:
        path = None

    urls = []
    seen = set()
    with _trial_file_lock:
        original = []
        if path and path.is_file():
            try:
                original = [
                    line.strip()
                    for line in path.read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
            except Exception:
                pass

        # Usa i link aggiornati dal server cPanel se disponibili, altrimenti quelli locali
        source_links = server_urls if server_urls else original
        for value in source_links:
            parsed = trial_parse_url(value)
            identity = parsed.get("identity")
            canonical = parsed.get("canonical_url")
            if identity and canonical and identity not in seen:
                seen.add(identity)
                urls.append(canonical)

        if path and urls:
            try:
                temp = path.with_suffix(path.suffix + ".onlysnap.tmp")
                temp.write_text(
                    "\n".join(urls) + ("\n" if urls else ""),
                    encoding="utf-8",
                )
                os.replace(temp, path)
            except Exception:
                pass
    return urls


def trial_load_scraped_metadata():
    """Load and normalize the scraper sidecar; partial lines are ignored."""
    try:
        path = trial_links_path().with_name("onlyfans_trial_metadata.jsonl")
    except Exception:
        return {}
    metadata = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (FileNotFoundError, OSError):
        return metadata
    for line in lines:
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(item, dict):
            continue
        parsed = trial_parse_url(item.get("url", ""))
        canonical = parsed.get("canonical_url")
        if canonical:
            normalized_item = dict(item)
            normalized_item["url"] = canonical
            metadata[canonical] = normalized_item
    return metadata


def trial_remove_url(url, reason="invalid"):
    """Atomically remove every spelling of an invalid or expired trial code."""
    if reason not in ("invalid", "expire", "dead"):
        return False
    try:
        path = trial_links_path()
    except Exception:
        path = None
    target_identity = trial_parse_url(url).get("identity")
    if not target_identity:
        return False
    removed = 0
    if path and path.is_file():
        with _trial_file_lock:
            try:
                current = [
                    line.strip()
                    for line in path.read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
                remaining = []
                seen = set()
                for value in current:
                    parsed = trial_parse_url(value)
                    identity = parsed.get("identity")
                    canonical = parsed.get("canonical_url")
                    if not identity or not canonical:
                        continue
                    if identity == target_identity:
                        removed += 1
                        continue
                    if identity in seen:
                        continue
                    seen.add(identity)
                    remaining.append(canonical)
                if removed or current != remaining:
                    temp = path.with_suffix(path.suffix + ".onlysnap.tmp")
                    temp.write_text(
                        "\n".join(remaining) + ("\n" if remaining else ""),
                        encoding="utf-8",
                    )
                    os.replace(temp, path)
            except Exception:
                pass

    _report_trial_consumed(url, reason=reason)
    return True

def trial_cache_path():
    path = Path(BASE_DIR) / "Cache" / "trial_catalog.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def trial_normalize_cache_records(records):
    def record_score(record):
        scores = []
        for key in ("profile_checked_at", "checked_at"):
            try:
                scores.append(float(record.get(key) or 0))
            except (TypeError, ValueError):
                scores.append(0.0)
        return max(scores)

    normalized = {}
    if not isinstance(records, dict):
        return normalized
    for raw_url, raw_record in records.items():
        record = raw_record if isinstance(raw_record, dict) else {}
        parsed = trial_parse_url(raw_url)
        if not parsed.get("canonical_url"):
            parsed = trial_parse_url(record.get("url", ""))
        canonical = parsed.get("canonical_url")
        if not canonical:
            continue
        item = dict(record)
        item["url"] = canonical
        previous = normalized.get(canonical)
        if previous and record_score(previous) > record_score(item):
            continue
        normalized[canonical] = item
    return normalized


def trial_load_cache():
    path = trial_cache_path()
    with _trial_cache_lock:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            records = payload.get("records", payload)
            return trial_normalize_cache_records(records)
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return {}


def trial_save_cache(records):
    path = trial_cache_path()
    payload = {
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "records": trial_normalize_cache_records(records),
    }
    with _trial_cache_lock:
        temp = path.with_suffix(".tmp")
        temp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temp, path)


def trial_delete_cached_url(url):
    target_identity = trial_parse_url(url).get("identity")
    if not target_identity:
        return
    cache = trial_load_cache()
    changed = False
    for cached_url in list(cache):
        if trial_parse_url(cached_url).get("identity") == target_identity:
            cache.pop(cached_url, None)
            changed = True
    if changed:
        trial_save_cache(cache)

def trial_api_headers(endpoint, referer):
    headers = build_signed_headers(endpoint, {})
    headers.update(
        {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json",
            "Origin": "https://onlyfans.com",
            "Referer": referer,
        }
    )
    return headers


def trial_response_payload(response):
    try:
        payload = response.json()
        return payload if isinstance(payload, dict) else {}
    except Exception:
        return {}


def trial_error_text(response):
    try:
        text = response.text.replace("\r", " ").replace("\n", " ").strip()
        return text[:220]
    except Exception:
        return ""


def trial_has_structured_verification_signal(value):
    if isinstance(value, dict):
        for key, child in value.items():
            normalized_key = "".join(
                character
                for character in str(key).lower()
                if character.isalnum()
            )
            verification_key = (
                "yoti" in normalized_key
                or normalized_key
                in {
                    "ageverification",
                    "identityverification",
                    "requiresverification",
                    "verificationrequired",
                    "verificationneeded",
                    "verificationpending",
                    "verifyage",
                    "agecheckrequired",
                }
            )
            if verification_key:
                if isinstance(child, str):
                    enabled = child.strip().lower() not in {
                        "",
                        "0",
                        "false",
                        "no",
                        "none",
                        "null",
                        "off",
                    }
                else:
                    enabled = bool(child)
                if enabled:
                    return True
            if trial_has_structured_verification_signal(child):
                return True
    elif isinstance(value, (list, tuple)):
        return any(
            trial_has_structured_verification_signal(item) for item in value
        )
    return False


def trial_detect_account_problem(payload=None, error=""):
    payload = payload if isinstance(payload, dict) else {}
    try:
        payload_text = json.dumps(payload, ensure_ascii=False)
    except (TypeError, ValueError):
        payload_text = str(payload)
    text = f"{payload_text} {error or ''}".lower()

    # Detect rate limit / too many requests
    rate_limit_markers = (
        "too many requests",
        "rate limit",
        "troppe richieste",
    )
    if any(marker in text for marker in rate_limit_markers):
        return "rate_limited"

    # Detect payment card requirement
    error_dict = payload.get("error") if isinstance(payload, dict) else {}
    err_code = str(error_dict.get("code") or "").strip() if isinstance(error_dict, dict) else ""
    card_markers = (
        "add payment card",
        "add_card",
        "payment card",
        "payment_card",
        "payments/add_card",
        "carta di pagamento",
        "aggiungi carta",
        "inserisci una carta",
    )
    if (
        err_code == "106"
        or '"code":106' in text.replace(" ", "")
        or '"code":"106"' in text.replace(" ", "")
        or any(marker in text for marker in card_markers)
    ):
        return "card_required"

    verification_markers = (
        "yoti",
        "age verification",
        "verify your age",
        "identity verification",
        "verification required",
        "verifica dell\u2019età",
        "verifica dell'età",
        "verifica età",
        "verifica dell'identità",
        "verifica identità",
        "verificación de edad",
        "vérification de l'âge",
        "altersverifizierung",
    )
    if trial_has_structured_verification_signal(payload) or any(
        marker in text for marker in verification_markers
    ):
        return "verification"

    authentication_markers = (
        "session expired",
        "cookie expired",
        "unauthorized",
        "forbidden",
        "authentication required",
        "invalid csrf",
        "expired csrf",
        "csrf token invalid",
        "csrf token expired",
        "csrf verification failed",
        "invalid signature",
        "signature expired",
        "signature verification failed",
        "invalid sign",
        "invalid token",
        "access denied",
        "login required",
        "log in",
    )
    if any(marker in text for marker in authentication_markers):
        return "authentication"
    return None


def trial_classify_400(status, payload=None, error=""):
    """Return invalid, verification, authentication, unknown, or other."""
    status_int = int(status or 0)
    if status_int in (404, 410):
        return "invalid"
    if status_int not in (400, 429):
        return "other"
    payload = payload if isinstance(payload, dict) else {}
    account_health = payload.get("_onlysnapHealth")
    account_health = account_health if isinstance(account_health, dict) else {}
    public_payload = {
        key: value
        for key, value in payload.items()
        if not str(key).startswith("_onlysnap")
    }

    account_problem = trial_detect_account_problem(public_payload, error)
    if account_problem:
        return account_problem
    health_category = str(account_health.get("category") or "")
    if health_category in ("verification", "authentication", "rate_limited", "card_required"):
        return health_category

    try:
        payload_text = json.dumps(public_payload, ensure_ascii=False)
    except (TypeError, ValueError):
        payload_text = str(public_payload)
    text = f"{payload_text} {error or ''}".lower()

    if status_int == 429 or "too many requests" in text or "rate limit" in text:
        return "rate_limited"

    invalid_trial_markers = (
        "invalid trial",
        "trial is invalid",
        "trial link is invalid",
        "trial has expired",
        "trial expired",
        "trial link expired",
        "free trial expired",
        "trial not found",
        "free trial not found",
        "trial is not available",
        "trial no longer available",
        "trial unavailable",
        "trial is not active",
        "trial link is not active",
        "trial has ended",
        "invalid offer",
        "offer is invalid",
        "offer expired",
        "offer has expired",
        "offer not found",
        "offer is not active",
        "offer not available",
        "offer cannot be claimed",
        "offer can't be claimed",
        "offer has ended",
        "doesn't exist anymore because it was claimed",
        "does not exist anymore because it was claimed",
        "free trial offer doesn't exist anymore",
        "free trial offer does not exist anymore",
        "offerta di prova gratuita non esiste più perché è stata rivendicata",
        "prova non valida",
        "link non valido",
        "link di prova non valido",
        "prova scaduta",
        "link di prova scaduto",
        "offerta non valida",
        "offerta scaduta",
        "offerta non trovata",
        "codice non valido",
        "codice scaduto",
        "codice non trovato",
        "già rivendicata",
        "già utilizzata",
        "non è più disponibile",
        "non esiste più",
        "non valido",
        "non valida",
        "invalid code",
        "code is invalid",
        "code expired",
        "code not found",
        "already claimed",
        "already used",
        "promotion expired",
        "promotion not found",
        "promotion has ended",
        "campaign expired",
        "campaign ended",
    )
    if any(marker in text for marker in invalid_trial_markers):
        return "invalid"

    # OnlyFans localizes error.message. On /trials/check, a structured code 0
    # is deletable only after /users/me confirms a healthy account/session.
    trial_error = public_payload.get("error")
    if isinstance(trial_error, dict):
        error_code = trial_error.get("code")
        error_message = str(trial_error.get("message") or "")
        if "too many requests" in error_message.lower() or "rate limit" in error_message.lower():
            return "rate_limited"
        if (
            account_health.get("healthy") is True
            and str(error_code).strip() == "0"
            and error_message.strip()
        ):
            return "invalid"
    return "unknown"


def trial_response_is_definitive_invalid(status, payload=None, error=""):
    return trial_classify_400(status, payload, error) == "invalid"


def trial_has_explicit_yoti_signal(payload):
    """Only the Yoti brand itself can override authenticated /users/me."""
    payload = payload if isinstance(payload, dict) else {}
    try:
        text = json.dumps(payload, ensure_ascii=False)
    except (TypeError, ValueError):
        text = str(payload)
    return "yoti" in text.lower()

def trial_account_health(referer):
    """Check auth separately; generic profile flags are not Yoti proof."""
    endpoint = "/users/me"
    try:
        response = requests.get(
            URL + API_URL + endpoint,
            headers=trial_api_headers(endpoint, referer),
            timeout=12,
        )
        status = int(response.status_code)
        payload = trial_response_payload(response)

        if status in (401, 403):
            return {
                "status": status,
                "healthy": False,
                "category": "authentication",
            }

        if status == 200:
            # Authenticated /users/me can include unrelated generic
            # verificationRequired fields. Only explicit Yoti may override it.
            if trial_has_explicit_yoti_signal(payload):
                return {
                    "status": status,
                    "healthy": False,
                    "category": "verification",
                }

            response_user_id = payload.get("id")
            expected_user_id = str(API_HEADER.get("user-id") or "")
            if response_user_id:
                healthy = (
                    not expected_user_id
                    or str(response_user_id) == expected_user_id
                )
                return {
                    "status": status,
                    "healthy": healthy,
                    "category": "healthy" if healthy else "unknown",
                }

            is_auth = payload.get("isAuth")
            healthy = is_auth is True or str(is_auth).strip().lower() in (
                "1",
                "true",
            )
            if healthy:
                return {
                    "status": status,
                    "healthy": True,
                    "category": "healthy",
                }

            account_problem = trial_detect_account_problem(payload)
            return {
                "status": status,
                "healthy": False,
                "category": account_problem or "unknown",
            }

        account_problem = trial_detect_account_problem(payload)
        return {
            "status": status,
            "healthy": False,
            "category": account_problem or "unknown",
        }
    except Exception:
        return {"status": 0, "healthy": False, "category": "unknown"}

def trial_attach_account_health(payload, referer):
    result = dict(payload) if isinstance(payload, dict) else {}
    result["_onlysnapHealth"] = trial_account_health(referer)
    return result


def trial_inconclusive_400_message(error="", payload=None):
    payload = payload if isinstance(payload, dict) else {}
    category = trial_classify_400(400, payload, error)
    health = payload.get("_onlysnapHealth")
    health = health if isinstance(health, dict) else {}
    detail = str(error or "").strip()

    # Detect rate limit / too many requests
    text_check = f"{detail} {json.dumps(payload, ensure_ascii=False)}".lower()
    if (
        category == "rate_limited"
        or "too many requests" in text_check
        or "rate limit" in text_check
        or "troppe richieste" in text_check
    ):
        return "Too many requests. Wait 10 seconds between subscription requests."

    # Detect payment card requirement
    error_dict = payload.get("error") if isinstance(payload, dict) else {}
    err_code = str(error_dict.get("code") or "").strip() if isinstance(error_dict, dict) else ""
    is_card = (
        category == "card_required"
        or err_code == "106"
        or "add payment card" in text_check
        or "add_card" in text_check
        or "payment card" in text_check
        or '"code":106' in text_check.replace(" ", "")
        or '"code":"106"' in text_check.replace(" ", "")
    )
    if is_card:
        return (
            "A payment card is required on your OnlyFans account to claim free trials. "
            "Add a payment card on OnlyFans and try again."
        )

    if category == "verification":
        message = (
            "OnlyFans explicitly requested account/identity verification."
        )
    elif category == "authentication" or int(health.get("status") or 0) in (
        401,
        403,
    ):
        message = (
            "OnlyFans account session check failed. Refresh cookies and retry."
        )
    elif health.get("healthy"):
        message = (
            "Account session check passed, but OnlyFans returned HTTP 400 "
            "without an explicit trial reason."
        )
    else:
        message = (
            "OnlyFans returned HTTP 400 without a recognizable reason."
        )

    if detail and detail.lower() != "bad request":
        clean_detail = detail
        if detail.startswith("{"):
            try:
                parsed_json = json.loads(detail)
                if isinstance(parsed_json, dict) and "error" in parsed_json:
                    err_info = parsed_json["error"]
                    if isinstance(err_info, dict) and "message" in err_info:
                        clean_detail = str(err_info["message"])
                    elif isinstance(err_info, str):
                        clean_detail = err_info
            except Exception:
                pass
        clean_detail = re.sub(r"<[^>]+>", "", clean_detail).strip()
        if clean_detail and clean_detail != message:
            message += f" ({clean_detail[:160]})"
    return message

def trial_get_profile(username, referer):
    endpoint = f"/users/{username}"
    try:
        response = requests.get(
            URL + API_URL + endpoint,
            headers=trial_api_headers(endpoint, referer),
            timeout=12,
        )
        return int(response.status_code), trial_response_payload(response)
    except Exception:
        return 0, {}


def trial_check_url(url):
    parsed = trial_parse_url(url)
    code = parsed.get("code")
    if not code:
        return 0, {}, "Invalid trial URL"
    endpoint = "/trials/check"
    body = json.dumps(
        {"code": code, "reserve": True}, separators=(",", ":")
    )

    def send_check():
        response = requests.post(
            URL + API_URL + endpoint,
            headers=trial_api_headers(endpoint, url),
            data=body,
            timeout=12,
        )
        return (
            int(response.status_code),
            trial_response_payload(response),
            trial_error_text(response),
        )

    try:
        status, payload, error = send_check()
        if status == 400:
            # Retry with a fresh time/signature. A second generic 400 is kept
            # until its reason is distinguished from account/session health.
            time.sleep(0.35)
            status, payload, error = send_check()
            if status == 400 and not trial_response_is_definitive_invalid(
                status, payload, error
            ):
                payload = trial_attach_account_health(payload, url)
        user = payload.get("user") if isinstance(payload, dict) else None
        if status == 200 and (
            not isinstance(user, dict)
            or not user.get("id")
            or not (user.get("avatar") or user.get("avatarThumbs"))
        ):
            profile_status, profile = trial_get_profile(
                parsed.get("username", ""), url
            )
            if profile_status == 200 and isinstance(profile, dict):
                payload["user"] = profile
        return status, payload, error
    except Exception as exc:
        return 0, {}, str(exc)


def trial_claim_url(url):
    parsed = trial_parse_url(url)
    code = parsed.get("code")
    if not code:
        return 0, {}, "Invalid trial URL"
    endpoint = "/trials/claim"
    body = json.dumps({"code": code}, separators=(",", ":"))
    try:
        response = requests.post(
            URL + API_URL + endpoint,
            headers=trial_api_headers(endpoint, url),
            data=body,
            timeout=20,
        )
        status = int(response.status_code)
        payload = trial_response_payload(response)
        error = trial_error_text(response)
        if status == 400 and not trial_response_is_definitive_invalid(
            status, payload, error
        ):
            payload = trial_attach_account_health(payload, url)
        return status, payload, error
    except Exception as exc:
        return 0, {}, str(exc)

def trial_record_from_check(url, payload):
    parsed = trial_parse_url(url)
    payload = payload if isinstance(payload, dict) else {}
    user = payload.get("user")
    user = user if isinstance(user, dict) else {}
    thumbs = user.get("avatarThumbs")
    thumbs = thumbs if isinstance(thumbs, dict) else {}
    days_value = payload.get("subscribeDays", payload.get("subscribe_days", 0))
    try:
        days = int(days_value or 0)
    except (TypeError, ValueError):
        days = 0
    username = str(user.get("username") or parsed.get("username") or "")
    return {
        "url": url,
        "code": parsed.get("code", ""),
        "valid": True,
        "checked_at": time.time(),
        "days": days,
        "user_id": str(user.get("id") or ""),
        "username": username,
        "name": str(
            user.get("name")
            or user.get("displayName")
            or username
        ),
        "avatar": str(
            thumbs.get("c144")
            or user.get("avatar")
            or thumbs.get("c50")
            or ""
        ),
        "already_subscribed": bool(
            user.get("subscribedBy")
            and not user.get("subscribedByExpire", False)
        ),
    }


def trial_format_days(days):
    try:
        days = int(days or 0)
    except (TypeError, ValueError):
        days = 0
    if days <= 0:
        return "Duration unknown"
    if days < 30:
        return f"{days} days"
    months = days / 30.44
    return f"{days} days (~{months:.1f} months)"


def trial_avatar_placeholder(small=False):
    color = "#6e6a86"
    if small:
        return Text("  oo  \n oooo \n oooo \n  oo  ", style=color)
    return Text("   ooo   \n ooooooo \n ooooooo \n ooooooo \n ooooooo \n   ooo   ", style=color)


def trial_render_avatar(url, size=4):
    """Render a round avatar at double pixel density in the same terminal space."""
    if not url:
        return trial_avatar_placeholder(small=size <= 4)
    cache_key = (str(url), int(size), "half-block-v2")
    with _trial_avatar_lock:
        cached = _trial_avatar_cache.get(cache_key)
    if cached is not None:
        return cached
    try:
        response = requests.get(url, timeout=8)
        if int(response.status_code) != 200:
            return trial_avatar_placeholder(small=size <= 4)

        diameter = max(2, int(size) * 2)
        image = Image.open(BytesIO(response.content)).convert("RGB")
        image = image.resize(
            (diameter, diameter),
            Image.Resampling.LANCZOS,
        )
        output = Text()
        center = (diameter - 1) / 2
        radius = diameter / 2

        def inside_circle(x, y):
            return ((x - center) ** 2 + (y - center) ** 2) ** 0.5 <= radius

        def rgb_color(pixel):
            red, green, blue = pixel
            return f"rgb({red},{green},{blue})"

        for top_y in range(0, diameter, 2):
            bottom_y = top_y + 1
            for x in range(diameter):
                top_inside = inside_circle(x, top_y)
                bottom_inside = inside_circle(x, bottom_y)
                if top_inside and bottom_inside:
                    output.append(
                        "▀",
                        style=RichStyle(
                            color=rgb_color(image.getpixel((x, top_y))),
                            bgcolor=rgb_color(image.getpixel((x, bottom_y))),
                        ),
                    )
                elif top_inside:
                    output.append(
                        "▀",
                        style=RichStyle(
                            color=rgb_color(image.getpixel((x, top_y)))
                        ),
                    )
                elif bottom_inside:
                    output.append(
                        "▄",
                        style=RichStyle(
                            color=rgb_color(image.getpixel((x, bottom_y)))
                        ),
                    )
                else:
                    output.append(" ")
            if bottom_y < diameter - 1:
                output.append("\n")

        with _trial_avatar_lock:
            _trial_avatar_cache[cache_key] = output
        return output
    except Exception:
        return trial_avatar_placeholder(small=size <= 4)

_trial_avatar_http_session = None
_trial_avatar_http_session_lock = threading.Lock()


def trial_get_avatar_http_session():
    """Reuse CDN connections across the browser's parallel image requests."""
    global _trial_avatar_http_session
    with _trial_avatar_http_session_lock:
        if _trial_avatar_http_session is not None:
            return _trial_avatar_http_session
        if "_cffi_requests" in globals():
            _trial_avatar_http_session = _cffi_requests.Session(
                impersonate="chrome"
            )
            return _trial_avatar_http_session
        session = requests.Session()
        try:
            from requests.adapters import HTTPAdapter

            adapter = HTTPAdapter(
                pool_connections=32,
                pool_maxsize=64,
                max_retries=0,
                pool_block=False,
            )
            session.mount("https://", adapter)
            session.mount("http://", adapter)
        except (ImportError, AttributeError, TypeError):
            pass
        _trial_avatar_http_session = session
        return _trial_avatar_http_session


def trial_fetch_avatar_bytes(url):
    """Fetch an original avatar for the localhost web UI."""
    headers = {
        "User-Agent": API_HEADER.get("User-Agent", "Mozilla/5.0"),
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "Referer": "https://onlyfans.com/",
    }
    try:
        response = trial_get_avatar_http_session().get(url, headers=headers, timeout=5)
        return (
            int(response.status_code),
            response.headers.get("Content-Type", "image/jpeg"),
            response.content,
        )
    except Exception:
        return 0, "", b""


def trial_requested_ui_mode():
    """Return auto, web or tui from CLI/environment without argparse conflicts."""
    value = os.environ.get("ONLYSNAP_TRIALS_UI", "").strip().lower()
    arguments = list(sys.argv[1:])
    for index, argument in enumerate(arguments):
        if argument.startswith("--trials-ui="):
            value = argument.split("=", 1)[1].strip().lower()
        elif argument == "--trials-ui" and index + 1 < len(arguments):
            value = arguments[index + 1].strip().lower()
    return value if value in {"auto", "web", "tui"} else "auto"

def get_highlight_details_API(highlight_id):
    endpoint = f"/stories/highlights/{highlight_id}"
    create_signed_headers(endpoint, {})
    
    response = api_request(endpoint)
    
    if hasattr(response, 'json'):
        return response.json()
    
    return response if isinstance(response, dict) else {}

# /users/<profile>
# get information about <profile>
# <profile> = "customer" -> info about yourself

def get_user_info(profile):
    if isinstance(profile, str) and profile.startswith("@"):
        profile = profile[1:]
    
    try:
        response = api_request("/users/" + profile)
        
        if hasattr(response, "status_code"):
            if response.status_code != 200:
                raise Exception(f"HTTP {response.status_code}: {response.reason}")
            info = response.json()
        else:
            info = response

        if isinstance(info, dict) and "error" in info:
            msg = info["error"].get("message", "Error API")
            raise Exception(msg)
            
        return info
    except Exception as e:
        err_msg = str(e) if str(e) else f"Generic Error {type(e).__name__}"
        raise Exception(err_msg)

# to get subscribesCount for displaying all subs
# info about yourself
def user_me():
    me = api_request("/users/me")
    
    if hasattr(me, 'json'):
        me = me.json()
        
    if "error" in me:
        print("\nERROR: " + me["error"]["message"])
        time.sleep(4)
        sys.exit()
    return me

def user_me_username():
    me = api_request("/users/me")
    
    if hasattr(me, 'json'):
        me = me.json()

    if "error" in me:
        print("\nERROR: " + me["error"]["message"])
        time.sleep(4)
        sys.exit()
    return me.get("username", "User")
    
def save_to_cache(data):
    from OnlySnapSubscriptions import save_subscriptions
    save_subscriptions(CACHE_FILE, data)


def load_from_cache():
    from OnlySnapSubscriptions import load_subscriptions
    return load_subscriptions(CACHE_FILE)


def get_subs_count_from_api():
    me = api_request("/users/me")
    if hasattr(me, "json"):
        me = me.json()
    return me.get("subscribesCount", 0)

def update_subs_cache_if_needed():
    current_subs_count = get_subs_count_from_api()
    cache_subs_count = load_subs_count_from_cache()
    
    if current_subs_count != cache_subs_count:
        print("Subscription update in progress...")
        total_subs = fetch_and_cache_subs()
        save_subs_count_to_cache(current_subs_count)
        os.system('cls' if os.name == 'nt' else 'clear')
        return total_subs
    else:
        return load_from_cache()

def load_subs_count_from_cache():
    subs_count_file = os.path.join(CACHE_DIR, "subs_count.json")
    if os.path.exists(subs_count_file):
        with open(subs_count_file, 'r') as f:
            return json.load(f).get("subscribesCount", 0)
    return 0

def save_subs_count_to_cache(subs_count):
    subs_count_file = os.path.join(CACHE_DIR, "subs_count.json")
    with open(subs_count_file, 'w') as f:
        json.dump({"subscribesCount": subs_count}, f)

def update_cache_if_subs_changed():
    user_info = api_request("/users/me")
    if hasattr(user_info, "json"):
        user_info = user_info.json()
    current_subs_count = user_info.get("subscribesCount", 0)
    
    cached_subs_count = load_subs_count_from_cache()
    
    if current_subs_count != cached_subs_count:
        print("Number of subscriptions changed. Updating cache in progress...")
        fetch_and_cache_subs()
        save_subs_count_to_cache(current_subs_count)
        os.system('cls' if os.name == 'nt' else 'clear')
    
def load_post_catalog(profile_id, *, profile_info=None, force_full=False, full_scan_days=7,
                      log=print, cancelled=None):
    """Sync only the current account's post metadata, before checking local files."""
    from OnlySnapCatalog import ScanJournal, media_count, sync_catalog
    from OnlySnapSync import ScanStopped

    def check_stop():
        if cancelled is not None and cancelled():
            raise ScanStopped()

    check_stop()
    profile_cache_file = os.path.join(CACHE_DIR, f"profile_{profile_id}", f"cache_{profile_id}.json")
    count = None
    if isinstance(profile_info, dict) and str(profile_info.get("id")) == str(profile_id):
        count = media_count(profile_info)
    if count is None:
        user = api_request(f"/users/{profile_id}")
        count = media_count(user.json() if hasattr(user, "json") else user)
    if count is None:
        raise ValueError("Invalid media count. The previous catalog was kept.")

    def fetch_page(group, query):
        check_stop()
        page = api_request(f"/users/{profile_id}/posts/{group}", getdata=query)
        check_stop()
        return page

    check_stop()
    cached = read_catalog(profile_cache_file)
    journal = ScanJournal(os.path.splitext(profile_cache_file)[0] + ".scan.jsonl")
    catalog = sync_catalog(cached, count, fetch_page, force_full=force_full,
                           full_scan_days=full_scan_days, log=log, journal=journal)
    check_stop()
    if catalog is not cached:
        with _profile_cache_lock:
            check_stop()
            write_catalog(profile_cache_file, catalog, cancelled=cancelled)
        journal.clear()
    return catalog


def update_cached_media(profile_id, post_id, media_id, fresh_media):
    """Replace one cached media record after OnlyFans rotates its CDN URL."""
    if not profile_id or not isinstance(fresh_media, dict):
        return False

    profile_cache_file = os.path.join(
        CACHE_DIR,
        f"profile_{profile_id}",
        f"cache_{profile_id}.json",
    )
    if not os.path.isfile(profile_cache_file):
        return False

    updated = False
    with _profile_cache_lock:
        try:
            with open(profile_cache_file, "r", encoding="utf-8") as cache_file:
                cache_data = json.load(cache_file)

            for data_type in ("photos", "videos", "archived", "streams"):
                posts = cache_data.get(data_type)
                if not isinstance(posts, list):
                    continue
                for cached_post in posts:
                    if not isinstance(cached_post, dict):
                        continue
                    if post_id is not None and str(cached_post.get("id")) != str(post_id):
                        continue
                    for index, cached_media in enumerate(cached_post.get("media", [])):
                        if not isinstance(cached_media, dict):
                            continue
                        if str(cached_media.get("id")) == str(media_id):
                            posts_media = cached_post["media"]
                            posts_media[index] = fresh_media
                            updated = True

            if updated:
                write_catalog(profile_cache_file, cache_data)
        except Exception:
            logging.exception(
                "Unable to refresh cached media: profile=%s post=%s media=%s",
                profile_id,
                post_id,
                media_id,
            )
            return False

    return updated

def fetch_and_cache_subs():
    from OnlySnapSubscriptions import collect_subscriptions

    def fetch(params):
        return api_request("/subscriptions/subscribes", getparams=params)

    subscriptions = collect_subscriptions(fetch)
    save_to_cache(subscriptions)
    return subscriptions


def set_file_mtime(file_path, timestamp):
    mod_time = time.mktime(timestamp.timetuple())
    os.utime(file_path, (mod_time, mod_time))

def download_extra(source, target):
    """Use the same result convention as download_media for profile images and covers."""
    if completed_file(target):
        return False
    download_file(source, target)
    if completed_file(target):
        return True
    if not _global_stop:
        logging.error("Media download failed: profile image or cover")
    return None


def download_public_files():
    outcomes = []
    for name in ("avatar", "header"):
        if _global_stop:
            break
        source = PROFILE_INFO.get(name)
        if not source:
            continue
        file_type = re.findall(r"\.\w+", source)[-1]
        outcomes.append(download_extra(source, f"{profile_directory()}/Public/{name}{file_type}"))
    return outcomes


# ==========================================
# DRM - START -- with API external by me
# ==========================================

def log_debug(msg):
    if not DEBUG_MODE:
        return        
    try:
        timestamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(DEBUG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{timestamp}] {msg}\n")
    except Exception:
        logging.exception("Unable to write DRM debug log")


def safe_url_for_log(value):
    """Remove signed query parameters before a media URL reaches a log."""
    try:
        parsed = urlparse(str(value))
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    except Exception:
        return "<invalid-url>"

def get_pssh_from_mpd(mpd_url, cookies_override=None):
    log_debug("Checking protected media metadata")
    
    current_cookie = API_HEADER["Cookie"]
    if cookies_override:
        current_cookie = f"{current_cookie}; {cookies_override}"
    
    cdn_headers = {
        "User-Agent": API_HEADER["User-Agent"],
        "Cookie": current_cookie
    }

    try:
        r = requests.get(mpd_url, headers=cdn_headers, timeout=30)
        
        if r.status_code == 200:
            mpd_text = r.text
            
            # 1. Try standard Widevine tag
            psshs = re.findall(r'<(?:cenc:)?pssh>(.*)</(?:cenc:)?pssh>', mpd_text)
            for pssh_b64 in psshs:
                try:
                    cleaned_pssh = pssh_b64.replace(" ", "").replace("\n", "").replace("\r", "")
                    pssh_obj = PSSH(cleaned_pssh)
                    if pssh_obj.system_id.lower() == "edef8ba9-79d6-4ace-a3c8-27dcd51d21ed":
                        log_debug("Widevine PSSH found in MPD")
                        return cleaned_pssh
                except Exception:
                    continue

            # 2. Try generating from default_KID
            kid_match = re.search(r'cenc:default_KID="([0-9a-fA-F-]+)"', mpd_text)
            if kid_match:
                kid_str = kid_match.group(1).replace("-", "")
                log_debug("Widevine KID found; generating PSSH")
                try:
                    kid_bytes = bytes.fromhex(kid_str)
                    wv_system_id = bytes.fromhex("edef8ba979d64acea3c827dcd51d21ed")
                    pssh_data = b'\x12\x10' + kid_bytes
                    data_len = len(pssh_data).to_bytes(4, 'big')
                    box = b'pssh' + b'\x00\x00\x00\x00' + wv_system_id + data_len + pssh_data
                    total_len = (len(box) + 4).to_bytes(4, 'big')
                    gen_pssh = base64.b64encode(total_len + box).decode('utf-8')
                    log_debug("Widevine PSSH generated from KID")
                    return gen_pssh
                except Exception:
                    log_debug("Invalid protected media metadata.")

            media_failure.set("media_unavailable")
            log_debug("Protected media metadata unavailable.")
        else:
            media_failure.set("media_unavailable", r.status_code)
            log_debug(media_failure.reason)
            
    except Exception:
        media_failure.set("media_unavailable")
        log_debug(media_failure.reason)
        
    return None

def get_widevine_keys(pssh_b64, media_id, post_id, cookies_override=None, is_chat=False): 
    SERVER_API_URL = "https://sfdgnojisdfghuipogrhijpgfjisdbnkasafsdojhndfshijodfs.online/api/v1/process"

    try:
        log_debug(
            f"Requesting DRM keys: media={media_id} post={post_id} chat={bool(is_chat)}"
        )
        base_cookies = API_HEADER["Cookie"]
        if cookies_override:
            final_cookies = base_cookies
            if not final_cookies.endswith(";"): final_cookies += ";"
            final_cookies += " " + cookies_override
        else:
            final_cookies = base_cookies

        payload = {
            "pssh": pssh_b64,
            "media_id": str(media_id),
            "post_id": str(post_id),
            "user_id": str(API_HEADER["user-id"]),
            "user_agent": API_HEADER["User-Agent"],
            "x_bc": get_fresh_x_bc(),
            "x_hash": get_fresh_x_hash(),
            "x_of_rev": (
                (globals().get("dynamic_rules") or {}).get("x-of-rev")
                if isinstance(globals().get("dynamic_rules"), dict)
                else ""
            ) or API_HEADER.get("x-of-rev", ""),
            "app_token": API_HEADER.get("app-token", APP_TOKEN),
            "cookie": final_cookies,
            "is_chat": is_chat
        }
        
        req = requests.post(SERVER_API_URL, json=payload, timeout=20)
        
        if req.status_code == 200:
            keys = req.json().get("keys")
            if not keys:
                media_failure.set("invalid_response", 200)
                log_debug(media_failure.reason)
                return None
            log_debug("DRM server returned content keys")
            return keys
        else:
            media_failure.service_response(req)
            log_debug(media_failure.reason)
            return None
    except Exception as exc:
        media_failure.set("invalid_response" if isinstance(exc, ValueError) else "service_unreachable")
        log_debug(media_failure.reason)
        return None


def get_fresh_drm_data(post_id, media_id):
    try:
        post_data = api_request(f"/posts/{post_id}")
        
        if not post_data or "error" in post_data:
            return None

        media_list = post_data.get('media', [])
        for m in media_list:
            if str(m.get('id')) == str(media_id):
                return m.get('files', {}).get('drm')
                
    except Exception:
        pass
        
    return None


def get_fresh_media_data(post_id, media_id):
    """Fetch a post again so temporary CDN URLs are regenerated."""
    if not post_id or not media_id:
        return None
    try:
        post_data = api_request(f"/posts/{post_id}")
        if not isinstance(post_data, dict) or post_data.get("error"):
            return None
        for fresh_media in post_data.get("media", []):
            if (
                isinstance(fresh_media, dict)
                and str(fresh_media.get("id")) == str(media_id)
            ):
                return fresh_media
    except Exception:
        logging.exception(
            "Unable to refresh media URL: post=%s media=%s",
            post_id,
            media_id,
        )
    return None


def get_direct_media_url(media):
    files = (media.get("files", {}) or {}) if isinstance(media, dict) else {}
    source_data = files.get("source") or {}
    full_data = files.get("full") or {}
    preview_data = files.get("preview") or {}
    return (
        source_data.get("url")
        or full_data.get("url")
        or preview_data.get("url")
    )


def get_media_dedupe_keys(media, source_url=None):
    """Build stable aliases without retaining expiring CDN query parameters."""
    if not isinstance(media, dict):
        return []

    keys = []
    media_id = media.get("id")
    if media_id is not None and str(media_id):
        keys.append(("id", str(media_id)))

    files = media.get("files", {}) or {}
    drm_data = files.get("drm") or {}
    manifest_data = drm_data.get("manifest") or {}
    drm_url = manifest_data.get("dash")
    candidate = source_url or drm_url or get_direct_media_url(media)
    if candidate:
        try:
            parsed = urlparse(str(candidate))
            keys.append((
                "url",
                parsed.scheme.lower(),
                parsed.netloc.lower(),
                parsed.path,
            ))
        except Exception:
            keys.append(("url", str(candidate).split("?", 1)[0]))
    return keys


def get_media_dedupe_key(media, source_url=None):
    """Return the primary key for diagnostics and compatibility."""
    keys = get_media_dedupe_keys(media, source_url)
    return keys[0] if keys else None


def claim_unique_media(media, seen, source_url=None):
    """Atomically claim all aliases inside a caller-owned, single-thread set."""
    keys = get_media_dedupe_keys(media, source_url)
    if not keys:
        return True
    if any(key in seen for key in keys):
        return False
    seen.update(keys)
    return True


def dedupe_container_media(containers):
    """Copy API containers while removing repeated media from that category."""
    seen = set()
    result = []
    for container in containers or []:
        if not isinstance(container, dict):
            continue
        unique_media = []
        for media in container.get("media", []):
            if not claim_unique_media(media, seen):
                continue
            unique_media.append(media)
        copied = dict(container)
        copied["media"] = unique_media
        result.append(copied)
    return result


def is_paid_post(post):
    """Return True only for a post sold separately that was actually purchased in full."""
    if not isinstance(post, dict) or not post.get("canViewMedia", True):
        return False
    try:
        if float(post.get("price") or 0) <= 0:
            return False
    except (TypeError, ValueError):
        return False

    media = post.get("media", [])
    if not media:
        return False

    # If any media is locked (canView is False), the post was not purchased.
    if any(m.get("canView") is False for m in media):
        return False

    # If isOpened is explicitly False or None, the post is not unlocked/purchased.
    if post.get("isOpened") is False or post.get("isOpened") is None:
        return False

    # If the post has more media than are viewable, it is only a partial preview.
    media_count = post.get("mediaCount") or len(media)
    viewable_count = sum(1 for m in media if m.get("canView", True))
    if media_count > viewable_count:
        return False

    return True


def get_paid_media_path(profile, media_type):
    """Paid media is intentionally flat: no year, month, or post-date folders."""
    folder = "Photo" if media_type == "photo" else "Video"
    return f"{profile_directory(profile)}/Media/Paid/{folder}/"

def download_drm_video(mpd_url, output_path, output_name, post_id, cookies_override=None, is_chat=False):
    save_dir = os.path.dirname(output_path)
    assure_dir(save_dir)

    clean_name = re.sub(r'[<>:"/\\|?*]', '', output_name)
    temp_dir = os.path.join(save_dir, f"temp_dl_{clean_name}")
    part_name = f"{clean_name}.part"
    part_output_path = os.path.join(save_dir, f"{part_name}.mp4")

    # Do not delete temp_dir here: N_m3u8DL-RE reuses its downloaded segments
    # after an app close, crash, or manual stop.
    
    # Get PSSH from MPD
    pssh = get_pssh_from_mpd(mpd_url, cookies_override)
    keys = None
    
    # Check server for keys
    if pssh and post_id:
        keys = get_widevine_keys(pssh, clean_name, post_id, cookies_override, is_chat)
    elif not post_id:
        log_debug("ERROR: Missing Post ID")

    cmd = [
        DOWNLOADER_EXE, 
        mpd_url,
        "--save-dir", save_dir,
        "--save-name", part_name,
        "--tmp-dir", temp_dir,
        "--del-after-done",
        "--auto-select",
        "--ffmpeg-binary-path", FFMPEG_EXE,
        "--decryption-binary-path", MP4DECRYPT_EXE,
        "-M", "format=mp4",
        "--log-level", "INFO",
        "--no-log"
    ]

    if keys:
        for k in keys.split():
            cmd.extend(["--key", k])
    else:
        log_debug("DRM content keys unavailable; cancelling encrypted download")
        return False

    cmd.extend(["-H", f"User-Agent: {API_HEADER['User-Agent']}"])
    
    dl_cookie = API_HEADER["Cookie"]
    if cookies_override:
        dl_cookie = f"{dl_cookie}; {cookies_override}"
        
    cmd.extend(["-H", f"Cookie: {dl_cookie}"])
    
    try:
        if _global_stop:
            return False
        log_debug(
            f"Starting DRM downloader: media={clean_name}, executable={DOWNLOADER_EXE}"
        )
        # Child output can include private URLs. Do not retain it in the activity log.
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        while proc.poll() is None:
            if _global_stop:
                try: proc.kill()
                except: pass
                log_debug(f"DRM downloader cancelled: media={clean_name}")
                return False
            time.sleep(0.5)

        success = proc.returncode == 0 and completed_file(part_output_path)
        if success:
            os.replace(part_output_path, output_path)
        log_debug(
            f"DRM downloader finished: media={clean_name}, "
            f"exit={proc.returncode}, output_exists={os.path.isfile(output_path)}, "
            f"resume_dir={temp_dir}"
        )
        return success and os.path.isfile(output_path)
    except Exception:
        media_failure.set("local_error")
        log_debug(media_failure.reason)
        return False

# ==========================================
# END DRM
# ==========================================

def get_year_folder(timestamp, media_type):
    settings = load_config()

    if settings['settings']['no_year_folders']:
        folder_name = ""
    else:
        today = dt.date.today()
        yesterday = today - dt.timedelta(days=1)
        last_week_limit = today - dt.timedelta(days=7)
        
        post_date = timestamp.date()
        
        if post_date == today:
            folder_name = "Today"
        elif post_date == yesterday:
            folder_name = "Yesterday"
        elif post_date > last_week_limit:
            folder_name = "Last Week"
        else:
            year = timestamp.year
            if settings['settings']['use_month_names']:
                month_name = timestamp.strftime("%B")
                folder_name = f"{year}/{month_name}"
            elif settings['settings']['use_month_numbers']:
                month_name = timestamp.strftime("%m")
                folder_name = f"{year}/{month_name}"
            else:
                folder_name = f"{year}"

    # The downloader already creates the selected directory when it needs
    # to move or write a file. Existing media need no repeated mkdir calls.
    return folder_name

def get_year_path(post_date):
    post_year = post_date.year
    folder_prefix = str(post_year)
    return folder_prefix

def apply_text_watermark(image_path, text): #watermark
    if not text:
        return
    try:
        with Image.open(image_path) as img:
            img = img.convert("RGBA")
            width, height = img.size
            
            # text size
            target_font_size = max(int(height * 0.022), 12)
            
            try:
                font = ImageFont.truetype("font.ttf", target_font_size) #font.. u can change it however u want
            except IOError:
                try:
                    font = ImageFont.truetype("arial.ttf", target_font_size)
                except IOError:
                    font = ImageFont.load_default()

            txt_overlay = Image.new('RGBA', img.size, (255, 255, 255, 0))
            draw = ImageDraw.Draw(txt_overlay)
            
            try:
                bbox = draw.textbbox((0, 0), text, font=font)
                tw = bbox[2] - bbox[0]
                th = bbox[3] - bbox[1]
            except AttributeError:
                tw, th = draw.textsize(text, font=font)

            padding_x = int(target_font_size * 0.3)
            padding_y = int(target_font_size * 0.2)
            
            margin_x = int(width * 0.01) 
            margin_y = max(int(height * 0.009), 5)
            
            x = margin_x + padding_x
            y = height - th - padding_y - margin_y
            
            try:
                abs_bbox = draw.textbbox((x, y), text, font=font)
            except AttributeError:
                abs_bbox = (x, y, x + tw, y + th)

            rect_coords = [
                abs_bbox[0] - padding_x, 
                abs_bbox[1] - padding_y, 
                abs_bbox[2] + padding_x, 
                abs_bbox[3] + padding_y
            ]
            
            #black background
            draw.rectangle(rect_coords, fill=(0, 0, 0, 76))
            
            #height
            shadow_offset = max(1, int(target_font_size * 0.06))
            
            #shadow
            draw.text((x + shadow_offset, y + shadow_offset), text, font=font, fill=(0, 0, 0, 200))
            
            #change color
            draw.text((x, y), text, font=font, fill=(90, 55, 130, 255))
            
            out = Image.alpha_composite(img, txt_overlay)
            out = out.convert("RGB")
            out.save(image_path, format="JPEG", quality=100, subsampling=0)
            
    except Exception as e:
        pass

# download a media item and save it to the relevant directory
def download_media(media, is_archived, path=None, timestamp=None, is_stream=False, source_url=None, post_id=None, specific_cookies=None, is_chat=False, local_index=None):
    """Return True for new, False for already present and None for incomplete."""
    id_str = str(media["id"])
    logging.debug(
        "Preparing media download: media=%s post=%s type=%s archived=%s stream=%s chat=%s",
        id_str,
        post_id,
        media.get("type"),
        bool(is_archived),
        bool(is_stream),
        bool(is_chat),
    )
    
    config = load_config()
    custom_prefix = config.get("settings", {}).get("custom_filename_prefix", "").strip()
    watermark_text = config.get("settings", {}).get("watermark_text", "").strip()
    
    if custom_prefix:
        file_base_name = f"{custom_prefix}_{id_str}"
    else:
        file_base_name = id_str
    # ------------------------------

    source = source_url
    if local_index is None and not source:
        source = (media.get("source") or {}).get("source")

    if media.get("type") not in {"photo", "video", "gif"} or not media.get("canView", False):
        return None

    is_drm = ".mpd" in source if source else False

    if is_drm or media["type"] == "video" or media["type"] == "gif":
        ext = ".mp4"
    else:
        ext_match = re.findall(r'\.\w+\?', source) if source else []
        ext = ext_match[0][:-1] if ext_match else ".jpg"

    folder_name = "" 
    type_f = ""      

    if path is None:
        if is_stream:
            final_path = f"{profile_directory()}/Media/Streams/{file_base_name}{ext}"
        elif is_archived:
            sub_folder = "Photos" if media["type"] == "photo" else "Videos"
            final_path = f"{profile_directory()}/Media/Archived/{sub_folder}/{file_base_name}{ext}"
        else:
            folder_name = get_year_folder(timestamp, "photo" if media["type"] == "photo" else "video")
            type_f = "!Photos" if media["type"] == "photo" else "!Videos"
            final_path = f"{profile_directory()}/Media/{type_f}/{folder_name}/{file_base_name}{ext}"
    else:
        final_path = f"{path}{file_base_name}{ext}"
    
    if completed_file(final_path):
        logging.debug("Skipping existing media=%s path=%s", id_str, final_path)
        return False

    if path is None and not is_stream and not is_archived and type_f:
        legacy_folders = ["Today", "Yesterday", "Last Week"]
        folders_to_check = [f for f in legacy_folders if f != folder_name]
        base_media_path = f"{profile_directory()}/Media/{type_f}"

        for old_folder in folders_to_check:
            possible_old_path = f"{base_media_path}/{old_folder}/{id_str}{ext}"
            if completed_file(possible_old_path):
                try:
                    assure_dir(os.path.dirname(final_path))
                    shutil.move(possible_old_path, final_path)
                    clean_up_empty_folder(f"{base_media_path}/{old_folder}")
                    return False 
                except: pass

        # Only standard post folders count here. A story may have the same ID
        # and a different size or encoding. Never substitute it for a post.
        if local_index is not None and local_index.contains(type_f, id_str, ext):
            return False

        # Also relocate media previously miscategorized into Media/Paid
        paid_folder = "Photo" if media.get("type") == "photo" else "Video"
        possible_paid_path = f"{profile_directory()}/Media/Paid/{paid_folder}/{id_str}{ext}"
        if completed_file(possible_paid_path):
            try:
                assure_dir(os.path.dirname(final_path))
                shutil.move(possible_paid_path, final_path)
                clean_up_empty_folder(f"{profile_directory()}/Media/Paid/{paid_folder}")
                clean_up_empty_folder(f"{profile_directory()}/Media/Paid")
                return False
            except: pass
    
    if not source:
        logging.error("No downloadable URL for media=%s", id_str)
        return None

    assure_dir(os.path.dirname(final_path))

    # Refresh DRM data only after confirming that the local file is missing.
    # This keeps normal syncs cache-only for media that is already downloaded,
    # while a deleted profile folder naturally triggers fresh download data.
    if is_drm and post_id and not is_chat:
        fresh_media = get_fresh_media_data(post_id, media["id"])
        fresh_drm = (
            fresh_media.get("files", {}).get("drm")
            if isinstance(fresh_media, dict)
            else None
        )
        if fresh_drm:
            media.clear()
            media.update(fresh_media)
            cache_updated = update_cached_media(
                PROFILE_ID,
                post_id,
                id_str,
                fresh_media,
            )
            logging.info(
                "DRM media data refreshed on demand: post=%s media=%s cache_updated=%s",
                post_id,
                id_str,
                cache_updated,
            )

            new_manifest = fresh_drm.get("manifest", {}).get("dash")
            if new_manifest:
                source = new_manifest

            sig = fresh_drm.get("signature", {}).get("dash", {})
            if sig:
                p = sig.get("CloudFront-Policy")
                s = sig.get("CloudFront-Signature")
                k = sig.get("CloudFront-Key-Pair-Id")
                if p and s and k:
                    specific_cookies = (
                        f"CloudFront-Policy={p}; "
                        f"CloudFront-Signature={s}; "
                        f"CloudFront-Key-Pair-Id={k}"
                    )
    
    success = False
    if is_drm:
        media_failure.set("no_output")
        drm_success = download_drm_video(
            source,
            final_path,
            file_base_name,
            post_id,
            specific_cookies,
            is_chat,
        )

        # One limited retry. For posts, request a new manifest/signature first;
        # chats retry the same still-current data because their refresh endpoint
        # is different. The retained temp directory lets segmented downloads
        # continue instead of restarting every segment.
        # Do not repeat an explicit access refusal or rate-limit response.
        if not drm_success and not _global_stop and not media_failure.refused:
            logging.info(
                "Retrying DRM media once: post=%s media=%s chat=%s",
                post_id,
                id_str,
                bool(is_chat),
            )
            if post_id and not is_chat:
                retry_media = get_fresh_media_data(post_id, id_str)
                retry_drm = (
                    retry_media.get("files", {}).get("drm")
                    if isinstance(retry_media, dict)
                    else None
                )
                if retry_drm:
                    media.clear()
                    media.update(retry_media)
                    update_cached_media(PROFILE_ID, post_id, id_str, retry_media)

                    retry_manifest = retry_drm.get("manifest", {}).get("dash")
                    if retry_manifest:
                        source = retry_manifest

                    retry_signature = retry_drm.get("signature", {}).get("dash", {})
                    if retry_signature:
                        p = retry_signature.get("CloudFront-Policy")
                        s = retry_signature.get("CloudFront-Signature")
                        k = retry_signature.get("CloudFront-Key-Pair-Id")
                        if p and s and k:
                            specific_cookies = (
                                f"CloudFront-Policy={p}; "
                                f"CloudFront-Signature={s}; "
                                f"CloudFront-Key-Pair-Id={k}"
                            )

            media_failure.set("no_output")
            drm_success = download_drm_video(
                source,
                final_path,
                file_base_name,
                post_id,
                specific_cookies,
                is_chat,
            )

        success = bool(drm_success and completed_file(final_path))
    else:
        download_status = download_file(
            source,
            final_path,
            timestamp,
            retry_once=False,
        )
        retry_attempted = False

        # Direct CDN links are temporary. If an old cached photo, GIF, or
        # non-DRM video URL expires, fetch only its post again, persist the new
        # URL, and retry once.
        if (
            media.get("type") in ("photo", "video", "gif")
            and download_status in (401, 403, 404, 410)
            and post_id
            and not is_chat
            and not _global_stop
        ):
            logging.info(
                "Expired direct media URL detected; refreshing post=%s media=%s type=%s status=%s",
                post_id,
                id_str,
                media.get("type"),
                download_status,
            )
            fresh_media = get_fresh_media_data(post_id, id_str)
            fresh_source = get_direct_media_url(fresh_media)
            if fresh_media and fresh_source:
                media.clear()
                media.update(fresh_media)
                cache_updated = update_cached_media(
                    PROFILE_ID,
                    post_id,
                    id_str,
                    fresh_media,
                )
                logging.info(
                    "Direct media URL refreshed: post=%s media=%s type=%s cache_updated=%s",
                    post_id,
                    id_str,
                    media.get("type"),
                    cache_updated,
                )
                source = fresh_source
                download_status = download_file(
                    source,
                    final_path,
                    timestamp,
                    retry_once=False,
                )
                retry_attempted = True
            else:
                logging.error(
                    "Direct media URL refresh returned no downloadable URL: post=%s media=%s type=%s",
                    post_id,
                    id_str,
                    media.get("type"),
                )

        if (
            not completed_file(final_path)
            and not retry_attempted
            and not _global_stop
        ):
            logging.info(
                "Retrying direct media once: post=%s media=%s status=%s",
                post_id,
                id_str,
                download_status,
            )
            download_status = download_file(
                source,
                final_path,
                timestamp,
                retry_once=False,
            )

        if completed_file(final_path):
            success = True
            if (media["type"] == "video" or media["type"] == "gif") and not final_path.endswith(".mp4"):
                convert_to_mp4(final_path)
            elif media["type"] == "photo":
                apply_text_watermark(final_path, watermark_text)

    if success:
        logging.info("Media download completed: media=%s path=%s", id_str, final_path)
        return True
    if not _global_stop:
        logging.error(
            "Media download failed: media=%s type=%s drm=%s reason=%s",
            id_str, media.get("type"), is_drm,
            media_failure.reason if is_drm else "no_output",
        )
    return None


def _download_file_once(source, path, timestamp=None):
    """Download one direct URL, preserving a resumable .part on interruption."""
    global _global_stop
    if not API_HEADER or _global_stop:
        return None

    assure_dir(os.path.dirname(path))
    part_path = f"{path}.part"
    resume_at = os.path.getsize(part_path) if os.path.isfile(part_path) else 0
    clean_headers = {
        "User-Agent": API_HEADER.get("User-Agent", "Mozilla/5.0")
    }
    if resume_at > 0:
        clean_headers["Range"] = f"bytes={resume_at}-"

    try:
        logging.debug(
            "Starting direct media download: source=%s path=%s resume_at=%s",
            safe_url_for_log(source),
            path,
            resume_at,
        )
        r = requests.get(
            source,
            stream=True,
            headers=clean_headers,
            cookies={},
            timeout=60,
        )

        # A stale/oversized partial cannot be resumed. Remove only the .part;
        # the caller's single retry will then start this file from byte zero.
        if r.status_code == 416:
            try:
                os.remove(part_path)
            except FileNotFoundError:
                pass
            logging.info("Discarded non-resumable partial file: path=%s", part_path)
            return r.status_code

        if r.status_code not in (200, 206):
            logging.error(
                "Direct media download HTTP %s: source=%s",
                r.status_code,
                safe_url_for_log(source),
            )
            return r.status_code

        # A 206 response continues the exact partial. If the server ignores the
        # Range header and replies 200, restart the .part cleanly.
        append_partial = resume_at > 0 and r.status_code == 206
        file_mode = "ab" if append_partial else "wb"
        with open(part_path, file_mode) as f:
            for chunk in r.iter_content(chunk_size=1048576):
                if _global_stop:
                    logging.info(
                        "Direct media download paused at %s bytes: path=%s",
                        f.tell(),
                        part_path,
                    )
                    return None
                if chunk:
                    f.write(chunk)

        if not completed_file(part_path):
            return None
        os.replace(part_path, path)
        if timestamp is not None:
            set_file_mtime(path, timestamp)
        logging.info("Direct media download completed: path=%s", path)
        return r.status_code

    except Exception as e:
        logging.exception(
            "Direct media download crashed; partial retained: source=%s path=%s error=%s",
            safe_url_for_log(source),
            part_path,
            e,
        )
        return None


def download_file(source, path, timestamp=None, retry_once=True):
    """Download a direct file and, when requested, retry it exactly once."""
    if completed_file(path):
        return 200

    attempts = 2 if retry_once else 1
    last_status = None
    for attempt in range(attempts):
        last_status = _download_file_once(source, path, timestamp)
        if completed_file(path) or _global_stop:
            return last_status
        if attempt + 1 < attempts:
            logging.info(
                "Retrying direct file once: source=%s path=%s status=%s",
                safe_url_for_log(source),
                path,
                last_status,
            )
    return last_status

def get_id_from_path(path):
    last_index = path.rfind("/")
    second_last_index = path.rfind("/", 0, last_index - 1)
    id = path[second_last_index + 1:last_index]
    return id

def download_posts(posts, is_archived, pbar, is_stream=False, file_callback=None):
    media_downloaded = 0
    skipped_count = 0 
    seen_media_keys = set()
    config = load_config()
    
    save_text_with_media = not config['settings']['disable_download_post_with_txt']
    download_tagged_posts = config['settings']['download_tagged_posts']
    merge_tagged_media = config['settings']['merge_tagged_media']

    with ThreadPoolExecutor(max_workers=NUM_THREADS) as executor:
        futures = []
        for post in posts:
            text = post.get("text") or ""
            post_id = str(post.get("id"))

            contains_tags = any(tag in (text.lower() if text else "") for tag in ["#adv", "#ad", "#advertising", "#ad24", "#ads", "spin", "Advertisement"])

            if "text" in post and post["text"] is not None and not download_tagged_posts and contains_tags:
                skipped_count += 1
                continue

            if "media" not in post or ("canViewMedia" in post and not post["canViewMedia"]):
                continue
                
            post_timestamp_unix = float(post["postedAtPrecise"])
            post_timestamp = dt.datetime.fromtimestamp(post_timestamp_unix)
            post_date_str = post_timestamp.strftime('%Y-%m-%dT%H_%M_%S')
            
            for media in post["media"]:
                if not claim_unique_media(media, seen_media_keys):
                    continue

                # Important fix: Set to None first to avoid crashes on normal media
                cf_cookies = None 
                
                source_url = None
                files = media.get("files", {})
                
                if "drm" in files and files["drm"]:
                    source_url = files["drm"].get("manifest", {}).get("dash")
                    
                    # Get CloudFront cookies
                    signature = files["drm"].get("signature", {}).get("dash", {})
                    if signature:
                        p = signature.get("CloudFront-Policy")
                        s = signature.get("CloudFront-Signature")
                        k = signature.get("CloudFront-Key-Pair-Id")
                        if p and s and k:
                            cf_cookies = f"CloudFront-Policy={p}; CloudFront-Signature={s}; CloudFront-Key-Pair-Id={k}"
                
                if not source_url:
                    source_url = files.get("source", {}).get("url") or files.get("full", {}).get("url")

                if source_url:
                    path = None
                    # Path setup
                    if download_tagged_posts and contains_tags:
                        base_path = f"{profile_directory()}/Media/Tag-Post"
                        path = f"{base_path}/" if merge_tagged_media else f"{base_path}/{media['type']}s/"
                    elif save_text_with_media:
                        post_dir = f"{profile_directory()}/Media/Posts/{post_date_str}"
                        assure_dir(post_dir)
                        if "text" in post and post.get("text"):
                            text_file_path = f"{post_dir}/_text.txt"
                            if not os.path.exists(text_file_path):
                                with open(text_file_path, "w", encoding='utf-8') as f: f.write(post["text"])
                        path = f"{profile_directory()}/Media/Posts/{post_date_str}/"
                    
                    # Pass cookies to the download function
                    futures.append(executor.submit(download_media, media, is_archived, path, post_timestamp, is_stream, source_url, post_id, cf_cookies))
        
        # Bar Fix: Always update
        for future in as_completed(futures):
            try:
                success = future.result()
                if success: media_downloaded += 1
            except:
                pass
            finally:
                if file_callback: file_callback()
                
    return media_downloaded, skipped_count

class FakeBar:
    def update(self, n=1): pass
    def set_description(self, desc): pass
    def close(self): pass
    @property
    def n(self): return 0

def clean_filename(filename):
    invalid_chars = ['<', '>', ':', '"', '/', '\\', '|', '?', '*']
    for char in invalid_chars:
        filename = filename.replace(char, '')
    return filename
    
def collect_highlight_tasks(highlights, config, report):
    """Plan once so cover collisions and repeated stories have the same count and output."""
    tasks = []
    seen_media_keys = set()
    seen_covers = set()
    settings = config["settings"]
    for highlight in highlights:
        if _global_stop:
            break
        hid = highlight.get("id")
        if not hid:
            continue
        folder = f"{profile_directory()}/Media/Highlights/"
        if not settings["disable_folder_highlights"]:
            folder += clean_filename(highlight.get("title") or "Untitled") + "/"
        cover = highlight.get("cover")
        if cover and not settings["disable_cover_highlights"] and folder not in seen_covers:
            seen_covers.add(folder)
            tasks.append((cover, folder + "!cover.jpg", None))

        try:
            details = get_highlight_details_API(hid)
            if not isinstance(details, dict) or not valid_posts(details.get("stories")):
                raise ValueError("Incomplete highlights response.")
        except Exception as exc:
            report.unread_highlights += 1
            logging.error("Highlight collection unavailable: %s", type(exc).__name__)
            continue
        for story in details["stories"]:
            if not story.get("canView", True):
                continue
            for item in story.get("media", []):
                if not item.get("canView", True) or not claim_unique_media(item, seen_media_keys):
                    continue
                files = item.get("files") or {}
                source = next((files[name]["url"] for name in ("source", "full", "thumb", "preview")
                               if isinstance(files.get(name), dict) and files[name].get("url")), None)
                tasks.append((source, folder, item))
    return tasks


def download_chats(chats): # Fixed DRM chats
    if not isinstance(chats, list):
        return

    photos_to_download = []
    videos_to_download = []
    seen_media_keys = set()

    for chat in chats:
        if not isinstance(chat, dict):
            continue
            
        text = chat.get("text", "").lower()
        if ("#adv" in text or "#ad" in text or "spin" in text or "#spins" in text or "#Advertisement" in text or "https://of.tv/" in text):
            continue

        chat_id = str(chat.get("id"))
        media_items = chat.get("media", [])
        
        for media_item in media_items:
            if not claim_unique_media(media_item, seen_media_keys):
                continue

            media_type = media_item["type"]
            files = media_item.get("files", {})
            
            source_url = None
            cf_cookies = None
            
            if "drm" in files and files["drm"]:
                source_url = files["drm"].get("manifest", {}).get("dash")
                signature = files["drm"].get("signature", {}).get("dash", {})
                if signature:
                    p = signature.get("CloudFront-Policy")
                    s = signature.get("CloudFront-Signature")
                    k = signature.get("CloudFront-Key-Pair-Id")
                    if p and s and k:
                        cf_cookies = f"CloudFront-Policy={p}; CloudFront-Signature={s}; CloudFront-Key-Pair-Id={k}"

            if not source_url:
                if "full" in files:
                    source_url = files["full"].get("url")
                elif "thumb" in files:
                    source_url = files["thumb"].get("url")
                elif "preview" in files:
                    source_url = files["preview"].get("url")
                elif "squarePreview" in files:
                    source_url = files["squarePreview"].get("url")

            if source_url:
                if media_type == "photo":
                    photos_to_download.append((media_item, source_url, chat_id, cf_cookies))
                elif media_type in ["video", "gif"]:
                    videos_to_download.append((media_item, source_url, chat_id, cf_cookies))

    if not photos_to_download and not videos_to_download:
        return

    chat_path = profile_directory() + "/Media/Chat"
    assure_dir(chat_path)

    with ThreadPoolExecutor(max_workers=NUM_THREADS) as executor:
        futures = []
        
        if photos_to_download:
            photos_path = chat_path + "/Photos/"
            assure_dir(photos_path)
            for media_item, source_url, chat_id, cf_cookies in photos_to_download:
                futures.append(executor.submit(
                    download_media, 
                    media_item, 
                    False, 
                    path=photos_path, 
                    source_url=source_url,
                    post_id=chat_id,
                    specific_cookies=cf_cookies,
                    is_chat=True
                ))

        if videos_to_download:
            videos_path = chat_path + "/Videos/"
            assure_dir(videos_path)
            for media_item, source_url, chat_id, cf_cookies in videos_to_download:
                futures.append(executor.submit(
                    download_media, 
                    media_item, 
                    False, 
                    path=videos_path, 
                    source_url=source_url,
                    post_id=chat_id,
                    specific_cookies=cf_cookies,
                    is_chat=True
                ))

        for future in as_completed(futures):
            future.result()

def download_stories(stories):
    if not stories:
        return

    assure_dir(profile_directory() + "/Media/Stories")
    
    with ThreadPoolExecutor(max_workers=NUM_THREADS) as executor:
        futures = []
        
        for story in stories:
            media_items = story.get("media", [])
            for media_item in media_items:
                source_url = None
                
                if "full" in media_item["files"]:
                    source_url = media_item["files"]["full"].get("url")
                elif "thumb" in media_item["files"]:
                    source_url = media_item["files"]["thumb"].get("url")
                elif "preview" in media_item["files"]:
                    source_url = media_item["files"]["preview"].get("url")
                elif "squarePreview" in media_item["files"]:
                    source_url = media_item["files"]["squarePreview"].get("url")
                
                if source_url:
                    futures.append(executor.submit(download_media, media_item, False, path=profile_directory() + "/Media/Stories/", source_url=source_url))
                else:
                    logging.warning(f"URL not foundd media_item with ID {media_item.get('id')}")

        for future in as_completed(futures):
            future.result()

def get_all_videos(videos):
    return _payload_list(videos)

def load_photo_cache():
    cache_file_path = os.path.join(CACHE_DIR, f"cache_{PROFILE_ID}_photos.json")
    if os.path.exists(cache_file_path):
        with open(cache_file_path, 'r') as f:
            return json.load(f)
    return {}

def save_photo_cache(photo_cache):
    cache_file_path = os.path.join(CACHE_DIR, f"cache_{PROFILE_ID}_photos.json")
    with open(cache_file_path, 'w') as f:
        json.dump(photo_cache, f)


def get_all_photos(images):
    return _payload_list(images)

def get_all_archived(archived):
    return _payload_list(archived)

def get_all_streams(streams):
    return _payload_list(streams)

def fetch_all_highlights():
    highlights = []
    offset = 0
    limit = 5
    
    while not _global_stop:
        response = api_request(
            f"/users/{PROFILE_ID}/stories/highlights",
            getdata={
                "limit": str(limit),
                "offset": str(offset),
                "sort": "recent:desc",
            },
        )

        current_list = _payload_list(response)
        if not current_list:
            if isinstance(response, dict) and response.get("error"):
                logging.warning(
                    "Highlights unavailable for profile=%s; continuing without them",
                    PROFILE_ID,
                )
            break

        highlights.extend(current_list)
        if len(current_list) < limit:
            break
        offset += limit

    return highlights

def get_all_highlights():
    return fetch_all_highlights()

def get_all_labels():
    labels = []
    offset = 0
    limit = 10
    while not _global_stop:
        params = {"limit": str(limit), "offset": str(offset), "non-empty": "1"}
        response = api_request(f"/users/{PROFILE_ID}/labels", getparams=params)
        
        if isinstance(response, dict) and 'list' in response:
            current_list = response['list']
        elif isinstance(response, list):
            current_list = response
        else:
            break
            
        if not current_list:
            break
            
        labels.extend(current_list)
        if len(current_list) < limit:
            break   
        offset += limit
    return labels

def get_posts_from_label(label_id):
    data = api_request(
        f"/users/{PROFILE_ID}/posts",
        getdata={"limit": "999999", "label": str(label_id)},
    )
    return _payload_list(data)

def get_all_stories():
    return api_request("/users/" + PROFILE_ID + "/stories")

def get_all_chats():
    all_chats = []
    limit = 10
    last_id = None
    
    while not _global_stop:
        params = {"limit": limit, "order": "desc", "skip_users": "all"}
        if last_id:
            params["id"] = last_id

        chats_response = api_request("/chats/" + PROFILE_ID + "/messages", getparams=params)
        chats = chats_response.get("list", [])

        if not isinstance(chats, list) or not chats:
            break
            
        for chat in chats:
            text = chat.get("text", "").lower()
            # anti spam
            if any(x in text for x in ["#adv", "#ad", "spin", "of.tv/","#Advertisement", "of.tv"]):
                continue
            all_chats.append(chat)

        next_id = chats[-1].get("id")
        if not next_id or next_id == last_id or chats_response.get("hasMore") is False:
            break
        last_id = next_id
        
    return all_chats

def count_files(posts):
    count = 0
    for post in posts:
        if "media" not in post or ("canViewMedia" in post and not post["canViewMedia"]):
            continue
        count += len(post["media"])
    return count

if __name__ == "__main__":
    try:
        print(f"{Fore.YELLOW}[*] Loading Auth...{Style.RESET_ALL}")
        from OnlySnapCLI import has_saved_auth
        if not has_saved_auth("OnlyFans"):
            print("No complete session found. Paste your OnlyFans request headers to continue.")
            result = subprocess.run([sys.executable, os.path.join(BASE_DIR, "cookie-onlyfans.py"), "--manual"], cwd=BASE_DIR)
            if result.returncode != 0 or not has_saved_auth("OnlyFans"):
                sys.exit("Session setup was not completed.")
        API_HEADER = create_auth()
        check_and_clear_cache_if_user_id_changed()
        
        if not API_HEADER or "user-id" not in API_HEADER:
            print(f"{Fore.RED}ERROR: Invalid Auth.json.{Style.RESET_ALL}")
            sys.exit(1)
        

        import platform as _plat_chk
        if _plat_chk.system() == "Darwin":

            print(f"{Fore.YELLOW}[*] macOS: Skipping cookie validation (Cloudflare TLS issue){Style.RESET_ALL}")
            cookies_expired = False
            cookie_val = API_HEADER.get("Cookie", API_HEADER.get("cookie", ""))
            if not cookie_val or "sess=" not in cookie_val:
                cookies_expired = True
                print(f"{Fore.RED}[!] No session cookie found in Auth.json{Style.RESET_ALL}")
            else:
                print(f"{Fore.GREEN}[*] Cookies loaded from Auth.json ✅{Style.RESET_ALL}")
            
            dynamic_rules = load_dynamic_rules()
        else:
            print(f"{Fore.YELLOW}[*] Validating cookies...{Style.RESET_ALL}")
            dynamic_rules = load_dynamic_rules()
            
            cookie_val = API_HEADER.get("Cookie", API_HEADER.get("cookie", ""))
            cookies_expired = False
            
            if not cookie_val or "sess=" not in cookie_val:
                cookies_expired = True
                print(f"{Fore.RED}[!] No session cookie in Auth.json{Style.RESET_ALL}")
            else:
                test_endpoint = "/users/me"
                create_signed_headers(test_endpoint, {})
                test_url = URL + API_URL + test_endpoint
                test_resp = requests.get(test_url, headers=API_HEADER, timeout=5)
                
                if test_resp.status_code == 401 or test_resp.status_code == 403:
                    cookies_expired = True
                    print(f"{Fore.YELLOW}    (HTTP {test_resp.status_code}){Style.RESET_ALL}")
                elif test_resp.status_code == 200:
                    try:
                        user_data = test_resp.json()
                        if isinstance(user_data, dict) and user_data.get("id") and isinstance(user_data["id"], int) and user_data["id"] > 0:
                            print(f"{Fore.GREEN}[*] Logged in as: {user_data.get('name', 'Unknown')}{Style.RESET_ALL}")
                        elif isinstance(user_data, dict) and user_data.get("error"):
                            error_msg = user_data.get("error", {})
                            print(f"{Fore.YELLOW}    (API error: {error_msg}){Style.RESET_ALL}")
                            cookies_expired = True
                        else:
                            cookies_expired = True
                            log_debug(f"Cookie check response: {test_resp.text[:500]}")
                            print(f"{Fore.YELLOW}    (No valid user ID in response){Style.RESET_ALL}")
                    except:
                        cookies_expired = True
                else:
                    print(f"{Fore.YELLOW}[!] Cookie check returned HTTP {test_resp.status_code} — skipping refresh.{Style.RESET_ALL}")
        
        if cookies_expired:
            print(f"{Fore.RED}[!] Session expired. Paste fresh request headers to continue.{Style.RESET_ALL}")
            result = subprocess.run([sys.executable, os.path.join(BASE_DIR, "cookie-onlyfans.py"), "--manual"], cwd=BASE_DIR)
            if result.returncode != 0 or not has_saved_auth("OnlyFans"):
                sys.exit("Session refresh was not completed.")
            API_HEADER = create_auth()
            check_and_clear_cache_if_user_id_changed()
            print(f"{Fore.GREEN}[*] Session reloaded.{Style.RESET_ALL}")

        print(f"{Fore.GREEN}[*] Starting User Interface...{Style.RESET_ALL}")

    except Exception as e:
        print(f"{Fore.RED}STARTUP ERROR: {e}{Style.RESET_ALL}")
        sys.exit(1)

    init() 
    app = OnlySnapTUI()
    app.run()
