# Developer checks

Run the unit tests from the project folder:

```bash
python -m unittest discover -s tests -v
node --test tests/test_frontend.cjs tests/test_browser_extension.cjs
```

For browser checks with fictional data, run:

```bash
python tests/ui_fixture.py --port 8766
```

Open the printed localhost URL. The fixture uses the production server and web assets, with temporary session/settings files, three fictional creators per platform, a cancellable twelve-second download simulation, and an initially missing media tool that can be installed in simulation. All dependencies are reported ready. Edge and Chrome are simulated as available: browser login waits three seconds, supports cancellation, and saves only a fictional session into the temporary directory. No login browser opens. The fixture does not contact platforms, download executables, write media files or start child processes.

Simulated downloads create empty creator directories inside the disposable fixture root. **Open folder** uses the production job-to-folder lookup but mocks the file-manager launch. The fixture rejects folder choices outside its temporary directory. Use **Browse…** to choose a simulated destination, finish a download, change the preference, and verify that the completed job still displays and opens its original creator destination. Current-session history is cleared when the fixture restarts.

Check that **Preferences** appears above **Tools & setup**, **Midnight** uses distinct deep ink/indigo surfaces with restrained periwinkle accents and soft off-white text, and download icons are centered. Successful downloads should group repeated timestamps and finish with **Download completed.** after the statistics. Offline platform tests verify Windows-only automatic login and manual login on macOS/Linux, plus Explorer/Finder/Linux folder-opening dispatch; they do not open real browsers or file managers.

The fixture state identifies itself as **OnlySnap UI fixture**, and download/install/login logs label simulated activity. The browser still contains the ordinary help links to external websites; use the local controls for fixture verification.

**Trial OnlyFans** uses six fictional creators, local generated PNG avatars, search, and the production 24-creators-per-page contract. Its trial-links TXT file is created inside the disposable fixture directory and is already selected in Preferences. **Reload links** retains prior simulated removals and clears pending check confirmations; restarting the fixture resets the catalog. The fixture never starts the real trials worker or sends a platform request.

| Trial creator | Simulated result |
| --- | --- |
| **Solstice Studio** | Two valid seven-day trials; checking opens the confirmation dialog, and confirming consumes one checked link. |
| **Cedar Notes** | A definitive invalid result removes its link from the temporary TXT and catalog. |
| **Violet Atlas** | A Yoti verification response keeps its link and shows a message. |
| **Studio Cinder** | An unrecognized HTTP 400 keeps its link. |
| **Summer Archive** | A valid fourteen-day trial. |
| **Inkstone Press** | A valid three-day trial with initials instead of a profile photo. |

Trial confirmation is single-use and expires after five minutes. A claim without a successful check returns **Check this trial again before subscribing.** All checks and claims are simulated; no subscription occurs.

To reproduce an OnlyFans session failure, choose a creator scenario:

```bash
python tests/ui_fixture.py --port 8766 --creators-scenario expired
```

| Scenario | Expected result after loading OnlyFans creators |
| --- | --- |
| `ready` (default) | Three fictional creators load successfully. |
| `expired` | Loading ends with an expired-session message and a reconnect action. The saved session must no longer appear connected. |
| `verification` | Loading ends with a Yoti age-verification message and an action to open OnlyFans. The saved session is retained, downloads are blocked, and polling must not restart the check. |
| `denied` | Loading ends with an access-denied message; the app must not mislabel a blocked request as proof of an expired cookie. |
| `timeout` | A slow simulated worker reaches the creator deadline; loading ends with a retryable timeout. |
| `stalled` | A simulated worker waits indefinitely until the production discovery watchdog cancels it. Loading still ends with a retryable timeout. |

The fixture shortens the real creator discovery deadline to three seconds. Use `--creators-timeout 5` to change it (0.1–60 seconds). Both slow/stalled scenarios exercise production error handling; `stalled` specifically verifies the watchdog rather than returning a canned timeout immediately. The simulation uses no real worker subprocesses. Patreon remains successful in every scenario.

After a failure, switch to Connections and complete the simulated browser login or save the fictional OnlyFans JSON below, then load creators again. A successful save makes subsequent OnlyFans loads succeed, so the same fixture can verify recovery, creator loading and the connected state. Cancelling browser login keeps the prior session and does not repair an expired fixture session. Merely refreshing or retrying does not repair the fictional session. Restart the fixture to repeat the original failure. Production authentication messages are preserved so these checks exercise the real UI states.

For `verification`, the simulated login/save represents completing verification on OnlyFans; the fixture does not open OnlyFans or Yoti. In production, the user completes verification on OnlyFans and explicitly checks the existing saved session again. A successful check clears the verification state without requiring replacement cookies.

Settings and manual-paste actions affect only a temporary directory. For manual connection tests, paste this fictional OnlyFans Auth JSON:

```json
{"user-agent":"OnlySnap UI Fixture","user-id":"123456","x-bc":"fictional-fixture-value","sess":"fictional-session-for-ui-test"}
```

For Patreon:

```json
{"user-agent":"OnlySnap UI Fixture","cookie":"session_id=fictional-session-for-ui-test"}
```

The fixture stops automatically after thirty minutes. Use `--lifetime 60` for a shorter run, or interrupt it to stop immediately. Normal shutdown removes its temporary data. Production startup does not load or enable this fixture.
