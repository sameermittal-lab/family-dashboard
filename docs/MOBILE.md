# Phone access with Tailscale

The dashboard listens only on `127.0.0.1` (the PC itself). Nothing on your
home network, and nothing on the internet, can reach it directly. Your phone
reaches it through **Tailscale Serve**, which gives the PC a private HTTPS
address on your tailnet (your own private Tailscale network). Only devices
signed in to your tailnet can open it; Tailscale handles the sign-in, so the
dashboard adds no password or token of its own.

Cost: Tailscale's free personal plan is enough.

## One-time setup (about 10 minutes)

1. Create a Tailscale account at <https://tailscale.com> (sign in with the
   family Google, Microsoft or Apple account).
2. In the Tailscale admin console › **DNS**, make sure **MagicDNS** is on and
   **HTTPS certificates** are enabled. Serve needs both.
3. On the wall PC, update the dashboard folder and double-click `setup.bat`.
   Setup checks Tailscale, installs it with winget only when missing, opens the
   sign-in window when disconnected, and waits for you to confirm sign-in.
4. Once connected, setup runs
   `tailscale serve --bg http://127.0.0.1:5000` automatically. The PC is now at
   `https://<pc-name>.<tailnet>.ts.net`.
5. On each phone: install the Tailscale app and sign in to the **same** tailnet.
6. Open the dashboard on the phone: the wall shows a **QR code** in the
   bottom-left corner until a phone has connected. Point the camera at it. You
   can also type `https://<pc-name>.<tailnet>.ts.net/remote`. Add it to the home
   screen for one-tap access.

To show the QR code again later: tap the **QR button** in the wall's bottom
controls, or use phone › System › *Show QR code on the wall*. Tap the **×** in
the QR card's top-right corner to dismiss it immediately; otherwise it closes
automatically after two minutes.

If `tailscale serve` failed: check step 2, then run on the PC
`tailscale serve --bg http://127.0.0.1:5000` in a terminal and read its message.
`tailscale serve status` shows the current setup. To stop sharing:
`tailscale serve --https=443 off`.

Other people in your tailnet can open the dashboard too. To share with only
some of them, use Tailscale's access controls (ACLs).

## What the phone can do

**Control**: previous / pause / play / next photo; show weather, calendar or
notes on the wall; close panels; screen on / off; system volume and mute. Every
button reports whether the wall confirmed it. The status card stays synchronized
with the wall every two seconds: current photo position, slideshow running or
paused, screen state and the panel currently open.

**Wall display** (on the Control tab):

- *All widgets*, *Essentials* (clock, weather, traffic and the news ticker) or
  *Photos only* (just the clock). The wall changes as soon as you tap.
- *Theme* opens the theme picker: Automatic plus 21 themes (Museum Black,
  Warm Linen, Nordic Fog, Forest Glass, Midnight Blue, Slate Copper, Desert
  Dusk, Coastal Stone, Olive Studio, Graphite Mono, Burgundy Room, Deep Teal,
  Soft Lavender, Ink & Paper, Amber Cinema, Alpine Frost, Espresso, Terracotta,
  Pearl Sage, Night Bloom, Cloud Blue). Tapping a card previews it on the wall
  straight away and saves it; there is no Save button to forget. Automatic
  picks light or dark glass for each photo.
- *Show or hide widgets*: one switch each for clock, weather, traffic,
  calendar, pinned notes, music, the news ticker and the stocks ticker.
- *Photo shade strength*: a 0–100 slider that darkens only the photo edges
  behind text. The default is 45; set it to 0 for an unshaded photo.
- *Use the recommended layout* puts every card back in its combined-layout
  spot (clock top left, weather and traffic top right, calendar bottom left,
  notes and music bottom right, news along the bottom). Positions for each
  widget stay editable in Settings.

**Music** (on the Control tab; search needs a YouTube key; when music is off
the card shows *Turn on music* instead and the wall loads nothing from YouTube):
what is playing on the wall with artwork and progress, previous, play/pause,
next, mute, volume, search with the phone's own keyboard, and *Up next*. Tap a
search result or a queued song to play it on the wall. The wall plays the
sound; the phone is the remote. Successful searches are kept on the PC as a
12-item recent-search list shared by the phone and wall; tap a chip for quick
access or use *Clear* to remove the list. The terms are not written to logs or
support bundles. Search asks YouTube only for embeddable,
syndicated videos. If YouTube still rejects one for region, age or owner
restrictions, the wall skips it and tries the next result instead of leaving the
player stuck. In Settings › Music, *Music widget scale* sizes
only the compact wall card from 50–150%; the phone and expanded player stay
full size. On the wall itself, the search button opens a panel that uses the
on-screen keyboard.

**Notes**: post, pin to the wall, unpin, delete.

**Settings**: every setting, grouped by feature: photo folder
(with a folder browser and Scan / Full rescan), slideshow, clock, weather,
calendar, commute, news and stocks feeds, music, pinned-note style, voice,
display schedule, photo effects, remote-access host names. Full rescan performs
a complete inventory but reuses unchanged photo metadata; it retries only files
that changed or were previously unreadable, so a NAS library is not decoded from
scratch. If the same library changes from a hostname UNC path to an IP UNC
path, cached metadata and display copies are rebased to the new root instead of
being treated as thousands of new photos. During a large NAS
scan the wall distinguishes Connecting, Reading folders, Processing and
Finishing; cached photos keep playing while enumeration runs. API keys are
**write-only**: you can set or remove a key, never read it back.

**Scheduled rest**: under Settings › Display and schedule, choose what happens
outside display hours. *Show dim clock and wake button* keeps a low-light analog
clock on screen, explains when the dashboard returns, and lets anyone wake the
full dashboard for one hour. *Turn the monitor off* keeps the original physical
screen-off behaviour. The phone's *Wake for 1 hour* control works in either mode.

**News ticker**: *Check sources every* controls only how often the PC downloads
RSS updates. *Scroll speed* controls only movement in pixels per second. Checking
feeds no longer resets an unchanged ticker, so headlines already in motion keep
their position. Duplicate stories from multiple feeds are collapsed to one. When
more than 40 stories are available, each active feed gets an equal base share
before the remaining slots are filled by recency, so one busy source cannot
crowd out the others.
The wall checks its local cache every minute and adopts a changed article list
when a background refresh finishes. The default sources are BBC, NPR, The
Seattle Times, TechCrunch, The New York Times, current WSJ World, Business,
Markets and Technology feeds, and CNBC Economy and Top News. An upgrade replaces
only known shipped lists; a list the family edited is kept. `/api/news` reports
`articleCount`, `sourceCounts` and `feedCount`, and the same count appears in the
`NEWS` log line.
Each loop now travels the full article-set width before rewinding; the old CSS
percentage measured the visible track instead, which could replay the first few
headlines without reaching the rest. A short article set also gets one full
ticker-width before its duplicate begins, so one headline is not visible twice
at once. An explicit dashboard scroll-speed choice also overrides Windows'
reduced-motion fallback; the fallback applies only before settings load.

**System**: health, wall display status, service status with latency and error
type, restart browser, restart dashboard, check for update, update now, roll
back, redacted logs, and a downloadable support bundle.

The wall's own Settings button opens this same phone interface in a side panel,
so a touch-screen wall can be configured without a phone too.

## Google Calendar from the phone

1. In Google Cloud Console: create a project, enable the **Google Calendar API**,
   configure the OAuth consent screen (External, add yourself as a test user),
   then create an **OAuth client ID**. Either type works:
   - **Desktop app** (simplest): no redirect URI to register.
   - **Web application**: add `https://<pc-name>.<tailnet>.ts.net/oauth/callback`
     as an authorized redirect URI.
2. Download the client JSON. On the phone: Settings › Calendar › paste the JSON
   into the box and tap **Save client** (it is stored on the PC as
   `credentials.json`, readable only by the dashboard user).
3. Tap **Connect Google Calendar** and approve read-only access.
   - Web client: you land back on the phone's Settings page, connected.
   - Desktop client: Google sends the browser to `http://localhost:5000/...`,
     which a phone cannot open, so the page fails to load. That is expected:
     copy the full address from the address bar, paste it into
     *"Copy that page's full address and paste it here"* and tap **Finish**.

`Disconnect calendar` removes the token (a copy is kept in `config-backups/`).

## Other keys

| Feature | Key | Where to get it |
|---|---|---|
| Weather (Open-Meteo) | none | free, default |
| Weather (OpenWeatherMap) | OpenWeatherMap API key | openweathermap.org |
| Commute, address suggestions | Google Maps API key (Directions + Places) | Google Cloud Console |
| Music | YouTube Data API v3 key | Google Cloud Console |
| Voice (optional) | Gemini API key | aistudio.google.com |

Paste each one into its field under Settings and tap **Save key**. Keys are kept
in Windows Credential Manager on the PC, not in `config.json`.
