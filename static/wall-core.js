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

    // ---------- live config changes from the phone ----------
    FD.applyNewConfig = (fresh) => {
        const cur = typeof config !== "undefined" ? config : {};
        const old = JSON.stringify(cur.display) + JSON.stringify(cur.slideshow) +
                    JSON.stringify(cur.music && cur.music.show) + JSON.stringify(cur.voice && cur.voice.enabled);
        const neu = JSON.stringify(fresh.display) + JSON.stringify(fresh.slideshow) + JSON.stringify(fresh.music && fresh.music.show) +
                    JSON.stringify(fresh.voice && fresh.voice.enabled);
        FD.saveLast("/api/config", fresh);
        if (old !== neu) {
            // Layout-level settings need a reload; wait until the settings panel is closed.
            if (document.body.classList.contains("settings-open")) FD.pendingReload = true; else FD.reloadWhenReady();
            return;
        }
        config = fresh;
        applyConfig(); applyPhotoEffects(); applyOverlayTheme(); FD.applyWallScale();
        loadWeather(); loadNews(true); loadStocks(true); loadCommute(); loadCalendar(); loadNotes(); loadPhotos();
        updateClock();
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
        if (ytRequested) return;
        ytRequested = true;
        const s = document.createElement("script");
        s.src = "https://www.youtube.com/iframe_api";
        s.async = true;
        s.onerror = () => { ytRequested = false; FD.setNotice("music", "Music is unavailable while offline"); setTimeout(() => FD.setNotice("music", ""), 15000); };
        document.head.appendChild(s);
    };
    window.ensureYouTube = FD.ensureYouTube;
})();
