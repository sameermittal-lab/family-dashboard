// Wall side of the command channel (dashboard/commands.py) plus the display heartbeat
// the Windows supervisor watches. Loaded after app.js and uses its functions.
(function () {
    "use strict";
    let after = 0;
    let bootId = null;
    let delay = 1000;
    let channelFailures = 0;

    function clickIf(id) { const b = document.getElementById(id); if (b) b.click(); }

    const handlers = {
        next_photo: () => executeVoiceAction({ action: "next_photo" }),
        prev_photo: () => executeVoiceAction({ action: "prev_photo" }),
        pause_slideshow: () => executeVoiceAction({ action: "pause_slideshow" }),
        resume_slideshow: () => executeVoiceAction({ action: "resume_slideshow" }),
        show_panel: (a) => {
            if (a.panel === "calendar") executeVoiceAction({ action: "show_calendar" });
            else if (a.panel === "weather") executeVoiceAction({ action: "show_weather" });
            else if (a.panel === "notes") executeVoiceAction({ action: "show_notes" });
            else if (a.panel === "music") { Music.require(); FD.openMusicPanel(); }
        },
        close_panels: () => executeVoiceAction({ action: "close_panels" }),
        play_music: (a) => Music.play(a),
        pause_music: () => Music.pause(),
        resume_music: () => Music.resume(),
        next_song: () => Music.next(),
        prev_song: () => Music.prev(),
        music_toggle: () => Music.toggle(),
        music_mute: (a) => Music.setMuted(a.muted),
        music_volume: (a) => Music.setVolume(a.level),
        music_play_index: (a) => Music.playIndex(a.index),
        show_onboarding: (a) => { if (window.FD && FD.showOnboarding) FD.showOnboarding(a.seconds || 120); else throw new Error("not supported"); },
        wake_display: () => { if (window.FD && FD.wakeFor) FD.wakeFor(60); else throw new Error("not supported"); },
        reload_display: () => reloadWhenReady(),
        apply_config: async () => {
            const fresh = await fetch("/api/config", { cache: "no-store" }).then((r) => { if (!r.ok) throw new Error(`config ${r.status}`); return r.json(); });
            if (window.FD && FD.applyNewConfig) FD.applyNewConfig(fresh);
            else { config = fresh; applyConfig(); applyPhotoEffects(); loadWeather(); loadNews(true); loadStocks(true); loadCommute(); }
        },
        notes_changed: () => loadNotes(),
        photos_changed: () => { FD.badPhotos.clear(); return loadPhotos(); },
    };

    async function reloadWhenReady() {
        for (let i = 0; i < 60; i++) {
            try {
                const r = await fetch("/health/ready", { cache: "no-store" });
                if (r.ok) { location.reload(); return; }
            } catch (e) { /* backend still starting */ }
            await new Promise((res) => setTimeout(res, 2000));
        }
    }

    async function ack(seq, ok, error) {
        try {
            await fetch("/api/display/ack", { method: "POST", headers: { "Content-Type": "application/json", "X-FD-Request": "1" },
                body: JSON.stringify({ seq, ok, error: error ? String(error).slice(0, 200) : null }) });
        } catch (e) { /* the phone will see the command as delivered but unconfirmed */ }
    }

    async function poll() {
        try {
            if (bootId === null) {
                // First poll after the page loads: start from the newest command so a fresh
                // page never replays taps that were meant for the page it replaced.
                const r0 = await fetch("/api/display/commands?after=0&wait=0", { cache: "no-store" });
                if (!r0.ok) throw new Error(`HTTP ${r0.status}`);
                const b0 = await r0.json();
                bootId = b0.boot_id;
                after = b0.seq || 0;
            }
            const r = await fetch(`/api/display/commands?after=${after}&wait=25`, { cache: "no-store" });
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            const body = await r.json();
            if (bootId && body.boot_id !== bootId) {
                bootId = body.boot_id;
                after = 0;
                if (window.FD && FD.onBackendRestart) FD.onBackendRestart(); else reloadWhenReady();
                return setTimeout(poll, 500);
            }
            bootId = body.boot_id;
            for (const cmd of body.commands) {
                after = Math.max(after, cmd.seq);
                const fn = handlers[cmd.name];
                try {
                    if (!fn) throw new Error("unknown command");
                    await fn(cmd.args || {});
                    await publishState();
                    await ack(cmd.seq, true);
                } catch (e) {
                    await ack(cmd.seq, false, e.message);
                }
            }
            after = Math.max(after, body.seq || 0);
            delay = 1000;
            channelFailures = 0;
            if (window.FD && FD.setNotice) FD.setNotice("controls", "");
            setTimeout(poll, 100);
        } catch (e) {
            channelFailures++;
            if (window.FD && FD.setNotice) FD.setNotice("controls", "Phone controls are reconnecting…");
            delay = Math.min(delay * 2, 30000);
            setTimeout(poll, delay);
        }
    }

    function openPanel() {
        if (document.getElementById("calendar-panel")?.classList.contains("panel-visible")) return "calendar";
        if (document.getElementById("notes-panel")?.classList.contains("panel-visible")) return "notes";
        if (document.getElementById("music-panel")?.classList.contains("panel-visible")) return "music";
        return "none";
    }

    async function publishState() {
        const count = Array.isArray(photos) ? photos.length : 0;
        const index = count ? ((currentIndex % count) + count) % count : 0;
        const state = {
            slideshow_paused: !!slideshowPaused,
            overlays_visible: typeof overlaysVisible === "undefined" ? true : !!overlaysVisible,
            screen_on: !window.FD || FD.screenOn !== false,
            photo_index: index,
            photo_count: count,
            panel: openPanel(),
        };
        try {
            await fetch("/api/display/state", { method: "POST", headers: { "Content-Type": "application/json", "X-FD-Request": "1" },
                body: JSON.stringify(state) });
        } catch (e) { /* phone shows the state as stale until the backend returns */ }
    }

    async function heartbeat() {
        try {
            await fetch("/api/display/heartbeat", { method: "POST", headers: { "Content-Type": "application/json", "X-FD-Request": "1" },
                body: JSON.stringify({ page: "wall", asset_version: document.body.dataset.assetVersion || "" }) });
        } catch (e) { /* the supervisor notices missing heartbeats */ }
    }

    window.FDChannel = { handlers, publishState };
    function start() { poll(); heartbeat(); publishState(); setInterval(heartbeat, 30000); setInterval(publishState, 2000); }
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
