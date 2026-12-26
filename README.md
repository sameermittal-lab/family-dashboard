# Family Dashboard

A wall-mounted photo frame and family hub for a Windows PC: photo slideshow,
clock, weather, calendar, news and stock tickers, commute times, family notes,
music and an optional voice assistant. After a one-time install the wall needs
no keyboard: it starts by itself, recovers by itself, and everything is set from
your phone.

## Highlights

- **One ambient photo canvas**: full-screen photos with compact glass cards on
  top: clock and date top left, weather, a short forecast and traffic top
  right, upcoming events bottom left, pinned notes and a compact YouTube Music
  player bottom right, news along the bottom. Face-aware cropping, portrait
  pairing, HEIC/RAW/video, type sized for reading across a room. Scales from
  1366x768 to 4K at any Windows display scaling without cards overlapping.
  Fonts and icons are bundled, so it works with no internet. A phone slider
  controls the edge shade behind text from 0 (none) to 100; the default is 45.
  Outside scheduled hours it can show a dim analog clock with the next on-time
  and a one-hour wake button, instead of leaving an unexplained black screen.
- **21 display themes plus Automatic** (Museum Black, Warm Linen, Nordic Fog,
  Forest Glass, Midnight Blue and more), each checked for readable contrast
  over any photo. Pick one on the phone and the wall previews it at once.
  Automatic chooses light or dark glass for each photo.
- **Widget density** from the phone: *All widgets*, *Essentials* (clock,
  weather, traffic and news) or *Photos only* (just the clock), plus a switch
  per widget and a one-tap recommended layout.
- **Compact music player** on the wall and the phone: previous, play/pause,
  next, mute, volume, search, artwork, progress and up next. Search on the wall
  uses the on-screen keyboard, and the 12 most recent successful searches are
  shared as quick-access chips on the phone and wall. The compact wall card
  scales independently from 50–150% in phone Settings. With music turned off
  nothing from YouTube loads.
- **Unattended on Windows**: a PowerShell supervisor started by Task Scheduler
  restarts the backend on crashes *and* hangs, relaunches the kiosk browser if
  it is closed or freezes, backs off instead of looping, logs every recovery,
  and reports repeated trouble to the Windows Event Log.
- **Phone remote** for every control and every setting, including API keys
  (write-only), Google Calendar sign-in, the photo folder, the display schedule,
  diagnostics, restarts, update and rollback. Buttons confirm when the wall
  actually did what you asked.
- **Private by default**: the server listens on `127.0.0.1` only. Phones reach
  it through Tailscale Serve. API keys live in Windows Credential Manager, never
  in the browser. Logs and the support bundle are redacted.
- **Resilient**: last-known content when the internet, the NAS or Google is
  down; validated settings with backups and automatic recovery from a corrupt
  file; huge or damaged photos are skipped.

## Get started

| I want to… | Read |
|---|---|
| Install on the wall PC (one time) | [docs/INSTALL-WINDOWS.md](docs/INSTALL-WINDOWS.md) |
| Use my phone as the remote | [docs/MOBILE.md](docs/MOBILE.md) |
| Know what happens day to day, update, read logs, troubleshoot, remove | [docs/OPERATIONS.md](docs/OPERATIONS.md) |
| Understand the design and security model | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Run tests or change the code | [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) |

Short version for an existing Windows installation: update the folder, then
double-click `setup.bat`. It checks Python, Git, Chrome/Edge and Tailscale;
installs only what is missing with winget; stops any running supervisor,
`start.bat` loop and dashboard-owned processes; refreshes the installation; and
restarts the dashboard. If Tailscale needs sign-in, setup opens it and waits.
Scan the QR code on the wall after setup completes.

Try it on any computer:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python app.py      # wall: http://127.0.0.1:5000   phone UI: http://127.0.0.1:5000/remote
```

## Upgrading from v1

Run `setup.bat` again. Your `config.json` is kept; the first start copies it to
`config-backups\config.pre-v2.json`, moves API keys into Windows Credential
Manager and adds the new settings. The old Startup-folder launcher is moved
aside and a running v1 server and kiosk window are stopped. If you started v1
with `start.bat`, close that console window first (or restart the PC once).
Two things change on purpose:

- The phone remote is no longer on `http://<pc-ip>:5000/remote`: the LAN port
  is closed. Set up Tailscale ([docs/MOBILE.md](docs/MOBILE.md)).
- Settings moved to the phone. The wall's gear button opens the same phone
  interface in a side panel.

If you ran the v1 `configure-kiosk.bat`, run `configure-kiosk.bat
-RestoreLockDefaults` as administrator to undo its lock-screen and password
policy changes.

### From 2.0 to 2.1

Update from the phone (System › Update now) or run `setup.bat` again. The first
start copies `config.json` to `config-backups\config.pre-v3.json` and adds the
theme, density and widget switches. The old *Auto / Dark / Light* overlay theme
becomes *Automatic*, *Museum Black* or *Ink & Paper*. Weather and pinned notes
move to the combined layout only if they were still at the old default spots;
positions you chose are kept. To get the recommended layout later, tap *Use the
recommended layout* on the phone. If the news feeds still match a known shipped
list, the upgrade replaces retired WSJ URLs and expands the defaults to BBC,
NPR, The Seattle Times, TechCrunch, The New York Times, current WSJ feeds and
CNBC; a list you edited is kept.

## API keys (all optional)

| Feature | Key | Free tier |
|---|---|---|
| Weather | none (Open-Meteo) or OpenWeatherMap key | Open-Meteo is free |
| Google Calendar | OAuth client from Google Cloud Console | free |
| Commute and address suggestions | Google Maps API key | monthly free credit |
| Music | YouTube Data API v3 key | 10,000 units/day |
| Voice assistant | Gemini API key | free tier |

## Repository layout

```
app.py                    entry point; wires dashboard/ modules, voice, volume, screen
dashboard/                one module per concern (config, secrets, security, photos, feeds,
                          calendar/OAuth, notes, commands, health, diagnostics, onboarding, themes)
templates/, static/       wall page (app.js, wall-core.js, wall-channel.js, wall.css, styles.css,
                          themes.json), phone page (static/mobile/), bundled fonts/icons (static/vendor/)
windows/                  installer, supervisor, uninstaller, safe kiosk tuning, offline page
setup.bat, start.bat, configure-kiosk.bat, uninstall.bat   double-click wrappers
tests/                    pytest, Playwright (tests/browser), Pester (tests/windows)
docs/                     user and maintainer documentation
```

## License

MIT. Bundled fonts and icons keep their own licences (`static/vendor/LICENSES.md`).
