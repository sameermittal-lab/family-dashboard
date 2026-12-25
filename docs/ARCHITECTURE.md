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
  offline content, scaling, overlays), `static/app.js` (slideshow and widgets),
  `static/wall-channel.js` (command channel + heartbeat).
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
- Rolling back to v1 code: stop the dashboard, copy
  `config-backups\config.pre-v2.json` over `config.json` (it has your keys), then
  start the old version.

## Files under the install folder

| Path | Owner | In git |
|---|---|---|
| `config.json`, `notes.json`, `credentials.json`, `token.json`, `.secret_key`, `secrets.local.json` | your data | no |
| `config-backups\`, `config.corrupt-*.json`, `notes.corrupt-*.json` | backups | no |
| `cache\`, `logs\`, `run\`, `.venv\` | runtime | no |
| everything else | the app | yes |

`DASHBOARD_HOME` (environment) moves the data and runtime files elsewhere; by
default they live next to `app.py`.
