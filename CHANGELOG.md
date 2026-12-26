# Changelog

All notable changes to Family Dashboard. Newest entries at the top.

## 2.1.0 (2026-12-25, branch `feature/windows-kiosk-hardening`)

One ambient photo canvas, themes and a compact music player, all controlled
from the phone. Upgrade notes are in the README ("From 2.0 to 2.1").

### Themes
- 21 themes plus Automatic, generated from one source (`dashboard/themes.py` ->
  `static/themes.json`). Each theme's muted text, glass, border and accent are
  derived so text keeps 4.5:1 contrast over a worst-case photo. Automatic picks
  light or dark glass for each photo.
- Phone theme picker with a preview card per theme; tapping one previews it on
  the wall at once and saves it. The wall shows no theme controls.

### Combined layout
- One photo canvas: photos stay full screen with compact cards in three
  stacked columns (clock top left; weather, a short hourly forecast and traffic
  top right; upcoming events bottom left; pinned notes and
  music bottom right; news along the bottom). Cards stack instead of
  overlapping; tested at 1366x768, 1920x1080 and 4K at 100% and 200% scaling.
- Density from the phone: All widgets, Essentials or Photos only, plus a switch
  per widget and *Use the recommended layout*. Positions stay configurable.
- Photo shade strength is adjustable from the phone from 0–100. It affects only
  the edge gradients behind text; the brighter default is 45.
- The phone mirrors wall state every two seconds: photo position, slideshow
  running/paused, screen state and the open panel. Active controls update when
  the wall changes locally or from another phone.
- News refresh and ticker movement are independent: RSS checks happen in the
  background, unchanged articles no longer restart the animation, and cross-feed
  duplicate headlines collapse to one. The 40-story cap reserves an equal base
  share for each active feed before filling remaining slots by recency, so one
  busy publisher cannot crowd out the others. Known shipped lists are upgraded
  to live BBC, NPR, The Seattle Times, TechCrunch, The New York Times, current
  WSJ and CNBC feeds; a family-customised list is preserved. `/api/news` and the
  logs report article and per-source counts. Each loop now moves the complete article-set width before
  rewinding; the previous percentage transform measured the visible track and
  could repeat the first headlines without ever reaching later ones. A short
  article set also occupies one full ticker width before repeating, so a
  headline does not appear twice on screen at once. The wall adopts changed
  cached news within a minute. A selected ticker speed overrides the OS
  reduced-motion fallback instead of being silently forced to 120 seconds per
  loop.
- Scheduled-off hours can show a dim analog clock, the next on-time and a
  one-hour wake button. A setting retains the option to turn the monitor fully
  off; the phone can wake either mode for one hour.
- The wall's bottom control dock now has a QR button for reopening phone
  onboarding without entering Settings; the QR card has an immediate close
  button and still auto-closes after two minutes.
- New calendar card on the wall (up to 6 events). Clock and note colours left
  at the default white now follow the theme.
- The on-screen keyboard shows its emoji row only for notes.

### Music
- Compact player on the wall and the phone: previous, play/pause, next, mute,
  volume, search, artwork, track, artist, progress and up next (queue of at
  most 25). Wall search uses the on-screen keyboard; phone search uses the
  phone's keyboard. The compact wall card has an independent 50–150% scale.
- Search filters for embeddable, syndicated videos. If YouTube still rejects a
  result at playback time, the player skips it and tries the next queued result;
  after all results fail it clears the queue and asks for another search.
- The 12 most recent successful search terms persist on the PC and appear as
  quick-access chips on both phone and wall, with a one-tap clear action. Terms
  are excluded from logs and support bundles.
- The wall reports its player state to the phone (`/api/display/music`, in
  memory only). With music turned off nothing from YouTube loads and a play
  request fails with "Music is turned off in Settings".

### Settings and migration
- Schema v3: `display.theme`, `display.density`, `calendar.showWidget`,
  `calendar.widgetPosition`, `calendar.widgetEvents`, `notes.showOverlay`,
  `commute.show`, `music.volume`. Migration keeps
  `config-backups/config.pre-v3.json`, maps the old overlay theme and moves only
  positions still at the old defaults.
- Schema v4 replaces only the exact retired shipped WSJ feed pair and keeps a
  direct v3 upgrade in `config-backups/config.pre-v4.json`. Custom feeds stay
  unchanged.
- Schema v5 expands the known four- and six-feed shipped lists with current WSJ,
  CNBC and New York Times URLs, keeps a direct v4 backup in
  `config-backups/config.pre-v5.json`, and preserves every other list.

### Existing-PC setup
- `setup.bat` now checks Python, Git, Chrome/Edge and Tailscale, skips usable
  prerequisites and installs only missing packages through winget.
- Setup stops the existing scheduled supervisor, a manual `start.bat` loop and
  only this dashboard's backend/browser processes after prerequisite checks,
  then restarts the supervised dashboard after installation. A process that
  exits during shutdown is treated as already stopped, and any later setup
  failure restores the previous scheduled task.
- A newly installed or disconnected Tailscale client opens for sign-in; once
  connected, setup configures private Serve access automatically.

### Tests and docs
- Theme tests for every theme (tokens, contrast, JSON in sync), browser tests
  for overlap at every size, density and visibility from the phone, every theme
  on a full wall, the theme picker, wall search with the on-screen keyboard,
  and phone commands driving the wall player (offline fake YouTube API).
- README, MOBILE, OPERATIONS, ARCHITECTURE, DEVELOPMENT and agent notes updated.

## 2.0.0 (2026-12-25, branch `feature/windows-kiosk-hardening`)

Hardened for an unattended, keyboardless wall PC. Upgrade notes are in the
README ("Upgrading from v1").

### Windows reliability
- PowerShell installer (`setup.bat` -> `windows/install.ps1`): isolated `.venv`,
  hash-checked `requirements.lock`, Python and Chrome/Edge discovery, per-user
  non-elevated scheduled task at sign-in plus a 5-minute repeat. Replaces the
  Startup-folder launcher that bypassed every restart loop (moved aside, not
  deleted).
- Supervisor (`windows/supervisor.ps1`): restarts the backend on exit, on hang
  (3 failed `/health/live` polls) and when not ready in 120 s, with backoff
  2-300 s; supervises the kiosk browser separately and relaunches it when killed
  or when the wall stops sending heartbeats; offline start page; Event Log
  warning on repeated recovery; `run/supervisor.json` status. Windows Core Audio
  calls run in a short-lived helper, so a pycaw/COM/driver failure cannot terminate
  the dashboard server.
- Phone-triggered update (fast-forward only, health-gated, automatic rollback,
  bad-version guard) and one-step rollback.
- `configure-kiosk.bat` no longer disables the lock screen or sign-in after
  sleep; `-RestoreLockDefaults` removes what v1 set. `start.bat` is a bounded
  manual fallback; `uninstall.bat` removes autostart and keeps all user data.

### Phone remote and command path
- Direct, validated actions (`/api/actions/<name>`) replace the Gemini-mediated
  remote; the wall receives display commands over a long-poll channel and
  acknowledges them, so the phone shows whether the wall did it.
- Every setting is on the phone (form generated from the server schema),
  including write-only API keys, the photo folder browser, Google Calendar
  sign-in (with a paste-back for Desktop OAuth clients), screen schedule,
  diagnostics, logs, support bundle, restarts, update and rollback.
- QR onboarding card on the wall for the private Tailscale address. The wall's
  settings button opens the phone UI in a side panel; the old wall settings
  panel is gone.

### Security and data
- Loopback-only bind; phone access through Tailscale Serve. Host allowlist,
  CSRF header/Origin/Fetch-Metadata checks, JSON-only bodies, 1 MB limit, CSP
  and security headers. Errors no longer leak exception text.
- API keys moved from `config.json` to Windows Credential Manager (0600 file
  fallback) and are never sent to a browser. OAuth gained `state`, expiry and
  timeouts.
- Config validated on save, migrated v1 -> v2 with `config-backups/config.pre-v2.json`,
  backups of every save (newest 10), last-good copy, automatic recovery from a
  corrupt file. Notes and config read-modify-write hold their locks.
- Image work bounded: decompression-bomb guard back on (210 MP), 400 MB file
  cap, two decode slots, display-sized cached copies. Large NAS scans expose
  Connecting, Reading folders, Processing and Finishing phases; cached photos
  keep playing without a stale offline warning during enumeration. Full rescan
  reuses metadata for unchanged files and retries only changed or previously
  unreadable files instead of decoding the entire NAS again. Switching the same
  library between hostname and IP UNC roots rebases cached paths while preserving
  photo ids and display copies.
- External text escaped everywhere (RSS, stocks, calendar, notes, YouTube,
  commute); feeds fetched with timeouts and a size cap; last-known data when a
  service fails.

### Wall display
- Fonts and icons bundled; no CDN; YouTube loads only for music.
- Bootstrap retries, saved settings when the backend is down, a reconnecting
  pill, photos held during outages, automatic reload after recovery.
- Scales from 1366x768 to 4K at any Windows DPI; larger type for viewing
  distance; touch reveals controls; empty state; screen schedule across
  midnight with a screen wake lock. Larger defaults for new installs (existing
  configs keep their values).
- Fixed a stray `}` after `#pinned-note` in `styles.css`.

### Logs, diagnostics, tests, docs
- `logs/app.log`, `logs/watchdog.log`, `logs/installer.log`, rotated and
  redacted (keys, tokens, e-mails, paths); startup line with version, schema and
  boot id; `EXT` latency/error lines; no note, calendar, voice or photo content.
- `/api/diagnostics`, redacted log tails and a support bundle.
- pytest (config, secrets, perimeter, OAuth, notes, photos, feeds, actions,
  diagnostics), Playwright wall and phone tests with screenshots, Pester static,
  unit, update and contract tests on Linux pwsh, a Windows-only supervisor
  integration test, and CI workflows for Ubuntu and Windows (prepared; not run
  because the branch has not been pushed).
- New docs: INSTALL-WINDOWS, MOBILE, OPERATIONS, ARCHITECTURE, DEVELOPMENT.
  `docs/documentation.html` (a drifted copy of the README) now points to them.
- Dependencies pinned; added `keyring` and `segno`.

## 2026-05-23

### Server hardening (`1afdac8`)
- Background-thread crashes now logged via `threading.excepthook` (previously silent).
- `scan_photos` wrapped in `try/finally` with a non-blocking lock so the `scanning` flag never gets stuck and concurrent scans no longer race on `photo_manifest`.
- All `photo_manifest` reads/writes guarded by `_manifest_lock`; readers snapshot the list before iterating.
- `voice_history` mutations under `_voice_lock`.
- Atomic write for the photo manifest cache file.
- `update_config` deep-merges the POST body into the existing config and validates required top-level keys, so a partial POST cannot wipe sections.
- `request.get_json(silent=True)` everywhere (no more bare `request.json` raising on bad input).
- Calendar / commute / voice paths replace bare `except: pass` with logged warnings.
- `feedparser` `bozo` warnings logged for news + stocks feeds.
- `oauth_start` and `oauth_callback` return HTTP 500 on error; missing `credentials.json` returns 400.
- Flask `secret_key` persisted to `.secret_key` (gitignored), so sessions survive restart.
- HEIF opener registered once at module load (was per-photo, twice).

### Switched to waitress (`1afdac8`)
- Production server is now `waitress` (8-thread pool) instead of the Flask dev server. Flask dev server remains as a fallback if waitress is missing.
- `requirements.txt` adds `waitress>=3.0.0`.

### Volume API regression fix (`57f27db`)
- `_get_volume_interface` walks `speakers._dev` again to support newer pycaw (20251023+), which wraps `IMMDevice` in an `AudioDevice` object that doesn't expose `.Activate` directly.

### News pipeline (`54b2345`, `f1270bf`)
- Articles sorted newest-first by `published_parsed`; anything older than 24h is dropped.
- Background `news_refresh_loop` keeps the RSS cache warm regardless of frontend polling.
- Conditional GET via per-feed `etag` / `modified`; 304 responses short-circuit without reusing stale entries.
- Per-feed entry limit raised from 10 to 20 before the final cap of 40.
- Empty-fetch guard: if all feeds return zero articles, the cache is not poisoned and `lastFetch` does not advance.
- Cross-feed dedup was added then removed — the current feed set has minimal overlap and the extra logic wasn't paying for itself.

### Slideshow portrait-pair fix (`5f69618`)
- When `pairPortraits` is on, the partner photo no longer reappears on the left after the pair advances. `renderSlide` now sets `nextStartIndex` to skip past the partner.
- `nextSlide` reshuffles the deck when the index wraps, so order varies between full passes.
- `prevSlide` is a real function backed by `slideHistory`, replacing the buggy `currentIndex -= 2` math that didn't account for portrait pairs.
- ArrowLeft now binds to `prevSlide` (ArrowRight already bound to `nextSlide`).

## 2026-05 (earlier)

### Music widget (`2da79bb`, `4154f1c`)
- Progress bar, up-next list, shuffle, repeat.
- Controls separated into their own row.

### Initial public release (`a59045c`, `4d46a83`)
- Family Dashboard v1.0.
- README added; PII scrubbed from documentation.
