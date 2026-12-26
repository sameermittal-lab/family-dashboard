"""Config schema: the single source for validation (config_store) and for the
phone settings form (served at /api/config/schema and rendered by static/remote.js).

Every key in config.example.json must appear here (tests enforce it), so every
setting is reachable from the phone.
"""
from . import themes

POSITIONS6 = [["tl", "Top left"], ["tc", "Top center"], ["tr", "Top right"], ["bl", "Bottom left"], ["bc", "Bottom center"], ["br", "Bottom right"]]
CORNERS = [["tl", "Top left"], ["tr", "Top right"], ["bl", "Bottom left"], ["br", "Bottom right"]]
NOTE_POSITIONS = [["tl", "Top left"], ["tr", "Top right"], ["cl", "Center left"], ["cr", "Center right"], ["bl", "Bottom left"], ["br", "Bottom right"]]
BUNDLED_FONTS = ["Outfit", "Inter", "DM Sans", "Poppins", "Montserrat", "Raleway", "Playfair Display", "Lora"]
SYSTEM_FONTS = ["Segoe UI", "Arial", "Calibri", "Georgia", "Verdana", "Trebuchet MS", "Consolas", "Garamond", "Comic Sans MS"]
FONTS = [[f, f] for f in BUNDLED_FONTS + SYSTEM_FONTS]
WEIGHTS = [["200", "Thin"], ["300", "Light"], ["400", "Regular"], ["600", "Semi-bold"], ["700", "Bold"]]
DENSITIES = [["all", "All widgets"], ["essentials", "Essentials"], ["photos", "Photos only"]]
COMMUTE_SCHEDULES = [["always", "Always"], ["morning", "Weekdays 6-9 AM"], ["evening", "Weekdays 4-7 PM"], ["both", "Morning and evening rush"]]
TIME12 = r"^(1[0-2]|[1-9]):[0-5][0-9] (AM|PM)$"
HOSTNAME = r"^[A-Za-z0-9]([A-Za-z0-9\-]{0,62})(\.[A-Za-z0-9]([A-Za-z0-9\-]{0,62}))*$"


def f(key, label, type_, **kw):
    return dict(key=key, label=label, type=type_, **kw)


def b(key, label, **kw):
    return f(key, label, "bool", **kw)


def i(key, label, lo, hi, **kw):
    return f(key, label, "int", min=lo, max=hi, **kw)


def e(key, label, options, **kw):
    return f(key, label, "enum", options=options, **kw)


def ie(key, label, options, **kw):
    return f(key, label, "int", options=options, **kw)


def s(key, label, max_len=256, **kw):
    return f(key, label, "str", maxLength=max_len, **kw)


def commute(n):
    p = f"commute.commute{n}"
    return [b(f"{p}.enabled", f"Route {n}: show"), s(f"{p}.label", f"Route {n}: label", 64),
            s(f"{p}.from", f"Route {n}: from", 256, autocomplete="address"), s(f"{p}.to", f"Route {n}: to", 256, autocomplete="address"),
            e(f"{p}.schedule", f"Route {n}: when", COMMUTE_SCHEDULES)]


SECTIONS = [
    {"id": "photos", "title": "Photos", "fields": [
        f("photos.path", "Photo folder", "path", maxLength=1024, help="A local folder or a network share such as \\\\nas\\photos."),
        b("photos.includeSubfolders", "Include subfolders"),
        ie("photos.scanInterval", "Rescan for new photos", [[15, "Every 15 min"], [30, "Every 30 min"], [60, "Every hour"], [0, "Off"]]),
    ]},
    {"id": "slideshow", "title": "Slideshow", "fields": [
        i("slideshow.intervalMin", "Interval (minutes)", 0, 60), i("slideshow.intervalSec", "Interval (seconds)", 0, 59),
        e("slideshow.transition", "Transition", [["fade", "Fade"], ["slide", "Slide"], ["zoom", "Ken Burns"], ["none", "None"]]),
        b("slideshow.shuffle", "Shuffle"), b("slideshow.pairPortraits", "Pair portrait photos side by side"),
        b("slideshow.muteVideo", "Mute videos"),
    ]},
    {"id": "clock", "title": "Clock", "fields": [
        b("clock.show", "Show clock"), e("clock.position", "Position", POSITIONS6), e("clock.fontFamily", "Font", FONTS),
        i("clock.fontSize", "Size", 12, 300), e("clock.fontWeight", "Weight", WEIGHTS), f("clock.color", "Colour", "color"),
        b("clock.italic", "Italic"), e("clock.format", "Format", [["12", "12-hour"], ["24", "24-hour"]]),
        b("clock.showSeconds", "Show seconds"), b("clock.showDate", "Show date"), i("clock.dateFontSize", "Date size", 8, 100),
        e("clock.dateFormat", "Date format", [["long", "Friday, April 3"], ["medium", "Apr 3, 2026"], ["short", "04/03/2026"]]),
    ]},
    {"id": "weather", "title": "Weather", "fields": [
        b("weather.show", "Show weather"),
        e("weather.source", "Source", [["openmeteo", "Open-Meteo (free, no key)"], ["openweather", "OpenWeatherMap (needs key)"]]),
        f("weather.apiKey", "OpenWeatherMap API key", "secret"),
        s("weather.city", "City", 128, autocomplete="city"), e("weather.unit", "Unit", [["f", "Fahrenheit"], ["c", "Celsius"]]),
        e("weather.position", "Position", CORNERS), e("weather.size", "Size", [["compact", "Compact"], ["normal", "Normal"], ["large", "Large"]]),
        e("weather.defaultView", "Default view", [["hourly", "Hourly"], ["daily", "Daily"], ["weekly", "Weekly"]]),
        i("weather.opacity", "Background opacity", 20, 100), i("weather.scale", "Scale", 50, 200), i("weather.fontScale", "Text scale", 50, 200),
    ]},
    {"id": "calendar", "title": "Calendar", "fields": [
        ie("calendar.daysToShow", "Days to show", [[1, "Today"], [3, "3 days"], [7, "Week"]]),
        b("calendar.showWidget", "Show upcoming events on the wall"),
        e("calendar.widgetPosition", "Events position", NOTE_POSITIONS),
        i("calendar.widgetEvents", "Events shown", 1, 6),
        f("calendar.embedUrl", "Calendar embed URL (optional)", "url"),
        i("calendar.zoom", "Embed zoom", 50, 200), i("calendar.agendaFontSize", "Agenda text size", 10, 48),
        b("calendar.connected", "Google Calendar connected", readOnly=True),
    ]},
    {"id": "commute", "title": "Commute", "fields": [b("commute.show", "Show traffic on the wall")] + commute(1) + commute(2) + [
        e("commute.position", "Position", POSITIONS6), f("commute.googleMapsApiKey", "Google Maps API key", "secret"),
    ]},
    {"id": "news", "title": "News ticker", "fields": [
        b("news.show", "Show news"), e("news.style", "Style", [["ticker", "Ticker"], ["cards", "Cards"]]),
        e("news.position", "Position", [["bottom", "Bottom"], ["top", "Top"]]), f("news.feeds", "RSS feeds", "urllist", maxItems=20),
        i("news.refreshInterval", "Check sources every (minutes)", 5, 240,
          help="Controls RSS downloads only. It does not restart or change the ticker scroll."),
        i("news.height", "Height", 24, 120), i("news.fontSize", "Text size", 10, 48),
        i("news.speed", "Scroll speed (pixels/second)", 50, 1000,
          help="Higher is faster. This changes movement only; it does not refresh the news."),
        e("news.font", "Font", FONTS),
    ]},
    {"id": "stocks", "title": "Stocks ticker", "fields": [
        b("stocks.show", "Show stocks"), f("stocks.feeds", "Stock RSS feeds", "urllist", maxItems=20),
        i("stocks.height", "Height", 24, 120), i("stocks.fontSize", "Text size", 10, 48),
    ]},
    {"id": "music", "title": "Music", "fields": [
        b("music.show", "Show music player"), e("music.position", "Position", CORNERS),
        i("music.scale", "Music widget scale (%)", 50, 150, help="Scales only the compact wall music card; the phone and expanded player stay full size."),
        i("music.volume", "Starting music volume", 0, 100),
        f("music.youtubeApiKey", "YouTube Data API key", "secret"),
    ]},
    {"id": "notes", "title": "Pinned note", "fields": [
        b("notes.showOverlay", "Show pinned notes on the wall"),
        e("notes.overlayFont", "Font", FONTS), i("notes.overlayFontSize", "Size", 8, 100), f("notes.overlayColor", "Colour", "color"),
        e("notes.overlayWeight", "Weight", [["400", "Regular"], ["600", "Semi-bold"], ["700", "Bold"]]), b("notes.overlayItalic", "Italic"),
        ie("notes.overlayWidth", "Width", [[220, "Small"], [280, "Medium"], [360, "Large"], [450, "Extra large"]]),
        i("notes.overlayOpacity", "Background opacity", 20, 100), e("notes.overlayPosition", "Position", NOTE_POSITIONS),
    ]},
    {"id": "voice", "title": "Voice assistant (optional)", "fields": [
        b("voice.enabled", "Enable voice"), f("voice.geminiApiKey", "Gemini API key", "secret"),
        e("voice.model", "Model", [["gemini-2.5-flash-lite", "Gemini 2.5 Flash-Lite"], ["gemini-2.5-flash", "Gemini 2.5 Flash"], ["gemini-2.5-pro", "Gemini 2.5 Pro"]]),
        ie("voice.warmTimeout", "Listen window (seconds)", [[10, "10"], [15, "15"], [20, "20"], [30, "30"]]),
    ]},
    {"id": "display", "title": "Display and schedule", "fields": [
        f("display.theme", "Theme", "theme", options=themes.options()),
        e("display.density", "Widgets on the wall", DENSITIES),
        i("display.photoShade", "Photo shade strength", 0, 100, help="Darkens only the photo edges behind text; 0 leaves the photo unshaded."),
        e("display.screenSchedule", "Screen schedule", [["always", "Always on"], ["custom", "Custom hours"]]),
        e("display.offMode", "When scheduled off", [["clock", "Show dim clock and wake button"], ["monitor", "Turn the monitor off"]]),
        f("display.weekdayOn", "Weekdays on", "time12"), f("display.weekdayOff", "Weekdays off", "time12"),
        f("display.weekendOn", "Weekends on", "time12"), f("display.weekendOff", "Weekends off", "time12"),
        b("display.showPhotoInfo", "Show photo date"), b("display.showProgressBar", "Show slide progress bar"),
        b("display.autoHide", "Hide widgets after a while"), i("display.autoHideMin", "Hide after (minutes)", 0, 60), i("display.autoHideSec", "Hide after (seconds)", 0, 59),
        b("display.autoCycle", "Cycle widgets on and off"), i("display.cycleShowMin", "Show for (minutes)", 0, 60), i("display.cycleShowSec", "Show for (seconds)", 0, 59),
        i("display.cycleHideMin", "Hide for (minutes)", 0, 60), i("display.cycleHideSec", "Hide for (seconds)", 0, 59),
        b("display.burnInProtection", "Burn-in protection (shift widgets slightly)"),
        i("display.settingsFontScale", "Wall size (%)", 80, 200, help="Scales everything on the wall; 100 suits most rooms."),
    ]},
    {"id": "effects", "title": "Photo effects", "fields": [
        i("effects.blur", "Background blur", 0, 100), i("effects.brightness", "Background brightness", 10, 60),
        i("effects.saturation", "Background saturation", 50, 200), b("effects.fade", "Fade edges"),
        i("effects.fadeIntensity", "Fade intensity", 50, 95), i("effects.seam", "Portrait pair seam", 0, 100),
    ]},
    {"id": "remote", "title": "Remote access", "fields": [
        f("remote.allowedHosts", "Extra host names allowed (besides localhost and *.ts.net)", "hostlist", maxItems=10, advanced=True),
    ]},
]

# The combined ambient layout: clock top-left, weather and traffic top-right, events bottom-left,
# pinned notes above music bottom-right, news along the bottom.
RECOMMENDED_LAYOUT = {
    "clock": {"position": "tl"}, "weather": {"position": "tr"}, "commute": {"position": "tr"},
    "calendar": {"widgetPosition": "bl"}, "notes": {"overlayPosition": "br"}, "music": {"position": "br"},
    "news": {"position": "bottom"},
}

FIELDS = {fld["key"]: fld for sec in SECTIONS for fld in sec["fields"]}
SECRET_KEYS = tuple(k for k, fld in FIELDS.items() if fld["type"] == "secret")


def public_schema():
    return {"sections": SECTIONS}
