# Architecture and security model

## Components

```
Phone (Tailscale app) ──HTTPS──> Tailscale Serve on the PC ──http──> 127.0.0.1:5000
                                                                          │
Kiosk browser (Chrome/Edge, own profile) ──http──────────────────────────>│ waitress (16 threads)
                                                                          │ Flask app (app.py + dashboard/)
windows\supervisor.ps1 ── /health/live, /health/ready ───────────────────>│
          ▲                                                               │
          └──── run\requests\*.json  <── restart / update / rollback ─────┘
          └──── run\supervisor.json  ──> read by /api/diagnostics
Task Scheduler "FamilyDashboard Supervisor" (at sign-in + every 5 min) ──> supervisor.ps1
```

- **Backend**: Flask, served by waitress on `127.0.0.1:5000` only. `app.py`
  wires the modules in `dashboard/`, one per concern, each with its routes:
  `config_store`/`config_schema` (settings), `secrets_store` (keys),
  `security` (perimeter), `photos`, `feeds` (weather, news, stocks, commute),
  `gcal` (calendar + OAuth), `notes`, `lookup` (folder browser, search),
  `commands` (actions + wall channel), `health`, `diagnostics`, `onboarding`,
  `supervisor_link`, plus shared `paths`, `atomic`, `bus`, `telemetry`,
  `redact`, `version`.
- **Wall page** (`templates/index.html`): `static/wall-core.js` (recovery,
  offline content, scaling, themes), `static/app.js` (slideshow, widgets and
  the `Music` player), `static/wall-channel.js` (command channel + heartbeat),
  `static/wall.css` (the combined layout and cards).
- **Themes**: `dashboard/themes.py` is the only source. Each theme gives a
  canvas, text and accent colour and a light or dark treatment; the module
  derives the rest (muted text, glass, border, accent ink, shade) by raising
  the glass opacity until text reaches 4.5:1 over a worst-case photo (white
  behind dark glass, black behind light glass). It writes `static/themes.json`,
  which the wall and the phone both read; a test fails if the two differ.
  The wall sets the tokens as CSS variables on `<html>`. *Automatic* measures
  each photo's brightness on a tiny canvas and picks Museum Black or Nordic Fog.
- **Combined layout**: the overlay layer is three columns (left, center,
  right), each with top, center and bottom regions (`region-tl` ...
  `region-br`). A widget's position setting names its region and the wall moves
  the card's element there; cards in a region stack instead of overlapping.
  Density is `html[data-density]` and plain CSS rules. The browser tests check
  that no two cards overlap at 1366x768, 1920x1080, and 4K both at 200%
  Windows scaling and at 100%.
- **Music**: the wall owns playback (YouTube IFrame API, loaded only while
  `music.show` is on). Phone controls are display actions (`play_music`,
  `music_toggle`, `next_song`, `prev_song`, `music_mute`, `music_volume`,
  `music_play_index`). The wall posts its player state (track, queue of at most
  25, volume, mute, progress) to `POST /api/display/music` on every change and
  every 5 s while playing; the phone reads `GET /api/display/music`. The state
  is kept in memory only and never logged.
- **Phone page** (`templates/remote.html`, `static/mobile/*.js`): ES modules;
  the settings form is generated from `/api/config/schema`.
- **Supervisor** (`windows/*.ps1`, Windows PowerShell 5.1): see
  [OPERATIONS.md](OPERATIONS.md) for its recovery rules.

## Command path

1. The phone calls `POST /api/actions/<name>` with JSON arguments. Every action
   has a validator; unknown names are 404 and bad arguments 400.
2. *Server actions* (volume, screen, photo scan, voice reset) run immediately.
   *Supervisor actions* (restart backend/browser, update check/apply, rollback)
   write `run\requests\<id>.json`; the phone polls
   `/api/supervisor/requests/<id>` for the result. If the supervisor's status
   file is older than 60 s the request is refused with 409.
3. *Display actions* (photo navigation, panels, music, onboarding QR, reload)
   are queued. The wall long-polls `GET /api/display/commands?after=<seq>&wait=25`
   (long-poll rather than SSE because waitress gives each request a thread and
   sends whole responses), runs each command and acks it with
   `POST /api/display/ack`. The phone polls `/api/actions/status/<seq>`:
   queued → delivered → done / failed, or expired after 120 s. A freshly loaded
   wall starts from the newest command and never replays old ones.
4. Settings, notes and photo changes publish `config_changed`, `notes_changed`
   and `photos_changed` on an in-process bus; the queue turns them into wall
   commands so the wall updates without a reload.

The Gemini voice assistant is optional and no control depends on it.

## Security model

**Exposure**: the server binds loopback only. `DASHBOARD_HOST` accepts only
`127.0.0.1`, `::1` or `localhost`; anything else is refused with a log error.
Phones reach it only through Tailscale Serve: the tailnet's device and user
authentication is the access control. The app adds no token or password of its
own. Anything already running as the signed-in Windows user can reach
`127.0.0.1:5000`, the same as any local program.

**Perimeter** (`dashboard/security.py`, every request):

- Host allowlist against DNS rebinding: `127.0.0.1`, `localhost`, `::1`,
  `*.ts.net`, plus names in Settings › Remote access. `X-Forwarded-Host` must
  pass the same check.
- CSRF: every POST/PUT/PATCH/DELETE needs the header `X-FD-Request: 1` (a
  custom header forces a CORS preflight, which this server never approves), an
  `Origin` matching the host when sent, no `Sec-Fetch-Site: cross-site`, and a
  JSON body. Cross-site subresource requests are refused; only top-level
  navigations (such as Google's OAuth return) are allowed in.
- Request bodies up to 1 MB.
- Headers: a Content-Security-Policy allowing scripts only from this origin and
  the YouTube player hosts (no inline script, no eval), `frame-ancestors
  'self'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy:
  strict-origin-when-cross-origin` (YouTube embeds need a referrer),
  `X-Frame-Options: SAMEORIGIN`, a restrictive `Permissions-Policy`, and
  `Cache-Control: no-store` on API responses (display-sized photos are
  cacheable so they survive outages).
- Errors return JSON without exception text.

**Secrets**: API keys are write-only through `/api/credentials` and live in
Windows Credential Manager (via `keyring`, service `FamilyDashboard`). Without a
usable keyring (Linux tests, or `DASHBOARD_SECRETS_BACKEND=file`) they go to
`secrets.local.json` with mode 0600. They are never written to `config.json`,
never returned by any route (`/api/config` shows only whether each is set), and
every value is registered with the log redactor. The Google OAuth client stays
in `credentials.json` and the refresh token in `token.json` (both 0600 on
systems with POSIX permissions; on Windows they inherit the user folder's
permissions), because google-auth reads them from disk.

**OAuth**: PKCE plus a random `state` that expires after 10 minutes and is
compared in constant time; token exchange and Calendar calls have timeouts.

**Untrusted content**: RSS titles, calendar text, note text, YouTube titles and
config values are reduced to plain text on the server where they come from
outside, and inserted with `textContent` or escaped (quotes included) on both
pages.

**Images**: Pillow's decompression-bomb guard is on (210 megapixels), files over
400 MB are skipped, at most two decodes run at once, faces are detected on an
800 px copy, and the wall only receives display-sized JPEGs.

**Logs**: a redacting formatter on every handler removes registered secret
values, key/token patterns, e-mail addresses and filesystem paths; call sites
log ids and counts rather than note text, photo names, calendar content or voice
text.

**Windows**: per-user install, task runs non-elevated (`RunLevel Limited`) in
the interactive session; sign-in and lock protections are untouched; scripts run
with `-ExecutionPolicy Bypass` for that one process only (machine policy is not
changed).

## Settings, schema and migration

- `config.json` keeps its v1 location and shape. Schema v2 adds
  `schemaVersion: 2` and a `remote` section, and removes key values (now in the
  key store). The first v2 start:
  1. copies the original file to `config-backups\config.pre-v2.json`;
  2. moves each non-empty key to the key store (a key that cannot be stored
     stays in the file and is retried next start);
  3. writes the file with `schemaVersion: 2`.
  Unknown keys and all values are kept. Missing sections are filled from
  `config.example.json` in memory only; invalid values are replaced in memory
  only, and the file is not rewritten until you save.
- Every save validates against `dashboard/config_schema.py`, keeps the previous
  file in `config-backups\` (newest 10) and writes atomically (temp file, fsync,
  rename, retried if Windows briefly locks the file). `config.last-good.json` is
  the newest file that parsed and validated.
- Schema v3 (2.1) adds `display.theme` (a theme id or `auto`),
  `display.density` (`all`, `essentials`, `photos`) and widget switches
  (`calendar.showWidget`, `calendar.widgetPosition`, `calendar.widgetEvents`,
  `notes.showOverlay`, `commute.show`, `music.volume`). The first v3 start
  copies the file to `config-backups\config.pre-v3.json`, maps the old
  `display.overlayTheme` (`auto` → Automatic, `dark` → Museum Black, `light` →
  Ink & Paper; the old field stays in the file), and moves weather (`bl`) and
  pinned notes (`cr`) to the combined layout only while they are still at those
  old default positions. A v1 file goes through the later migrations in the
  same start and keeps only `config.pre-v2.json`, which already has the original.
- Schema v4 replaces the two retired WSJ feed URLs only when the configured
  list still exactly matches the old shipped default. BBC World, NPR News,
  The Seattle Times and TechCrunch become the defaults. A custom feed list is
  never changed. A direct v3 upgrade keeps `config-backups\config.pre-v4.json`.
- Schema v5 expands either the v4 four-feed default or the known legacy six-feed
  WSJ/CNBC list to include The New York Times, current Dow Jones WSJ World,
  Business, Markets and Technology URLs, and CNBC Economy and Top News. Every
  other list is preserved. A direct v4 upgrade keeps
  `config-backups\config.pre-v5.json`.
- Rolling back to v1 code: stop the dashboard, copy
  `config-backups\config.pre-v2.json` over `config.json` (it has your keys), then
  start the old version. Rolling back to 2.0 needs no file change: 2.0 reads a
  v3 file and ignores the new fields (a save from 2.0 marks it v2 again, and
  2.1 later fills in only what is missing; the first `config.pre-v3.json` is
  never overwritten). To also restore the 2.0 positions, copy
  `config.pre-v3.json` over `config.json`.

## Files under the install folder

| Path | Owner | In git |
|---|---|---|
| `config.json`, `notes.json`, `credentials.json`, `token.json`, `.secret_key`, `secrets.local.json` | your data | no |
| `config-backups\`, `config.corrupt-*.json`, `notes.corrupt-*.json` | backups | no |
| `cache\`, `logs\`, `run\`, `.venv\` | runtime | no |
| everything else | the app | yes |

`DASHBOARD_HOME` (environment) moves the data and runtime files elsewhere; by
default they live next to `app.py`.
