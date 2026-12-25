# Family Dashboard — Agent Onboarding Notes

For AI coding agents and new contributors. User docs: `README.md` and `docs/`
(INSTALL-WINDOWS, MOBILE, OPERATIONS, ARCHITECTURE, DEVELOPMENT).

## What this is

A Flask app that drives a wall-mounted Windows kiosk (photo slideshow plus
weather, news, stocks, calendar, notes, music, optional Gemini voice, commute)
and a phone remote at `/remote`. Production: Windows 10/11, Chrome (Edge
fallback) in kiosk mode on `http://127.0.0.1:5000/`, kept alive by
`windows/supervisor.ps1` from a per-user scheduled task. Phones reach it only
through Tailscale Serve. No build step, no frontend framework.

## Run and test

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python app.py                              # 127.0.0.1:5000
.venv/bin/python -m pytest -m "not browser"          # unit/API (offline)
.venv/bin/python -m playwright install chromium && .venv/bin/python -m pytest -m browser
.venv/bin/ruff check . && .venv/bin/bandit -c pyproject.toml -r app.py dashboard
FD_TEST_PYTHON=.venv/bin/python pwsh -NoProfile -Command "Invoke-Pester -Path tests/windows"
```

Run the relevant tests before every commit and the full set before finishing.
Browser tests fail on any console error (CSP violations included) and on any
non-local request. If Playwright's Node fails with `libatomic`, set
`PLAYWRIGHT_NODEJS_PATH=$(command -v node)`.

## Layout

```
app.py                  entry: logging, blueprint wiring, errors, voice, status, volume/screen, main()
dashboard/paths.py      every file location (DASHBOARD_HOME, default = repo dir)
dashboard/config_store.py, config_schema.py   load/validate/migrate/backup config; schema drives the phone form
dashboard/secrets_store.py   write-only keys (keyring / 0600 file), Google client in credentials.json
dashboard/security.py   Host allowlist, CSRF (X-FD-Request + Origin + Sec-Fetch), CSP, headers
dashboard/photos.py     scan, bounded decode, display-sized cache, /api/photos, /api/photo/<id>
dashboard/feeds.py      weather, news, stocks, commute with timeouts and last-known data
dashboard/gcal.py       Calendar + OAuth (state, PKCE, phone paste-back)
dashboard/notes.py      notes.json with one lock across read-modify-write
dashboard/commands.py   /api/actions/*, wall long-poll channel, acks, /api/display/music (in-memory player state)
dashboard/themes.py     the 21 themes + Automatic; derives contrast-safe tokens; writes static/themes.json
dashboard/health.py     /health/live, /health/ready, display heartbeat
dashboard/diagnostics.py, onboarding.py, supervisor_link.py, lookup.py, settings_api.py
dashboard/atomic.py, bus.py, telemetry.py, redact.py, version.py   shared primitives
templates/index.html    wall; static/wall-core.js (FD.*, themes), app.js (widgets, Music), wall-channel.js,
                        wall.css (combined layout, cards), styles.css (panels, keyboard)
templates/remote.html   phone; static/mobile/{api,settings,main,display,music}.js, remote.css
static/vendor/          bundled fonts + Font Awesome (licences in LICENSES.md)
windows/                FamilyDashboard.psm1 (+ .Update.psm1), install/supervisor/uninstall/configure-kiosk .ps1, offline.html
tests/                  pytest; tests/browser (Playwright); tests/windows (Pester); tests/support (netguard, fakes)
backups/v1-pre-voice/   old code snapshot, not used, excluded from lint
```

## Conventions

- **One module per concern** under `dashboard/`, with its Flask blueprint. New
  backend features get a module; keep `app.py` as wiring.
- **Logging**: `log = logging.getLogger("dashboard")`, subsystem prefix
  (`PHOTOS ...`, `EXT weather ok 120ms`). External calls go through
  `telemetry.timed(service)`. Never log note text, calendar content, voice
  text, photo names/paths, keys or tokens: log ids and counts. The redacting
  formatter is a safety net, not permission.
- **Writes**: `dashboard.atomic.atomic_write_json` for every user-state file.
  Hold the owning lock across read-modify-write (`config_store.update`,
  `notes.mutate`).
- **Errors**: JSON with an HTTP status; never echo exception text to clients.
  Catch specific exceptions; a broad `except Exception` needs a `# noqa: BLE001`
  reason and must log (`log.exception` in loops).
- **Requests**: `request.get_json(silent=True)`, validate every field.
- **Frontend**: no inline `<script>`, no inline event handlers, no
  `javascript:` URLs (the CSP blocks them). External text goes in with
  `textContent` / `el()` or `escapeHTML()`. Every POST/PUT/DELETE sends
  `X-FD-Request: 1` (the phone's `api()` and the wall's fetch shim do it).
  Asset URLs carry `?v={{ asset_version }}`.
- **Settings**: add a field to `config.example.json` *and* `config_schema.py`
  (a test enforces that every example key is in the schema; the phone form is
  generated from it). The wall reads `config.*` in `applyConfig()`.
- **Actions**: a new phone control is a validator in `commands.py`
  (`DISPLAY_ACTIONS` for the wall, `SERVER_VALIDATORS` + a registered handler
  for the server) and, for display actions, a handler in `static/wall-channel.js`.
- **Themes**: change `dashboard/themes.py` only, then run
  `python -m dashboard.themes`; never hand-edit `static/themes.json` or add
  theme colours to CSS. Wall CSS uses the `--fd-*` variables. A clock or note
  colour of `#ffffff` (the default) means "follow the theme".
- **Wall layout**: widgets live in `.region` elements (`region-tl` ...
  `region-br`, three columns); `applyPosition()` moves a widget's element into
  the region its position names. Never position a card with absolute pixels;
  stack it in a region. Density is `html[data-density]` + CSS.
  `tests/browser/test_layout.py` checks overlap at every wall size.
- **Music**: the wall's `Music` object in `app.js` owns playback and reports
  state with `Music.report()`; the phone sends display actions and reads
  `/api/display/music`. Load nothing from YouTube unless `music.show` is on.
- **Wall text fields** that need the on-screen keyboard carry `data-vkb`.
- **PowerShell**: Windows PowerShell 5.1 syntax only (no `??`, ternary, `&&`;
  `PSUseCompatibleSyntax` checks it), ASCII-only files, CRLF via
  `.gitattributes`. Pass `[NullString]::Value`, not `$null`, to .NET string
  parameters. Pure logic goes in the `.psm1` so Pester can test it on Linux.
- Commits: Conventional Commits (`fix(scope): ...`). Do not push unless asked.

## Concurrency

| Lock | Protects |
|---|---|
| `config_store._lock` (RLock) | config cache and every load/save/update |
| `notes._lock` (RLock) | notes.json read-modify-write |
| `photos._manifest_lock` / `_scan_lock` | manifest dict / one scan at a time (non-blocking) |
| `photos.DECODE_SLOTS` | at most 2 image decodes |
| `commands._cond` | command queue, statuses, long-poll waiters (max 4) |
| `feeds._locks[...]` | one fetch per feed type at a time |
| `secrets_store._lock`, `telemetry._lock`, `health._lock`, `bus._lock` | their small dicts |

Background threads start only in `start_background()` from `main()`
(importing `app` starts nothing): `auto-scan`, `news-refresh` (watched by
`/health/ready`), plus short-lived `photo-scan`, `*-refresh-once`,
`photo-source-probe` (bounded NAS check) and the `fs-lookup` pool (bounded
folder browsing). Waitress has 16 threads; each wall long-poll holds one.

## Gotchas

- **Loopback only.** Do not add a LAN bind; phone access is Tailscale Serve.
  `resolve_bind()` refuses non-loopback hosts.
- **Host allowlist**: requests with other Host headers get 400. Test clients
  default to `localhost`, which passes.
- **CSP**: Playwright `wait_for_function("string")` needs eval and fails under
  the CSP; use selectors or `evaluate(() => ...)`.
- **Root zoom**: `wall-core.js` zooms `<html>` from a 1920x1080 reference. Do
  not use `vw`/`vh` in wall CSS (they overflow under zoom); use `%`/`inset`.
- **pycaw compat**: `_get_volume_interface` walks `speakers -> ._dev` for newer
  pycaw. Don't simplify without testing on Windows.
- `opencv-python-headless`, not `opencv-python`. HEIF opener registers once in
  `photos.py`.
- Photo ids are kept from the cached manifest; new files get sha256-based ids.
  `/api/photos` never exposes paths.
- The wall reloads itself when the backend's `boot_id` changes; a fresh wall
  starts at the newest command (no replay).
- `invalid_grant` / RefreshError on Calendar means the Google token was revoked;
  reconnect from the phone.
- Kiosk Chrome caches aggressively; `asset_version` changes when any static file
  changes, and the supervisor restart reloads everything.

## When you finish a change

1. Run the relevant suites (above), `ruff`, `bandit`, `git diff --check`.
2. Update `docs/` if behaviour, defaults or scripts changed, and this file if an
   agent would need to know (a lock, a thread, a gotcha).
3. Add a `CHANGELOG.md` entry.
