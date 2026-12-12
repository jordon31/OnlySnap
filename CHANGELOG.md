# Changelog

## A new look for OnlySnap before we leave 2026 behind — December 12, 2026

If you're coming from **1.0.7** on Windows, double-click `!RUN.bat` as usual. This time, your browser will open.

**OnlySnap 1.1.0 introduces our first browser dashboard.** It runs on your computer and brings OnlyFans and Patreon together in one window. You can sign in, pick creators, follow a download and open the finished files without going back to the terminal. If you like using the terminal, it's still there.

### Your first run

- If a media tool is missing or broken, the dashboard opens **Tools & setup** on startup. You choose when to install it. Anything that's already working stays in place.
- Pick a platform in the sidebar and open **Connections**. On Windows, **Open login window** uses a separate browser profile. You don't need an extension. **Switch account** lets you sign in as someone else without signing out of your everyday browser.
- In **Preferences**, choose a download folder for each platform. The dashboard and terminal use the same folders. You can also switch between **Daylight** and **Midnight**, the new light and dark themes.

### From your creator list to your files

**Creators** shows profile pictures and membership details. Press `/` to search by name or username, filter by membership and select several creators at once. If you switch over to Patreon, your OnlyFans selection will still be there when you get back.

Click **Download selected**. The **Downloads** screen shows the current creator, your progress through the queue and a live activity log. Turn off **Follow latest** to read an earlier message, or use **Stop operation** to stop the queue.

**Recent activity** keeps your download history for the current session. On desktop, click **Open folder** next to a creator to find the files. It takes you to the original folder even if you've changed your preferences since then.

### OnlyFans Free Trials

Open **Trial OnlyFans** in the sidebar to browse the catalog. Links are grouped by creator, so the same profile won't fill the page with duplicate cards. You can check a trial before deciding whether to subscribe. Subscribing takes a separate confirmation.

Profile pictures load in the background without shuffling the cards around. If a check fails and OnlySnap can't tell whether the link still works, it keeps the link for later.

### Faster updates on large profiles

If a creator posts one new video, OnlySnap can usually find it by checking the newest posts. Each OnlyFans account keeps its own post history, so switching back to a previous account brings back its saved list.

A new account may still need a full scan. That checks which posts the account can see. With the same folder and naming settings, OnlySnap can skip files already on disk and pick up missing ones. The log explains why a full scan ran. Choose **Rescan all posts** to request one for the next download.

### macOS, Linux and the terminal

- The launcher installs packages in the project's `.venv`. The `onlysnap`, `onlyfans` and `patreon` shortcuts pick it up automatically.
- The terminal remains the default on macOS and Linux. To try the dashboard, run `bash './!RUN_LINUX-MAC.sh' --web`. Both interfaces offer manual sign-in.
- The OnlyFans controls now fit in an 80×24 terminal over SSH. Press **F2** for settings or **F6** to scan all posts once.

### Other fixes

- Updated OnlySnap for changes to the OnlyFans feed and fixed repeated requests for the same page. An interrupted refresh keeps your last complete creator list.
- Fixed a Windows startup freeze and a case where **Connections** got stuck on “Checking session…”.
- OnlySnap now distinguishes expired sessions from verification requests. If OnlyFans asks for verification, complete it on OnlyFans and click **Check again**.

### DRM server

We moved the DRM service to a new server to reduce the extra age verification prompts some users saw with the old EU server. OnlyFans may still ask you to verify your age.

[Windows setup](README.md#windows) · [macOS and Linux setup](README.md#macos-and-linux) · [Connect an account](README.md#connect-an-account)

## [1.0.7] - 2026-06-17

### Fixed
- **macOS Cookie Invalidation:** Fixed critical issue where OnlyFans and Patreon sessions were being immediately invalidated on macOS. Root cause: macOS ships with LibreSSL instead of OpenSSL, producing a TLS fingerprint that Cloudflare detects as a bot.
- **macOS API Calls:** Replaced `requests` with `curl_cffi` (Chrome TLS impersonation) on macOS for all OnlyFans API calls. Cloudflare no longer blocks them.
- **macOS Cookie Validation Loop:** Skipped the startup cookie validation API call on macOS (which was itself triggering Cloudflare and killing the session). Now checks locally that `sess=` exists in Auth.json.
- **Cookie Validation Case Bug:** Fixed `"Cookie"` vs `"cookie"` case mismatch that caused macOS to always report cookies as missing.
- **Patreon Captcha Timeout:** Increased Playwright timeout from 15s to 60s and added a 2-minute wait loop for Cloudflare captcha completion on Patreon (Windows/Linux).
- **LibreSSL Warning:** Suppressed the `NotOpenSSLWarning: urllib3 v2 only supports OpenSSL 1.1.1+` warning on macOS.

### Added
- **macOS Clipboard Mode:** On macOS, auto-scrape now bypasses Playwright entirely (which causes session invalidation) and uses clipboard mode with step-by-step instructions for both OnlyFans and Patreon.
- **Retry Loop (macOS):** If the user pastes invalid or incomplete headers in clipboard mode, the script keeps asking until valid headers are provided — never enters the TUI with broken cookies.
- **Runtime Cookie Expiry Detection:** Added 401/403 detection in `api_request()` — if cookies expire during usage, a clear error message is shown instead of silent failures.
- **macOS Quarantine Fix:** Added `xattr -r -d com.apple.quarantine` instructions to README with `$(whoami)` for automatic username resolution.

### Changed
- **README.md Updated:** Added macOS known issue section, manual cookie setup tutorials (OnlyFans + Patreon), quarantine fix, and simplified the headless/clipboard sections to reference the macOS tutorial.

--------------------------------------------
## [1.0.6] - 2026-06-16

### Added
- **Patreon Full Integration:** Complete Patreon downloader TUI (`Patreon.py`) with creator list, collection/feed sync, caching, and parallel downloads.
- **Auto Cookie Scrape:** Both OnlyFans and Patreon now have auto cookie scrapers (`cookie-onlyfans.py`, `cookie-patreon.py`) that open your actual browser profile, grab cookies, and save them to `Auth.json` automatically. No more manual copy-paste from DevTools.
- **Multi-Browser Support:** Auto-detects and supports Chrome, Brave, Edge, Opera, Opera GX, Firefox, and Vivaldi on Windows, macOS, and Linux. Opens your real browser profile (not a new one).
- **Linux / macOS Launcher:** New `run.sh` script with the same 4 options as `!RUN.bat`. DRM tools install via package managers (Homebrew on macOS, apt/dnf/pacman/apk on Linux) and GitHub releases.
- **PATH Commands (Option 4):** Register `onlyfans`, `patreon`, and `onlysnap` as global terminal commands. Works from any folder, any drive. Re-run Option 4 after moving the project folder to update paths.
- **Patreon SPAM LIKE:** Auto-like all viewable posts from a creator. Skips locked posts and already-liked posts. Button only appears when `x-csrf-signature` is set in Auth.json. Stops immediately on rate limit (429).
- **Auto Update Check:** Both `OnlyFans.py` and `Patreon.py` check for updates on startup by comparing local version with GitHub.
- **Centralized Versioning:** `OnlyFans.py` and `Patreon.py` dynamically read `CURRENT_VERSION` and `GITHUB_RAW_URL` from the main `OnlySnap.py` — change it in one place.
- **Dependency Management:** New `Site/requirements.txt` file. `!RUN.bat` Option 2 replaced "Auto Paste" with "Install Requirements" (`pip install -r`).
- **DRM Tools Installer:** Option 3 downloads FFmpeg, mp4decrypt (Bento4), and N_m3u8DL-RE with correct URLs per platform and architecture (x64/arm64).
- **Headless / Server Mode:** Cookie scripts auto-detect headless Linux (no GUI) and prompt for manual cookie input in the terminal.
- **Browser Close Detection:** Added `is_browser_running()` check using `tasklist` (Windows) / `pgrep` (Linux/macOS) before launching cookie scrape to prevent profile lock conflicts.

### Changed
- **`!RUN.bat` Overhauled:** Now has 4 options (Run, Install Requirements, DRM Tools, Add to PATH) instead of the old 2-option layout.
- **README.md Rewritten:** Full documentation covering all features, browser support table, project structure, and setup for all platforms.

--------------------------------------------
## [1.0.5] - 2026-03-27

### Fixed
- **DRM Handling:** Prevented the script from saving corrupted/unplayable .mp4 files when the key server is offline. The script now safely skips these files. Because no broken file is saved, the script will naturally try to download them again the next time you sync that specific creator.
- **Dump Json:** Improved
- **New Site:**  Patreon integration so the file structure will change (next update)

--------------------------------------------
## [1.0.4] - 2026-03-13

### Fixed 
- **API Adaptation:** Updated the downloader to handle the recent OnlyFans API change. Photo post responses shifted from arrays to objects ({"list": [...]}); the script now correctly parses the new format to prevent skipped downloads.

⚠️⚠️ ***NEED DELETE OLD CACHE***⚠️⚠️

### Added 
- **Dynamic Text Watermark:** New feature to automatically apply a customizable watermark to photos. It auto-detects resolution to ensure perfect scaling and includes a subtle semi-transparent background for readability.
- **Custom Filename Prefix:** Added the ability to set a personalized prefix (e.g., @YourTag or any) for all downloaded files directly from the settings.
- **New Dependency:** Added `Pillow` (PIL) 
--------------------------------------------
## [1.0.3] - 2026-03-09

### Fixed
- **Chats DRM:** Fixed and now full supported

--------------------------------------------
## [1.0.2] - 2026-02-25

### Added
- **Chat DRM Support:** Added suppart for downloading DRM-protected media from direct messages. *(Note: This feature is currently untested as I haven't encountered DRM-protected chat content to fully verify it yet).*
- **External API Update:** Updated the external backend API to properly handle and route license requests for encrypted chat messages using the `/drm/message/` endpoint.

### Fixed
- **Completion Message Crash:** Fixed a `NameError` crash caused by a typo (`total_global_failes` -> `total_global_files`) that occurred when no new files needed downloading.
- **Debug Logging:** Fixed an issue where debug logging would silently fail.
- **DRM Race Condition:** Fixed a critical race condition during parallel DRM downloads.
