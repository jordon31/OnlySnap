# OnlySnap

[![OnlySnap on GitHub](docs/github.svg)](https://github.com/jordon31/OnlySnap)
[![Join the OnlySnap Telegram group](docs/telegram.svg)](https://t.me/OnlySnap0)

OnlySnap saves posts from OnlyFans and Patreon to your computer. The new dashboard puts both platforms in one browser tab. Pick a few creators, start a download and follow the queue as it runs.

Windows opens the dashboard by default. On macOS and Linux you can open the same dashboard or use the terminal, including over SSH.

[What's new](CHANGELOG.md) · [Windows](#windows) · [macOS and Linux](#macos-and-linux) · [Connect an account](#connect-an-account) · [Manual setup and cookies](#manual-setup-and-cookies) · [Full scans](#why-did-i-get-a-full-scan) · [Developer checks](tests/README.md)

## Meet the new dashboard

Use the sidebar to switch between **OnlyFans** and **Patreon**. If you select a few creators on OnlyFans and then go over to Patreon, your selection will still be there when you come back.

### Find the creators you want

Press `/` to jump to search. You can look up a name or username, or use the **Paid**, **Free** and **Trial** filters to narrow down the list. The checkbox at the top selects everyone currently visible. Switch the filter to **Selected** to review your picks before you click **Download selected**.

The **Trial OnlyFans** tab has its own search. Pick a creator and click **Check trial** to see the details. You'll get a separate confirmation before you subscribe.

### Follow a download

Open **Downloads** to see the current creator, their place in the queue and the progress bar. You can stop the job with **Stop operation**. If you want to read an earlier message in the **Activity log**, turn off **Follow latest** so the page stops scrolling as new messages arrive.

Once the queue stops, you can select an earlier job under **Recent activity** to read its log or use **Open folder** to go straight to the files. The list lasts for the current session. Each job remembers where it saved the files, even if you change the download folder later.

### Make it yours

In **Preferences**, choose the light **Daylight** theme or the dark **Midnight** theme. You can also give OnlyFans and Patreon separate download folders. Folder changes save automatically. For other download settings, click **Save preferences**.

## Windows

1. Install **Python 3.10 or newer** with pip. Tick **Add python.exe to PATH** during setup.
2. Double-click `!RUN.bat`. If the browser doesn't open, copy the local address from the launcher.
3. If a media tool is missing or broken, OnlySnap opens **Tools & setup** for you. Click **Install missing tools**, then check **Application dependencies** on the same page. Working copies in `dmr`, `Site/dmr` or your system PATH are kept.
4. Choose **OnlyFans** or **Patreon**, then [connect your account](#connect-an-account). On Windows, **Open login window** is the easiest way to sign in.
5. In **Creators**, select who you want to download from and click **Download selected**.

Keep the launcher open while you use OnlySnap. Press **Ctrl+C** there to shut it down. Closing the browser tab leaves it running.

## macOS and Linux

You'll need Bash and Python 3.10 or newer with `venv` support. Open a terminal in the OnlySnap folder and run

```bash
bash './!RUN_LINUX-MAC.sh'
```

The first time, choose **2** to install packages in the project's `.venv`, then **3** to check the media tools. Choose **1** to start OnlySnap. If a tool still needs attention, the terminal shows its name and tells you when manual setup is needed.

Follow the sign-in prompts for your platform. If a session expires, choose **Refresh OnlyFans session** or **Refresh Patreon session** from the main menu.

**Option 4** adds the `onlysnap`, `onlyfans` and `patreon` commands. Open a new terminal to use them. If you move the folder or installed the shortcuts with an older launcher, run option 4 again.

Prefer the dashboard? Run `bash './!RUN_LINUX-MAC.sh' --web` and see [Manual setup and cookies](#manual-setup-and-cookies). The separate login window is available on Windows only.

### OnlyFans keyboard shortcuts

Use the arrow keys to highlight a creator and **Enter** to select them.

| Key | Action |
| --- | --- |
| **F2** | Open settings. Press **F2** again to save or **Esc** to cancel. |
| **F5** | Refresh the creator list. |
| **F6** | Toggle a full scan for the next download only. |
| **F8** | Start downloading. |
| **F9** | Stop after the current request finishes. |

## Connect an account

Choose **OnlyFans** or **Patreon** in the sidebar, then open **Connections**. The sign-in options and help panel change with the platform you select.

### Browser login on Windows

1. Select **Browser login**. You can leave **Login browser** on the recommended option or choose an available browser.
2. Click **Open login window**. This opens a separate browser profile for OnlySnap. If you're already signed in there, check that it's the account you want.
3. Sign in on the platform's own website and complete any checks it asks for. OnlySnap closes the login window when it finishes and starts loading your creators.
4. Go to **Creators**. If your list hasn't loaded yet, click **Check session & load**.

To use another account, choose **Switch account** instead. This leaves your everyday browser alone. If you cancel before the new login succeeds, OnlySnap keeps the previous saved session.

### Manual setup and cookies

On macOS, Linux and servers, the dashboard uses the manual connection screen. It's also available on Windows under **Connections → Paste manually**. Look for the **Manual cookie setup** panel on that page.

These are the same account pages linked in the app. Use them to check which account you're signed in to.

| Platform | Website | Account page |
| --- | --- | --- |
| OnlyFans | [OnlyFans](https://onlyfans.com/) | [OnlyFans Chats](https://onlyfans.com/my/chats/) |
| Patreon | [Patreon](https://www.patreon.com/) | [Patreon Messages](https://www.patreon.com/messages/?mode=user&tab=chats) |

**Keep session cookies private.** They can give someone access to your account. Leave them out of screenshots, bug reports and GitHub issues. Never send anyone your saved session files.

### If your creators don't load

- **Session saved but not checked** means OnlySnap still needs to confirm access. Open **Creators** and choose **Check session & load**.
- **Session expired** means it's time to reconnect. Use **Reconnect** in the dashboard. In the terminal, return to the main menu and choose **Refresh OnlyFans session** or **Refresh Patreon session**.
- **Verification required** means you need to finish the check on [OnlyFans](https://onlyfans.com/). Come back to **Connections** and click **Check again**.

To disconnect an account, open **Connections**, click **Remove** next to the platform and confirm with **Remove session**. Your downloaded files stay where they are. If you also want to sign out of the website in your regular browser, use the site's account menu.

## Why did I get a full scan?

Each OnlyFans account has its own list of posts for each creator. Two accounts can see different posts, so the first run with a second account may scan the whole profile. Switch back to the first account and OnlySnap can use its saved list again.

**A full scan checks the post list.** OnlySnap checks the files on disk separately. If you deleted two videos, select the same download folder and run that creator again. With the same naming settings, OnlySnap can skip the files you kept and download the two missing videos if your account still has access.

On later runs, OnlySnap usually checks just the newest posts when the media count goes up. It checks the full history again if the numbers don't add up or on the first run after seven days. You can change that interval with **F2** in the OnlyFans terminal.

To check everything now, tick **Rescan all posts** before clicking **Download selected**, or press **F6** in the terminal. The activity log tells you which scan ran and why.

## Where are my files?

The default folders are `Profiles/OnlyFans/` and `Profiles/Patreon/`. Click **Open folder** under **Downloads** to go straight to a creator's files on the computer running OnlySnap.

Changing **Preferences → Download folder** leaves your existing files in place. If you pick an empty folder, OnlySnap may download them again.

On a desktop, **Open folder** uses Explorer, Finder or your Linux file manager. If you're working over SSH, you can use the path shown under **Download folders**.

## Privacy

The dashboard runs on `127.0.0.1`. OnlySnap stores sign-in details in the project folder. Downloads that require DRM can send session information to an external DRM service. Keep your session files, browser profiles and logs private.

If OnlyFans asks you to verify your age, complete the check on OnlyFans. Only save content you have permission to download.

## 🔧 EXTRAS

- **Telegram** · [https://t.me/OnlySnap0](https://t.me/OnlySnap0)
