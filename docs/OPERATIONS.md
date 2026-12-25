# Running the dashboard day to day

## Routine use

- **The wall** is ambient: photos, clock, and the widgets you turned on. Touch
  the screen to reveal the playback bar and the round buttons (voice, keyboard,
  notes, calendar, settings); they fade again after a few seconds.
- **The phone** ([MOBILE.md](MOBILE.md)) does everything else: controls,
  notes, settings, restarts, updates, logs.
- **Screen schedule**: phone › Settings › Display and schedule › *Custom hours*.
  On/off times can cross midnight (for example on 7:00 AM, off 1:00 AM). At "off"
  the wall goes black, releases its wake lock and asks Windows to turn the
  monitor off; at "on" it wakes the monitor again.
- **Photos**: new files in the photo folder are picked up by the periodic
  rescan (default every 30 minutes) or by phone › Settings › Photos › *Scan for
  new photos*. Huge or damaged files are skipped, never retried in a loop.

## What recovers by itself

The **supervisor** (`windows\supervisor.ps1`, started by the scheduled task
"FamilyDashboard Supervisor") keeps two things alive separately: the backend
(`.venv\Scripts\python.exe app.py`) and the kiosk browser.

| Problem | Detected by | What happens |
|---|---|---|
| Backend crashes or exits | process exit | restarted after a backoff of 2, 4, 8 … seconds, capped at 300 s; the backoff resets after 10 minutes healthy |
| Backend hangs | `/health/live` polled every 10 s with a 5 s timeout; 3 misses in a row | process tree killed and restarted (same backoff) |
| Backend starts but never gets ready | `/health/ready` not 200 within 120 s | killed and restarted |
| Browser closed, crashed or killed | its process (own profile in `run\browser-profile`) disappears | relaunched with backoff; the "Restore pages?" prompt is suppressed |
| Wall page frozen or showing an error page | no display heartbeat for 180 s (sent every 30 s) while the backend is ready | browser restarted |
| Supervisor itself dies | Task Scheduler | restarted within 1 minute (task restart on failure) or 5 minutes (repeat trigger) |
| PC reboot | Task Scheduler | starts at sign-in |
| Network or NAS slow at boot | – | the backend starts anyway; the browser opens once `/health/ready` answers (an offline "Starting the dashboard" page is shown if that takes over 120 s) |
| Repeated trouble | 3 or more recoveries in 30 minutes | a Warning (Event ID 1001, source `FamilyDashboard`) in the Windows Application log, at most every 30 minutes, if `configure-kiosk.bat` registered the source |

The wall page recovers too:

- If the backend is down when the page starts, it retries with backoff and, from
  the second try, starts with the last saved settings.
- During an outage the current photo stays up, a small "Reconnecting to the
  dashboard service…" pill appears, and weather, news, calendar and notes show
  their last known content. When the backend returns the page reloads itself.
- Internet down: weather, news, commute and calendar show their last data,
  marked as stale. Photos and the clock need no internet.
- Photo folder (NAS) offline: photos already shown keep showing (the dashboard
  keeps display-sized copies in `cache\display`); a pill says the folder is
  offline. Scans keep the last photo list instead of emptying it.
- A corrupt `config.json` is moved aside to `config.corrupt-<time>.json` and
  the last good copy is restored. The phone shows a notice when this happened.

## Update and roll back

Updates come from the git branch the PC's copy tracks (normally `main` of the
repository it was cloned from). From the phone: System › **Check for update**,
then **Update now**. The supervisor:

1. refuses if tracked files were edited locally or the branch has diverged;
2. records the current version, stops the backend and fast-forwards to the
   upstream commit;
3. reinstalls dependencies only if `requirements.lock` changed;
4. starts the backend and waits up to 180 s for `/health/ready`;
5. on failure, goes back to the previous version (code and dependencies),
   remembers the bad version and will not install it again until a newer one
   appears.

**Roll back** returns to the version before the last update (one step). The
phone never chooses what to install. Git must be installed for updates; your
settings, notes, keys and photos are not in git and are never touched.

Manual update on the PC: `git pull --ff-only`, then `setup.bat` (refreshes the
dependencies), then phone › System › Restart dashboard.

## Where things are

All paths are relative to the install folder (for example `C:\FamilyDashboard`).

| File | Contents | Rotation |
|---|---|---|
| `logs\app.log` | backend: startup line (version, settings schema, boot id, Python, platform, supervised, how settings loaded, key store), subsystem events, `EXT <service> ok|error <ms> [error type]` for every external call, full tracebacks | 5 MB × 5 |
| `logs\watchdog.log` | supervisor: starts, health failures, every recovery with its reason, requests, updates | 5 MB × 5 |
| `logs\installer.log` | `setup.bat`, `configure-kiosk.bat`, `uninstall.bat`, dependency installs during updates | 5 MB × 5 |
| `logs\backend-console.log`, `.err.log` | the backend's own console output (useful if it crashed before logging started) | kept for the last 3 starts |
| `run\supervisor.json` | supervisor status (read by the phone's System tab) | rewritten every 5 s |
| `run\requests\` | restart/update requests from the phone and their results (`done\`, newest 50) | |
| `config-backups\` | previous `config.json` versions (newest 10), `config.last-good.json`, `config.pre-v2.json` (your original v1 file, kept for rollback) | |
| `cache\` | photo list and display-sized photo copies (safe to delete; rebuilt) | |

Logs never contain API keys, tokens, note text, calendar entries, voice text,
photo names or folder paths: paths become `<path>`, keys `<redacted>`.

## Diagnostics and support bundle

Phone › System shows health, supervisor state, restarts in the last 24 hours,
the last recovery reason, each external service's last latency and error type,
and any log (redacted) on screen.

**Download support bundle** produces a zip with `diagnostics.json`,
`versions.json`, a redacted config summary (locations, addresses, feed URLs and
paths replaced), the last 3000 lines of each log and the update state. It holds
no notes, calendar events, photos, keys or tokens; `manifest.json` inside lists
what was excluded. Send it with a description of the problem.

## Troubleshooting

| Symptom | Check | Fix |
|---|---|---|
| Wall shows "Starting the dashboard" for minutes | `logs\watchdog.log`, `logs\backend-console.err.log` | missing `.venv` → run `setup.bat`; port 5000 taken by another program → close it |
| "Reconnecting…" pill stays | phone › System, `logs\app.log` | the supervisor restarts the backend by itself; if it keeps failing, look for the error near the last `=== Family Dashboard` line |
| Phone cannot open the address | Tailscale on the phone | sign in to the same tailnet; on the PC `tailscale serve status` must show `http://127.0.0.1:5000` |
| Phone says "supervisor is not running" | Task Scheduler | the dashboard was started with `start.bat` or by hand; run `setup.bat` |
| Photos stop changing | phone › Settings › Photos | folder offline (a pill says so) or empty; run *Full rescan* |
| One photo never shows | – | it is damaged or larger than 210 megapixels / 400 MB; it is skipped |
| Calendar stops updating | phone › System › Services shows `calendar` failing with `RefreshError` | the Google token was revoked (password change, long inactivity): Settings › Calendar › Disconnect, then Connect again |
| Music silent | YouTube key set? internet up? | music needs the internet; the wall shows "Music is unavailable while offline" |
| Phone says "Music is turned off in Settings" | phone › Control › Music | tap *Turn on music*; while music is off the wall loads nothing from YouTube |
| Phone music card is stale or says "The wall has not reported yet." | is the wall page open? | the wall reports on every change and every 5 s while playing; phone › System › Restart browser |
| Cards are in odd places or one is missing | phone › Control › Wall display | check the density (*Photos only* hides every card but the clock) and the widget switches; *Use the recommended layout* resets every position |
| Text on a card is hard to read | phone › Control › Theme | try *Automatic* or a theme with the opposite light/dark treatment; each theme is contrast-checked over white and black photos |
| Volume buttons say "only on the Windows kiosk" | – | expected when testing on Mac/Linux |
| Update refused | phone › System last result | local edits on the PC (`git status`), no git, or no upstream branch |
| Dashboard does not start after a reboot | is anyone signed in? | sign in (Windows Hello / PIN). See INSTALL-WINDOWS.md |
| Settings look reset | phone shows a "recovered from a backup" notice | the config was corrupt and the last good copy was restored; `config.corrupt-*.json` holds the bad file |
