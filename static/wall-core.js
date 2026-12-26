// Wall display: recovery, offline content, status, settings overlay, phone QR, scaling.
// Loaded before app.js. Exposes window.FD; app.js and wall-channel.js call into it.
(function () {
    "use strict";
    const FD = (window.FD = {});
    FD.badPhotos = new Set();
    FD.started = false;
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

    // ---------- last-known content (localStorage) ----------
    const LAST_KNOWN = new Set(["/api/config", "/api/weather", "/api/news", "/api/stocks", "/api/calendar", "/api/photos", "/api/notes", "/api/commute"]);
    FD.saveLast = (key, data) => {
        try {
            const text = JSON.stringify({ at: Date.now(), data });
            if (text.length < 2_000_000) localStorage.setItem(`fd:last:${key}`, text);
        } catch (e) { /* storage full or disabled: live data still works */ }
    };
    FD.loadLast = (key) => {
        try {
            const v = JSON.parse(localStorage.getItem(`fd:last:${key}`) || "null");
            return v ? v.data : null;
        } catch (e) { return null; }
    };

    // ---------- backend reachability + status pill ----------
    let failures = 0;
    const notices = {};
    function renderStatus() {
        const el = document.getElementById("wall-status");
        const text = document.getElementById("wall-status-text");
        if (!el) return;
        let msg = "";
        let kind = "info";
        if (failures >= 2) { msg = "Reconnecting to the dashboard service…"; kind = "warn"; }
        else msg = Object.values(notices).filter(Boolean)[0] || "";
        el.dataset.kind = kind;
        text.textContent = msg;
        el.hidden = !msg;
    }
    FD.setNotice = (key, msg) => { notices[key] = msg; renderStatus(); };
    FD.isOffline = () => failures >= 2;
    FD.setOnline = (ok) => {
        const wasDown = failures >= 2;
        failures = ok ? 0 : failures + 1;
        renderStatus();
        if (ok && wasDown && FD.degradedStart) FD.reloadWhenReady();
    };

    // The health endpoint is the authority for backend reachability. Optional
    // data calls and the long-poll control channel can fail independently and
    // must not leave the whole wall stuck on a false "reconnecting" warning.
    let healthTimer = null;
    let healthBootId = null;
    FD.startHealthMonitor = () => {
        if (healthTimer) return;
        const probe = async () => {
            const controller = new AbortController();
            const timeout = setTimeout(() => controller.abort(), 4000);
            try {
                const r = await fetch("/health/live", { cache: "no-store", signal: controller.signal });
                if (!r.ok) throw new Error(`HTTP ${r.status}`);
                const live = await r.json();
                FD.setOnline(true);
                if (healthBootId && live.boot_id && live.boot_id !== healthBootId) {
                    location.reload();
                    return;
                }
                healthBootId = live.boot_id || healthBootId;
            } catch (e) {
                FD.setOnline(false);
            } finally {
                clearTimeout(timeout);
            }
        };
        probe();
        healthTimer = setInterval(probe, 5000);
    };

    FD.fetchJSON = async (url) => {
        const key = url.split("?")[0];
        try {
            const r = await fetch(url, { cache: "no-store" });
            FD.setOnline(true);
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            const data = await r.json();
            if (LAST_KNOWN.has(key)) FD.saveLast(key, data);
            return data;
        } catch (e) {
            if (e instanceof TypeError) FD.setOnline(false);
            return LAST_KNOWN.has(key) ? FD.loadLast(key) : null;
        }
    };

    // Startup: never stop on a failed config fetch. Retry with backoff; after the first
    // failure fall back to the last saved settings so photos and clock still show.
    FD.bootstrapConfig = async () => {
        let delay = 1000;
        for (let attempt = 0; ; attempt++) {
            try {
                const r = await fetch("/api/config", { cache: "no-store" });
                if (!r.ok) throw new Error(`HTTP ${r.status}`);
                const cfg = await r.json();
                FD.saveLast("/api/config", cfg);
                FD.setOnline(true);
                return cfg;
            } catch (e) {
                FD.setOnline(false);
                const cached = FD.loadLast("/api/config");
                if (cached && attempt >= 1) { FD.degradedStart = true; return cached; }
                FD.setNotice("boot", "Starting the dashboard…");
                await sleep(delay);
                delay = Math.min(delay * 2, 15000);
            }
        }
    };

    FD.reloadWhenReady = async () => {
        if (FD.reloading) return;
        FD.reloading = true;
        for (let i = 0; i < 120; i++) {
            try {
                const r = await fetch("/health/ready", { cache: "no-store" });
                if (r.ok) { location.reload(); return; }
            } catch (e) { /* still starting */ }
            await sleep(Math.min(2000 + i * 500, 10000));
        }
        FD.reloading = false;
    };
    FD.onBackendRestart = () => FD.reloadWhenReady();

    FD.staleNote = (status) => {
        if (!status || !status.stale) return "";
        const min = status.age_s ? Math.round(status.age_s / 60) : null;
        return min ? ` · updated ${min} min ago` : " · offline";
    };

    // ---------- themes ----------
    // static/themes.json is generated from dashboard/themes.py. The last copy is kept so the
    // wall keeps its theme when it starts while the backend is down; wall.css carries Museum
    // Black as the built-in fallback.
    FD.themes = null;
    FD.photoBright = null;
    const kebab = (k) => k.replace(/[A-Z]/g, (c) => "-" + c.toLowerCase());
    FD.loadThemes = async () => {
        try {
            const r = await fetch(`/static/themes.json?v=${document.body.dataset.assetVersion || ""}`);
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            FD.themes = await r.json();
            FD.saveLast("themes", FD.themes);
        } catch (e) {
            FD.themes = FD.loadLast("themes");
        }
        return FD.themes;
    };
    FD.resolveTheme = (id) => {
        const doc = FD.themes;
        if (!doc) return null;
        const byId = Object.fromEntries(doc.themes.map((t) => [t.id, t]));
        if (byId[id]) return byId[id];
        return byId[FD.photoBright ? doc.auto.light : doc.auto.dark];
    };
    FD.applyTheme = (id) => {
        FD.themeChoice = id || "auto";
        const t = FD.resolveTheme(FD.themeChoice);
        const root = document.documentElement;
        root.dataset.theme = FD.themeChoice;
        if (!t) return;
        for (const token of FD.themes.tokens) root.style.setProperty(`--fd-${kebab(token)}`, t[token]);
        root.dataset.scheme = t.scheme;
        root.dataset.resolvedTheme = t.id;
        document.querySelector('meta[name="color-scheme"]').setAttribute("content", t.scheme);
    };
    // Automatic theme: light treatment over bright photos, dark over the rest. The photo
    // is same-origin, so reading a 24x14 thumbnail of it is cheap and allowed.
    const probe = document.createElement("canvas");
    probe.width = 24; probe.height = 14;
    FD.measurePhoto = (img) => {
        try {
            const ctx = probe.getContext("2d", { willReadFrequently: true });
            ctx.drawImage(img, 0, 0, probe.width, probe.height);
            const px = ctx.getImageData(0, 0, probe.width, probe.height).data;
            let sum = 0;
            for (let i = 0; i < px.length; i += 4) sum += 0.2126 * px[i] + 0.7152 * px[i + 1] + 0.0722 * px[i + 2];
            const bright = sum / (px.length / 4) / 255 > 0.62;
            if (bright !== FD.photoBright) {
                FD.photoBright = bright;
                if (FD.themeChoice === "auto") FD.applyTheme("auto");
            }
        } catch (e) { /* keep the current treatment */ }
    };

    // ---------- live config changes from the phone ----------
    // Only timers that are set up once at start need a reload; themes, density, widget
    // visibility, positions and music on/off apply in place.
    const reloadKeys = (c) => JSON.stringify([c.slideshow, c.voice && c.voice.enabled, c.display && [c.display.autoHide, c.display.autoHideMin,
        c.display.autoHideSec, c.display.autoCycle, c.display.cycleShowMin, c.display.cycleShowSec, c.display.cycleHideMin,
        c.display.cycleHideSec, c.display.burnInProtection]]);
    FD.applyNewConfig = (fresh) => {
        const cur = typeof config !== "undefined" ? config : {};
        FD.saveLast("/api/config", fresh);
        if (reloadKeys(cur) !== reloadKeys(fresh)) {
            // Wait until the settings panel is closed so editing on the wall is not interrupted.
            if (document.body.classList.contains("settings-open")) FD.pendingReload = true; else FD.reloadWhenReady();
            return;
        }
        config = fresh;
        applyConfig(); applyPhotoEffects(); FD.applyWallScale(); Music.applyVisibility(); Music.render();
        loadWeather(); loadNews(true); loadStocks(true); loadCommute(); loadCalendar(); loadNotes(); loadPhotos();
        updateClock();
        FD.lastConfigApplied = Date.now();
    };

    // ---------- photos that fail to load are skipped ----------
    document.addEventListener("error", (e) => {
        const t = e.target;
        if (!(t instanceof HTMLImageElement || t instanceof HTMLVideoElement)) return;
        const m = /\/api\/photo\/([0-9a-f]{12})/.exec(t.currentSrc || t.src || "");
        if (!m || FD.badPhotos.has(m[1])) return;
        const id = m[1];
        t.style.visibility = "hidden";
        // Only a photo the running backend refused is skipped; an unreachable backend is
        // an outage, and the slideshow simply holds the current photo until it returns.
        fetch("/health/live", { cache: "no-store" }).then((r) => {
            if (!r.ok) return;
            FD.badPhotos.add(id);
            if (typeof photos !== "undefined") {
                const idx = photos.findIndex((p) => p.id === id);
                if (idx >= 0) photos.splice(idx, 1);
            }
            if (t.closest("#slide-current")) setTimeout(() => { if (photos.length) nextSlide(); }, 400);
        }).catch(() => FD.setOnline(false));
    }, true);
    // A photo that failed (e.g. the NAS was offline) gets another chance later.
    setInterval(() => FD.badPhotos.clear(), 30 * 60 * 1000);

    FD.emptyState = () => {
        const wrap = document.createElement("div");
        wrap.className = "empty-state";
        const title = document.createElement("div");
        title.className = "empty-title";
        title.textContent = "No photos yet";
        const text = document.createElement("div");
        text.className = "empty-text";
        text.textContent = "Choose a photo folder from your phone: Settings › Photos.";
        wrap.append(title, text);
        return wrap;
    };

    // ---------- settings: the phone UI, embedded ----------
    FD.openSettings = () => {
        const ov = document.getElementById("settings-overlay");
        const frame = document.getElementById("settings-frame");
        if (!frame.getAttribute("src")) frame.setAttribute("src", "/remote?embed=wall#settings");
        ov.hidden = false;
        document.body.classList.add("settings-open");
    };
    FD.closeSettings = () => {
        const ov = document.getElementById("settings-overlay");
        if (ov) ov.hidden = true;
        document.body.classList.remove("settings-open");
        if (FD.pendingReload) { FD.pendingReload = false; FD.reloadWhenReady(); }
    };
    window.addEventListener("message", (e) => {
        if (e.origin === location.origin && e.data && e.data.type === "fd-close-settings") FD.closeSettings();
    });

    // ---------- phone onboarding QR ----------
    let obTimer = null;
    FD.hideOnboarding = () => {
        const card = document.getElementById("onboarding-card");
        if (card) card.hidden = true;
        clearTimeout(obTimer);
        obTimer = null;
    };
    FD.showOnboarding = async (seconds, auto) => {
        const card = document.getElementById("onboarding-card");
        const img = document.getElementById("onboarding-qr");
        const text = document.getElementById("onboarding-text");
        let info = null;
        try { info = await (await fetch("/api/onboarding", { cache: "no-store" })).json(); } catch (e) { return; }
        if (auto && (!info.remote_url || info.remote_seen)) { card.hidden = true; return; }
        if (info.remote_url) {
            img.hidden = false;
            img.src = `/api/onboarding/qr.svg?t=${Date.now()}`;
            text.textContent = "Point your phone's camera at the code. Your phone needs Tailscale, signed in to the family account.";
        } else {
            img.hidden = true;
            text.textContent = info.tailscale && info.tailscale.installed
                ? "Phone access is almost ready: run setup.bat -ConfigureTailscale once on this PC."
                : "Phone access is not set up yet. See docs/MOBILE.md (Tailscale, one time).";
        }
        card.hidden = false;
        clearTimeout(obTimer);
        if (seconds) obTimer = setTimeout(() => { card.hidden = true; obTimer = null; }, seconds * 1000);
    };
    FD.setupOnboarding = () => {
        document.getElementById("onboarding-close").addEventListener("click", FD.hideOnboarding);
        FD.showOnboarding(0, true);
        setInterval(() => { const c = document.getElementById("onboarding-card"); if (c && !c.hidden && !obTimer) FD.showOnboarding(0, true); }, 60000);
    };

    // ---------- scale for viewing distance and resolution ----------
    // Layout is designed at 1920x1080 CSS px. Zoom keeps proportions on 1366x768,
    // 2560x1440 and 3840x2160 (any Windows DPI setting), plus the user's text scale.
    FD.applyWallScale = () => {
        const base = Math.min(innerWidth / 1920, innerHeight / 1080);
        const cfg = typeof config !== "undefined" ? config : null;
        const user = ((cfg && cfg.display && cfg.display.settingsFontScale) || 100) / 100;
        const z = Math.max(0.85, Math.min(3, base)) * user;
        document.documentElement.style.zoom = String(Math.round(z * 1000) / 1000);
    };
    window.addEventListener("resize", () => FD.applyWallScale());

    // ---------- touch: reveal controls without hover ----------
    FD.setupControlsReveal = () => {
        const c = document.getElementById("slideshow-container");
        let t = null;
        document.addEventListener("pointerdown", () => {
            c.classList.add("controls-visible");
            clearTimeout(t);
            t = setTimeout(() => c.classList.remove("controls-visible"), 8000);
        }, true);
    };

    // ---------- keep the screen awake during on-hours (no OS setting changed) ----------
    let wakeLock = null;
    FD.setScreenAwake = async (on) => {
        try {
            if (on && !wakeLock && navigator.wakeLock) {
                wakeLock = await navigator.wakeLock.request("screen");
                wakeLock.addEventListener("release", () => { wakeLock = null; });
            } else if (!on && wakeLock) {
                await wakeLock.release();
                wakeLock = null;
            }
        } catch (e) { /* not granted: Windows' own display timeout applies */ }
    };
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && FD.screenOn !== false) FD.setScreenAwake(true); });

    // ---------- YouTube only when music is used ----------
    let ytRequested = false;
    FD.ensureYouTube = () => {
        if (ytRequested || !(typeof config !== "undefined" && config.music && config.music.show)) return;
        ytRequested = true;
        const s = document.createElement("script");
        s.src = "https://www.youtube.com/iframe_api";
        s.async = true;
        s.onerror = () => { ytRequested = false; FD.setNotice("music", "Music is unavailable while offline"); setTimeout(() => FD.setNotice("music", ""), 15000); };
        document.head.appendChild(s);
    };
    window.ensureYouTube = FD.ensureYouTube;
})();
