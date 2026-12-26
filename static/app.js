// State-changing requests carry X-FD-Request: the server's CSRF defence
// (dashboard/security.py) refuses POST/PUT/DELETE without it.
(function () {
    const nativeFetch = window.fetch.bind(window);
    window.fetch = (input, init = {}) => {
        const method = (init.method || "GET").toUpperCase();
        if (method !== "GET" && method !== "HEAD") {
            const headers = new Headers(init.headers || {});
            headers.set("X-FD-Request", "1");
            init = { ...init, headers };
        }
        return nativeFetch(input, init);
    };
})();

/**
 * Family Dashboard — Main Application
 */
let config = {};
let photos = [];
let currentIndex = 0;
let nextStartIndex = 0; // computed by renderSlide; where nextSlide should jump to so portrait-pair partners are not re-shown
let slideHistory = []; // recent indices we've shown, so prev can jump back correctly across portrait pairs
const SLIDE_HISTORY_MAX = 50;
let slideshowTimer = null;
let overlaysVisible = true;
let cycleTimer = null;
let autoHideTimer = null;

// ==================== INIT ====================
async function init() {
    FD.startHealthMonitor();
    config = await FD.bootstrapConfig();
    FD.setNotice("boot", FD.degradedStart ? "Showing saved settings while the dashboard service restarts" : "");
    await FD.loadThemes();
    FD.applyWallScale();
    applyConfig();
    await loadPhotos();
    startSlideshow();
    startClock();
    loadWeather();
    loadNews();
    loadNotes();
    loadCommute();
    loadStocks();
    loadCalendar();
    checkNetwork();
    setupPanels();
    setupPlaybackBar();
    setupVirtualKeyboard();
    FD.setupControlsReveal();
    FD.setupOnboarding();
    setupWeatherToggle();
    setupOverlayCycle();
    setupAutoHide();
    setupBurnInProtection();
    setupScreenSchedule();
    applyPhotoEffects();
    Music.init();
    document.getElementById("btn-mic").style.display = config.voice && config.voice.enabled ? "" : "none";
    FD.started = true;
    setInterval(checkNetwork, 30000);
    setInterval(loadCalendar, 300000);
    setInterval(loadNotes, 120000);
    setInterval(loadWeather, 600000);
    setInterval(loadCommute, 300000);
    // Poll the local cache once a minute. The backend alone decides when RSS
    // sources are due, so changing refresh interval never restarts the ticker.
    setInterval(loadNews, 60000);
}

// Live data with a last-known fallback (see FD.fetchJSON in wall-core.js).
async function fetchJSON(url) {
    return FD.fetchJSON(url);
}

function staleNote(status) {
    return escapeHTML(FD.staleNote(status));
}

// ==================== PHOTOS & SLIDESHOW ====================
async function loadPhotos() {
    const data = await fetchJSON("/api/photos");
    if (!data || !data.photos) return;
    const wasEmpty = photos.length === 0;
    if (data.scanning) {
        const phase = data.scanPhase || "enumerating";
        const messages = {
            connecting: "Connecting to the photo folder…",
            enumerating: `Reading photo folders… ${data.photos.length.toLocaleString()} saved photos remain available.`,
            finalizing: "Finishing the photo scan…",
        };
        const message = phase === "processing"
            ? `Processing photos… ${data.scanProgress || 0} of ${data.scanTotal || "?"}`
            : (messages[phase] || "Scanning photos…");
        FD.setNotice("photos", message);
        setTimeout(loadPhotos, phase === "enumerating" ? 5000 : 3000);
        if (!wasEmpty || !data.photos.length) return;
    } else {
        FD.setNotice("photos", data.error ? "Photo folder is offline. Showing saved photos." : "");
    }
    photos = data.photos.filter(p => !FD.badPhotos.has(p.id));
    if (config.slideshow.shuffle) shuffleArray(photos);
    if (wasEmpty && photos.length && FD.started) { currentIndex = 0; startSlideshow(); }
}

function shuffleArray(arr) {
    for (let i = arr.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [arr[i], arr[j]] = [arr[j], arr[i]];
    }
}

function getObjectFit(photo) {
    // Use cover for normal aspect ratios, contain for extreme ones
    if (!photo.width || !photo.height) return "cover";
    const screenRatio = window.innerWidth / window.innerHeight;
    const photoRatio = photo.width / photo.height;
    const diff = photoRatio > screenRatio ? photoRatio / screenRatio : screenRatio / photoRatio;
    return diff > 1.25 ? "contain" : "cover";
}

function renderSlide(container, index) {
    container.innerHTML = "";
    if (!photos.length) {
        // Show gradient placeholder
        const gradients = [
            "linear-gradient(135deg, #0f2027, #203a43, #2c5364)",
            "linear-gradient(135deg, #134e5e, #71b280)",
            "linear-gradient(135deg, #ee9ca7, #ffdde1)",
            "linear-gradient(135deg, #f12711, #f5af19)",
            "linear-gradient(135deg, #1a2a6c, #b21f1f, #fdbb2d)",
            "linear-gradient(135deg, #4568dc, #b06ab3)",
            "linear-gradient(135deg, #a18cd1, #fbc2eb)",
        ];
        container.replaceChildren(FD.emptyState(gradients[0]));
        return;
    }

    const pairPortraits = config.slideshow.pairPortraits;
    const photo = photos[index % photos.length];

    // Default: next slide advances by 1
    nextStartIndex = index + 1;

    if (pairPortraits && photo.orientation === "portrait") {
        // Find next portrait and remember its index so nextSlide skips past it
        let partner = null;
        let partnerOffset = 0;
        for (let i = 0; i < photos.length; i++) {
            const candidateIdx = (index + 1 + i) % photos.length;
            const candidate = photos[candidateIdx];
            if (candidate.orientation === "portrait" && candidate.id !== photo.id) {
                partner = candidate;
                partnerOffset = i + 1;
                break;
            }
        }
        if (partner) {
            // Skip past the partner on next advance so it doesn't reappear
            nextStartIndex = index + partnerOffset + 1;
            const pair = document.createElement("div");
            pair.className = "portrait-pair";
            // Blurred backgrounds for each half
            const bg1 = document.createElement("div");
            bg1.className = "portrait-bg";
            bg1.style.backgroundImage = `url(/api/photo/${photo.id})`;
            const bg2 = document.createElement("div");
            bg2.className = "portrait-bg";
            bg2.style.backgroundImage = `url(/api/photo/${partner.id})`;
            const wrap1 = document.createElement("div");
            wrap1.className = "portrait-half";
            wrap1.appendChild(bg1);
            const img1 = document.createElement("img");
            img1.src = `/api/photo/${photo.id}`;
            img1.addEventListener("load", () => FD.measurePhoto(img1), { once: true });
            img1.alt = "";
            img1.style.objectFit = "contain";
            wrap1.appendChild(img1);
            const wrap2 = document.createElement("div");
            wrap2.className = "portrait-half";
            wrap2.appendChild(bg2);
            const img2 = document.createElement("img");
            img2.src = `/api/photo/${partner.id}`;
            img2.alt = "";
            img2.style.objectFit = "contain";
            wrap2.appendChild(img2);
            pair.appendChild(wrap1);
            pair.appendChild(wrap2);
            container.appendChild(pair);
            updatePhotoInfo(`${photo.name} + ${partner.name}`, "Portrait Pair");
            return;
        }
    }

    // Single photo or video (landscape or unpaired portrait)
    const fit = photo.type === "video" ? "contain" : getObjectFit(photo);

    // Add blurred background when using contain
    if (fit === "contain") {
        const bgDiv = document.createElement("div");
        bgDiv.className = "slide-bg";
        bgDiv.style.backgroundImage = `url(/api/photo/${photo.id})`;
        container.appendChild(bgDiv);
    }

    if (photo.type === "video") {
        const vid = document.createElement("video");
        vid.className = "slide-photo";
        vid.style.objectFit = "contain";
        vid.src = `/api/photo/${photo.id}`;
        vid.autoplay = true;
        vid.muted = config.slideshow.muteVideo !== false;
        vid.loop = false;
        vid.playsInline = true;
        // Pause YouTube if video has audio
        if (!vid.muted) pauseYTForInterruption();
        // Auto-advance when video ends
        vid.addEventListener("ended", () => {
            // Resume YouTube if we paused it
            if (!vid.muted) resumeYTAfterInterruption();
            nextSlide();
            clearInterval(slideshowTimer);
            const ms = (config.slideshow.intervalMin * 60 + config.slideshow.intervalSec) * 1000;
            slideshowTimer = setInterval(nextSlide, Math.max(ms, 3000));
        });
        container.appendChild(vid);
    } else {
        const img = document.createElement("img");
        img.className = "slide-photo";
        img.style.objectFit = fit;
        img.src = `/api/photo/${photo.id}`;
        img.alt = "";
        img.addEventListener("load", () => FD.measurePhoto(img), { once: true });
        if (photo.focusX !== undefined && photo.focusY !== undefined && img.style.objectFit === "cover") {
            img.style.objectPosition = `${photo.focusX}% ${photo.focusY}%`;
        }
        container.appendChild(img);
    }
    updatePhotoInfo(photo.name, `${(index % photos.length) + 1} of ${photos.length} · ${photo.type === "video" ? "Video" : photo.orientation}`);
}

function updatePhotoInfo(name, meta) {
    document.getElementById("photo-filename").textContent = name;
    document.getElementById("photo-meta").textContent = meta;
}

function nextSlide() {
    if (FD.isOffline()) return; // hold the current photo during a backend outage
    const cur = document.getElementById("slide-current");
    const nxt = document.getElementById("slide-next");
    // Remember where we were so prevSlide can jump back across portrait pairs
    slideHistory.push(currentIndex);
    if (slideHistory.length > SLIDE_HISTORY_MAX) slideHistory.shift();
    // nextStartIndex was set by the last renderSlide; respect it so portrait
    // pairs advance past their partner instead of re-showing it on the left
    const prev = currentIndex;
    currentIndex = nextStartIndex > currentIndex ? nextStartIndex : currentIndex + 1;
    // Reshuffle when we wrap so the deck doesn't repeat the same order
    if (photos.length > 0 && Math.floor(currentIndex / photos.length) > Math.floor(prev / photos.length)) {
        if (config.slideshow.shuffle) {
            shuffleArray(photos);
            currentIndex = 0;
            slideHistory = [];
        }
    }
    renderSlide(nxt, currentIndex);
    // Crossfade: show next, then after transition completes, move content to current
    nxt.classList.add("active");
    cur.classList.remove("active");
    setTimeout(() => {
        // Stop any video in the old slide
        const hadVideo = cur.querySelectorAll("video").length > 0;
        cur.querySelectorAll("video").forEach(v => { v.pause(); v.src = ""; });
        // Move next content to current
        cur.innerHTML = nxt.innerHTML;
        // Re-trigger video play on the moved content and apply mute state
        const newVideos = cur.querySelectorAll("video");
        newVideos.forEach(v => {
            v.muted = config.slideshow.muteVideo !== false;
            v.play();
        });
        // If we went from video to photo, resume YouTube
        if (hadVideo && newVideos.length === 0) resumeYTAfterInterruption();
        cur.classList.add("active");
        nxt.classList.remove("active");
        nxt.innerHTML = "";
    }, 1400);
    startProgress();
}

function prevSlide() {
    if (photos.length === 0) return;
    const cur = document.getElementById("slide-current");
    const nxt = document.getElementById("slide-next");
    if (slideHistory.length > 0) {
        currentIndex = slideHistory.pop();
    } else {
        currentIndex = (currentIndex - 1 + photos.length) % photos.length;
    }
    renderSlide(nxt, currentIndex);
    nxt.classList.add("active");
    cur.classList.remove("active");
    setTimeout(() => {
        cur.querySelectorAll("video").forEach(v => { v.pause(); v.src = ""; });
        cur.innerHTML = nxt.innerHTML;
        cur.querySelectorAll("video").forEach(v => {
            v.muted = config.slideshow.muteVideo !== false;
            v.play();
        });
        cur.classList.add("active");
        nxt.classList.remove("active");
        nxt.innerHTML = "";
    }, 1400);
    startProgress();
}

function startProgress() {
    const bar = document.getElementById("progress-bar");
    const duration = (config.slideshow.intervalMin * 60 + config.slideshow.intervalSec) * 1000;
    bar.style.transition = "none";
    bar.style.width = "0%";
    bar.offsetHeight;
    bar.style.transition = `width ${duration}ms linear`;
    bar.style.width = "100%";
}

function startSlideshow() {
    if (slideshowPaused) return;
    clearInterval(slideshowTimer);
    renderSlide(document.getElementById("slide-current"), currentIndex);
    startProgress();
    const ms = (config.slideshow.intervalMin * 60 + config.slideshow.intervalSec) * 1000;
    slideshowTimer = setInterval(() => { if (!slideshowPaused) nextSlide(); }, Math.max(ms, 3000));
}

// ==================== CLOCK ====================
function startClock() {
    updateClock();
    setInterval(updateClock, 1000);
}

function updateClock() {
    if (!config.clock.show) {
        document.getElementById("clock-overlay").style.display = "none";
        return;
    }
    document.getElementById("clock-overlay").style.display = "";
    const now = new Date();
    let h = now.getHours(), m = now.getMinutes(), s = now.getSeconds();
    if (config.clock.format === "12") h = h % 12 || 12;
    let timeStr = `${h}:${m.toString().padStart(2, "0")}`;
    if (config.clock.showSeconds) timeStr += `:${s.toString().padStart(2, "0")}`;
    document.getElementById("clock-time").textContent = timeStr;

    if (config.clock.showDate) {
        document.getElementById("clock-date").style.display = "";
        const days = ["Sunday","Monday","Tuesday","Wednesday","Thursday","Friday","Saturday"];
        const months = ["January","February","March","April","May","June","July","August","September","October","November","December"];
        const shortMonths = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
        const d = now.getDate(), day = days[now.getDay()], mon = months[now.getMonth()], smon = shortMonths[now.getMonth()];
        let dateStr = "";
        if (config.clock.dateFormat === "long") dateStr = `${day}, ${mon} ${d}`;
        else if (config.clock.dateFormat === "medium") dateStr = `${smon} ${d}, ${now.getFullYear()}`;
        else dateStr = `${(now.getMonth()+1).toString().padStart(2,"0")}/${d.toString().padStart(2,"0")}/${now.getFullYear()}`;
        document.getElementById("clock-date").textContent = dateStr;
    } else {
        document.getElementById("clock-date").style.display = "none";
    }
}

// ==================== WEATHER ====================
// Font Awesome icons (bundled) instead of emoji, so weather follows the theme colours.
const WMO_ICONS = {0:"fa-sun",1:"fa-cloud-sun",2:"fa-cloud-sun",3:"fa-cloud",45:"fa-smog",48:"fa-smog",51:"fa-cloud-rain",53:"fa-cloud-rain",55:"fa-cloud-showers-heavy",61:"fa-cloud-rain",63:"fa-cloud-rain",65:"fa-cloud-showers-heavy",71:"fa-snowflake",73:"fa-snowflake",75:"fa-snowflake",77:"fa-snowflake",80:"fa-cloud-sun-rain",81:"fa-cloud-showers-heavy",82:"fa-cloud-showers-heavy",85:"fa-snowflake",86:"fa-snowflake",95:"fa-cloud-bolt",96:"fa-cloud-bolt",99:"fa-cloud-bolt"};
function wmoIcon(code) { return `<i class="fas ${WMO_ICONS[code] || "fa-temperature-half"}" aria-hidden="true"></i>`; }
const WMO_DESC = {0:"Clear",1:"Mostly Clear",2:"Partly Cloudy",3:"Overcast",45:"Foggy",48:"Fog",51:"Light Drizzle",53:"Drizzle",55:"Heavy Drizzle",61:"Light Rain",63:"Rain",65:"Heavy Rain",71:"Light Snow",73:"Snow",75:"Heavy Snow",80:"Showers",81:"Rain",82:"Heavy Rain",95:"Thunderstorm"};

async function loadWeather() {
    if (!config.weather.show) { document.getElementById("weather-widget").style.display = "none"; return; }
    const data = await fetchJSON("/api/weather");
    if (!data) { console.log("[WEATHER] No data returned"); return; }
    if (data.error) { console.log("[WEATHER] Error:", data.error); return; }
    document.getElementById("weather-widget").style.display = "";
    renderWeather(data);
    applyWeatherFontScale();
}

function renderWeather(data) {
    const w = document.getElementById("weather-widget");
    const unit = config.weather.unit === "f" ? "°F" : "°C";
    const sym = config.weather.unit === "f" ? "°" : "°";
    const cw = data.current_weather || {};
    const code = cw.weathercode || 0;
    const icon = wmoIcon(code);
    const desc = WMO_DESC[code] || "—";
    const temp = Math.round(cw.temperature || 0);
    const wind = Math.round(cw.windspeed || 0);

    const hourly = data.hourly || {};
    const daily = data.daily || {};
    const nowHour = new Date().getHours();

    let hourlyHTML = "";
    for (let i = 0; i < 5; i++) {
        const idx = nowHour + i;
        if (idx >= (hourly.time || []).length) break;
        const t = Math.round(Number(hourly.temperature_2m[idx]) || 0);
        const c = wmoIcon(hourly.weathercode[idx]);
        const precip = Number(hourly.precipitation_probability ? hourly.precipitation_probability[idx] : 0) || 0;
        const label = i === 0 ? "Now" : `${(idx % 24) > 12 ? (idx%24)-12 : (idx%24)||12}${idx%24>=12?"p":"a"}`;
        const precipHTML = precip > 20 ? `<span class="wf-precip">${precip}%</span>` : "";
        hourlyHTML += `<div class="weather-forecast-item${i===0?" now":""}"><span class="wf-time">${label}</span><span class="wf-icon">${c}</span><span class="wf-temp">${t}${sym}</span>${precipHTML}</div>`;
    }

    let dailyHTML = "";
    let daily3HTML = "";
    const dayNames = ["Sun","Mon","Tue","Wed","Thu","Fri","Sat"];
    for (let i = 0; i < Math.min(6, (daily.time || []).length); i++) {
        const hi = Math.round(Number(daily.temperature_2m_max[i]) || 0);
        const lo = Math.round(Number(daily.temperature_2m_min[i]) || 0);
        const c = wmoIcon(daily.weathercode[i]);
        const precip = Number(daily.precipitation_probability_max ? daily.precipitation_probability_max[i] : 0) || 0;
        const d = new Date(daily.time[i]);
        const label = i === 0 ? "Today" : dayNames[d.getDay()];
        const precipHTML = precip > 20 ? `<span class="wf-precip">${precip}%</span>` : "";
        const item = `<div class="weather-forecast-item${i===0?" now":""}"><span class="wf-time">${label}</span><span class="wf-icon">${c}</span><span class="wf-temp">${hi}${sym}</span><span class="wf-temp-range">${lo}${sym}</span>${precipHTML}</div>`;
        dailyHTML += item;
        if (i < 3) daily3HTML += item;
    }

    const humidity = hourly.relative_humidity_2m ? Math.round(Number(hourly.relative_humidity_2m[nowHour]) || 0) : "—";
    w.innerHTML = `
        <div class="weather-header">
            <span class="weather-location"><i class="fas fa-map-marker-alt"></i> ${escapeHTML(config.weather.city)}${staleNote(data._status)}</span>
            <div class="weather-view-toggle">
                <button class="weather-view-btn active" data-wview="hourly">Hourly</button>
                <button class="weather-view-btn" data-wview="daily">Daily</button>
                <button class="weather-view-btn" data-wview="weekly">Weekly</button>
            </div>
        </div>
        <div class="weather-current">
            <div class="weather-icon-big">${icon}</div>
            <div class="weather-temp-big">${temp}${sym}</div>
            <div><div class="weather-condition">${desc}</div>
            <div class="weather-current-details">Humidity ${humidity}% · Wind ${wind} mph</div></div>
        </div>
        <div id="weather-hourly" class="weather-forecast">${hourlyHTML}</div>
        <div id="weather-daily" class="weather-forecast" style="display:none;">${daily3HTML}</div>
        <div id="weather-weekly" class="weather-forecast" style="display:none;">${dailyHTML}</div>
    `;
    const view = config.weather.defaultView || "hourly";
    const btn = w.querySelector(`[data-wview="${view}"]`);
    if (btn && view !== "hourly") btn.click();
}

function applyPhotoEffects() {
    const fx = config.effects || FX_DEFAULTS;
    const blur = fx.blur ?? 60;
    const brightness = (fx.brightness ?? 30) / 100;
    const saturation = (fx.saturation ?? 130) / 100;
    const fade = fx.fade !== false;
    const fadeInt = fx.fadeIntensity ?? 85;
    const seam = fx.seam ?? 60;

    // Update CSS custom properties on the slideshow container
    const root = document.documentElement;
    root.style.setProperty("--fx-blur", `${blur}px`);
    root.style.setProperty("--fx-brightness", brightness);
    root.style.setProperty("--fx-saturation", saturation);
    root.style.setProperty("--fx-overflow", `${blur + 20}px`);
    root.style.setProperty("--fx-fade-size", fade ? `${fadeInt}% ${fadeInt}%` : "100% 100%");
    root.style.setProperty("--fx-fade-stop", fade ? "60%" : "100%");
    root.style.setProperty("--fx-seam", `${seam}px`);

    // Apply to existing elements
    document.querySelectorAll(".slide-bg, .portrait-bg").forEach(el => {
        el.style.filter = `blur(${blur}px) brightness(${brightness}) saturate(${saturation})`;
        const ov = blur + 20;
        el.style.top = `-${ov}px`; el.style.left = `-${ov}px`;
        el.style.width = `calc(100% + ${ov*2}px)`; el.style.height = `calc(100% + ${ov*2}px)`;
    });
    document.querySelectorAll(".portrait-half img").forEach(el => {
        if (fade) {
            el.style.maskImage = `radial-gradient(ellipse ${fadeInt}% ${fadeInt}% at center, black 60%, transparent 100%)`;
            el.style.webkitMaskImage = `radial-gradient(ellipse ${fadeInt}% ${fadeInt}% at center, black 60%, transparent 100%)`;
        } else {
            el.style.maskImage = "none"; el.style.webkitMaskImage = "none";
        }
    });
    document.querySelectorAll(".portrait-half:first-child::after").forEach(el => {
        // Can't style pseudo-elements directly, handled via CSS vars
    });
}

function applyWeatherFontScale() {
    const w = document.getElementById("weather-widget");
    if (!w) return;
    const scale = (config.weather.fontScale || 100) / 100;
    const sizes = {
        ".weather-temp-big": 58, ".weather-icon-big": 40, ".weather-condition": 20,
        ".weather-current-details": 15, ".weather-location": 15, ".wf-time": 14,
        ".wf-icon": 19, ".wf-temp": 17, ".wf-temp-range": 14, ".wf-precip": 14,
        ".weather-view-btn": 14
    };
    for (const [sel, base] of Object.entries(sizes)) {
        w.querySelectorAll(sel).forEach(el => el.style.fontSize = `${Math.max(14, Math.round(base * scale))}px`);
    }
}

function setupWeatherToggle() {
    document.getElementById("slideshow-container").addEventListener("click", e => {
        const btn = e.target.closest(".weather-view-btn");
        if (!btn) return;
        e.stopPropagation();
        document.querySelectorAll(".weather-view-btn").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        const view = btn.dataset.wview;
        const hourly = document.getElementById("weather-hourly");
        const daily = document.getElementById("weather-daily");
        const weekly = document.getElementById("weather-weekly");
        if (hourly) hourly.style.display = view === "hourly" ? "flex" : "none";
        if (daily) daily.style.display = view === "daily" ? "flex" : "none";
        if (weekly) weekly.style.display = view === "weekly" ? "flex" : "none";
    });
}

// ==================== NEWS ====================
let newsSignature = null;
let newsRetryTimer = null;

async function loadNews(force) {
    if (!config.news.show) {
        document.getElementById("news-ticker").style.display = "none";
        document.getElementById("news-cards").style.display = "none";
        layoutTickers();
        return;
    }
    const url = force ? "/api/news?force=true" : "/api/news";
    const data = await fetchJSON(url);
    if (!data) return;
    clearTimeout(newsRetryTimer);
    if (data.loading || data.refreshing) newsRetryTimer = setTimeout(() => loadNews(false), 2500);
    if (!data.articles || !data.articles.length) return;

    // Refresh interval controls source downloads; it must not reset the visual
    // scroll when the article list did not change. A stable signature preserves
    // the animation position while the backend checks feeds in the background.
    const signature = JSON.stringify(data.articles.map((a) => [a.source, a.title, a.link || ""]));
    if (signature !== newsSignature) {
        const tickerEl = document.getElementById("ticker-content");
        let tickerHTML = "";
        data.articles.forEach(a => {
            tickerHTML += `<span class="ticker-item"><span class="ticker-source">${escapeHTML(a.source)}</span> ${escapeHTML(a.title)}</span><span class="ticker-sep">•</span>`;
        });
        // Keep the duplicate in its own equal-width group. When only a few
        // stories are available, each group still spans the track, which adds
        // breathing room instead of showing the same headline twice at once.
        tickerEl.innerHTML = `<span class="ticker-copy">${tickerHTML}</span>`
            + `<span class="ticker-copy" aria-hidden="true">${tickerHTML}</span>`;

        const cardsEl = document.getElementById("news-cards");
        let cardsHTML = "";
        data.articles.slice(0, 5).forEach(a => {
            cardsHTML += `<div class="news-card"><span class="news-card-source">${escapeHTML(a.source)}</span><span class="news-card-title">${escapeHTML(a.title)}</span></div>`;
        });
        cardsEl.innerHTML = cardsHTML;
        newsSignature = signature;
    }

    if (config.news.style === "ticker") {
        document.getElementById("news-ticker").style.display = "flex";
        document.getElementById("news-cards").style.display = "none";
    } else {
        document.getElementById("news-ticker").style.display = "none";
        document.getElementById("news-cards").style.display = "flex";
    }
    applyNewsTickerStyle();
}

function applyNewsTickerStyle() {
    const ticker = document.getElementById("news-ticker");
    if (!ticker) return;
    const nfs = config.news.fontSize || 14;
    const nfont = config.news.font || "Outfit";
    ticker.style.height = `${config.news.height || 42}px`;
    ticker.style.fontFamily = `'${nfont}', sans-serif`;
    ticker.querySelectorAll(".ticker-item").forEach(i => i.style.fontSize = `${Math.max(nfs, 14)}px`);
    ticker.querySelectorAll(".ticker-source").forEach(i => i.style.fontSize = `${Math.max(nfs - 6, 14)}px`);
    const label = ticker.querySelector(".ticker-label");
    if (label) label.style.fontSize = `${Math.max(nfs - 6, 14)}px`;
    // Apply scroll speed proportional to content width
    // Speed setting is now px/sec directly from the slider
    const pxPerSec = parseInt(config.news.speed) || 150;
    const content = ticker.querySelector(".ticker-content");
    if (content) {
        // Content is duplicated, so half the scrollWidth is one full set.
        // translateX percentages use the visible element width, not scrollWidth;
        // pass the real pixel distance to CSS or the animation would rewind
        // after only half a screen and repeat the first few headlines.
        const halfWidth = content.scrollWidth / 2;
        const duration = Math.max(halfWidth / pxPerSec, 1);
        content.style.setProperty("--ticker-distance", `${-halfWidth}px`);
        content.style.animationDuration = `${duration}s`;
    }
    layoutTickers();
}

// ==================== STOCKS ====================
async function loadStocks(force) {
    if (!config.stocks || !config.stocks.show) {
        document.getElementById("stock-ticker").style.display = "none";
        layoutTickers();
        return;
    }
    const url = force ? "/api/stocks?force=true" : "/api/stocks";
    const data = await fetchJSON(url);
    if (!data || !data.articles || !data.articles.length) {
        document.getElementById("stock-ticker").style.display = "none";
        layoutTickers();
        return;
    }
    const el = document.getElementById("stock-ticker-content");
    let html = "";
    data.articles.forEach(a => {
        html += `<span class="ticker-item"><span class="ticker-source">${escapeHTML(a.source)}</span> ${escapeHTML(a.title)}</span><span class="ticker-sep">•</span>`;
    });
    el.innerHTML = html + html;
    document.getElementById("stock-ticker").style.display = "flex";
    applyStockTickerStyle();
}

function applyStockTickerStyle() {
    const st = document.getElementById("stock-ticker");
    if (!st || !config.stocks) return;
    const sfs = config.stocks.fontSize || 12;
    st.style.height = `${config.stocks.height || 36}px`;
    st.querySelectorAll(".ticker-item").forEach(i => i.style.fontSize = `${Math.max(sfs, 14)}px`);
    st.querySelectorAll(".ticker-source").forEach(i => i.style.fontSize = `${Math.max(sfs - 4, 14)}px`);
    const label = st.querySelector(".ticker-label");
    if (label) label.style.fontSize = `${Math.max(sfs - 4, 14)}px`;
    // Scale animation duration to content width
    const content = st.querySelector(".ticker-content");
    if (content) {
        const halfWidth = content.scrollWidth / 2;
        const duration = Math.max(halfWidth / 150, 10);
        content.style.setProperty("--ticker-distance", `${-halfWidth}px`);
        content.style.animationDuration = `${duration}s`;
    }
    layoutTickers();
}

// ==================== NOTES ====================
async function loadNotes() {
    const data = await fetchJSON("/api/notes");
    if (!data) return;
    renderNotes(data.notes || []);
}

function renderNotes(notes) {
    const list = document.getElementById("notes-list");
    list.innerHTML = "";
    const pinnedNotes = [];
    notes.forEach(n => {
        const card = document.createElement("div");
        card.className = "note-card";
        card.style.borderLeftColor = n.color || "#fbbc04";
        card.dataset.id = n.id;
        const timeAgo = getTimeAgo(n.timestamp);
        card.innerHTML = `<div class="note-text">${escapeHTML(n.text)}</div>
            <div class="note-meta"><span class="note-author">${escapeHTML(n.author)}</span> · <span class="note-time">${timeAgo}</span>
            <button class="note-pin${n.pinned ? " active" : ""}" title="Pin to overlay"><i class="fas fa-thumbtack"></i></button>
            <button class="note-delete"><i class="fas fa-trash"></i></button></div>`;
        list.appendChild(card);
        if (n.pinned) pinnedNotes.push(n);
    });
    setupNoteButtons();
    showPinnedNotes(pinnedNotes);
}

function escapeHTML(str) {
    return String(str ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function getTimeAgo(ts) {
    const diff = (Date.now() - new Date(ts).getTime()) / 1000;
    if (diff < 60) return "Just now";
    if (diff < 3600) return `${Math.floor(diff/60)} min ago`;
    if (diff < 86400) return `${Math.floor(diff/3600)} hr ago`;
    return `${Math.floor(diff/86400)} days ago`;
}

function showPinnedNotes(notes) {
    const el = document.getElementById("pinned-note");
    if (!notes || notes.length === 0 || config.notes.showOverlay === false) {
        el.style.display = "none";
        return;
    }
    el.querySelector(".pinned-note-icon").innerHTML = `<i class="fas fa-thumbtack"></i> Pinned${notes.length > 1 ? ` <span class="pinned-count">${notes.length}</span>` : ""}`;
    let container = el.querySelector(".pinned-notes-container");
    if (!container) {
        container = document.createElement("div");
        container.className = "pinned-notes-container";
        el.appendChild(container);
    }
    container.replaceChildren(...notes.slice(0, 3).map(n => {
        const item = document.createElement("div");
        item.className = "pinned-note-item";
        const text = document.createElement("div");
        text.className = "pinned-note-text";
        text.textContent = n.text;
        const meta = document.createElement("div");
        meta.className = "pinned-note-meta";
        meta.textContent = `${n.author || "Family"} · ${getTimeAgo(n.timestamp)}`;
        item.append(text, meta);
        return item;
    }));
    applyNoteOverlayStyle();
    el.style.display = "";
}

// White (the shipped default) means "follow the theme"; any other colour is the user's choice.
function themedColor(value) {
    return !value || value.toLowerCase() === "#ffffff" ? "" : value;
}

function glassBackground(opacity, reference) {
    if (opacity >= reference) {
        const pct = Math.round(Math.min(1, (opacity - reference) / (100 - reference)) * 100);
        return `color-mix(in srgb, var(--fd-surface-strong) ${pct}%, var(--fd-surface))`;
    }
    return `color-mix(in srgb, var(--fd-surface) ${Math.round(Math.max(0.3, opacity / reference) * 100)}%, transparent)`;
}

function applyNoteOverlayStyle() {
    const el = document.getElementById("pinned-note");
    el.querySelectorAll(".pinned-notes-container .pinned-note-text").forEach(textEl => {
        textEl.style.fontFamily = config.notes.overlayFont ? `'${config.notes.overlayFont}', Georgia, serif` : "";
        textEl.style.fontSize = `${Math.max(14, config.notes.overlayFontSize)}px`;
        textEl.style.color = themedColor(config.notes.overlayColor);
        textEl.style.fontWeight = config.notes.overlayWeight || "400";
        textEl.style.fontStyle = config.notes.overlayItalic ? "italic" : "normal";
    });
    el.style.setProperty("--note-width", `${config.notes.overlayWidth}px`);
    el.style.background = glassBackground(config.notes.overlayOpacity, 50);
}

function setupNoteButtons() {
    document.querySelectorAll(".note-delete").forEach(btn => {
        btn.onclick = async (e) => {
            e.stopPropagation();
            const id = btn.closest(".note-card").dataset.id;
            await fetch(`/api/notes/${id}`, { method: "DELETE" });
            loadNotes();
        };
    });
    document.querySelectorAll(".note-pin").forEach(btn => {
        btn.onclick = async (e) => {
            e.stopPropagation();
            const id = btn.closest(".note-card").dataset.id;
            await fetch(`/api/notes/${id}/pin`, { method: "POST" });
            loadNotes();
        };
    });
}

// Add note
document.addEventListener("DOMContentLoaded", () => {
    document.getElementById("btn-add-note").addEventListener("click", async () => {
        const text = document.getElementById("note-input").value.trim();
        if (!text) return;
        const author = document.getElementById("note-author").value.trim() || "Anonymous";
        const color = document.getElementById("note-color").value;
        await fetch("/api/notes", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text, author, color })
        });
        document.getElementById("note-input").value = "";
        loadNotes();
    });

    document.getElementById("pinned-note-close").addEventListener("click", (e) => {
        e.stopPropagation();
        document.getElementById("pinned-note").style.display = "none";
        // Unpin all via API
        document.querySelectorAll(".note-pin.active").forEach(async btn => {
            const id = btn.closest(".note-card").dataset.id;
            await fetch(`/api/notes/${id}/pin`, { method: "POST" });
            btn.classList.remove("active");
        });
    });
});

// ==================== CALENDAR ====================
function renderCalendarWidget(data) {
    const widget = document.getElementById("calendar-widget");
    const list = document.getElementById("calendar-widget-list");
    if (!config.calendar.connected || config.calendar.showWidget === false || !data || data.connected === false) {
        widget.style.display = "none";
        return;
    }
    const events = (data.events || []).slice(0, config.calendar.widgetEvents || 3);
    const today = new Date().toDateString();
    const tomorrow = new Date(Date.now() + 86400000).toDateString();
    const rows = events.map(ev => {
        const startRaw = (ev.start && (ev.start.dateTime || ev.start.date)) || "";
        const allDay = !(ev.start && ev.start.dateTime);
        const d = allDay ? new Date(`${startRaw}T00:00:00`) : new Date(startRaw);
        const ds = d.toDateString();
        const day = ds === today ? "" : ds === tomorrow ? "Tomorrow " : d.toLocaleDateString([], { weekday: "short" }) + " ";
        const row = document.createElement("div");
        row.className = "cw-event";
        const time = document.createElement("div");
        time.className = "cw-time";
        const clock = allDay ? "All day" : d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
        time.textContent = day ? `${day.trim()}\n${clock}` : clock;
        const body = document.createElement("div");
        const title = document.createElement("div");
        title.className = "cw-title";
        title.textContent = ev.summary || "Busy";
        body.append(title);
        if (ev.location) {
            const where = document.createElement("div");
            where.className = "cw-where";
            where.textContent = ev.location;
            body.append(where);
        }
        row.append(time, body);
        return row;
    });
    if (!rows.length) {
        const empty = document.createElement("div");
        empty.className = "cw-empty";
        empty.textContent = "Nothing scheduled";
        rows.push(empty);
    }
    list.replaceChildren(...rows);
    widget.style.display = "";
}

async function loadCalendar() {
    if (!config.calendar.connected) { renderCalendarWidget(null); return; }
    const data = await fetchJSON("/api/calendar");
    renderCalendarWidget(data);
    if (!data || !data.events || !data.events.length) {
        document.getElementById("agenda-events").innerHTML = '<p style="opacity:0.6;text-align:center;padding:40px;">No upcoming events</p>';
        return;
    }

    // Group events by day
    const days = {};
    const dayNames = ["Sunday","Monday","Tuesday","Wednesday","Thursday","Friday","Saturday"];
    const monthNames = ["January","February","March","April","May","June","July","August","September","October","November","December"];
    const colors = ["#4285f4","#ea4335","#34a853","#fbbc04","#a259ff","#ff6d01"];

    data.events.forEach((ev, i) => {
        const start = ev.start.dateTime || ev.start.date;
        const d = new Date(start);
        const key = d.toDateString();
        if (!days[key]) days[key] = { date: d, events: [] };
        days[key].events.push({ ...ev, color: colors[i % colors.length] });
    });

    let html = "";
    const today = new Date().toDateString();
    const tomorrow = new Date(Date.now() + 86400000).toDateString();

    Object.values(days).forEach(day => {
        const d = day.date;
        let label = `${dayNames[d.getDay()]}, ${monthNames[d.getMonth()]} ${d.getDate()}`;
        if (d.toDateString() === today) label = `Today — ${label}`;
        else if (d.toDateString() === tomorrow) label = `Tomorrow — ${label}`;

        html += `<div class="events-section"><h3>${label}</h3>`;
        day.events.forEach(ev => {
            const start = ev.start.dateTime ? new Date(ev.start.dateTime).toLocaleTimeString([], {hour:'numeric',minute:'2-digit'}) : "All day";
            const end = ev.end.dateTime ? new Date(ev.end.dateTime).toLocaleTimeString([], {hour:'numeric',minute:'2-digit'}) : "";
            const time = end ? `${start} – ${end}` : start;
            const loc = ev.location ? `<div class="event-location"><i class="fas fa-map-marker-alt"></i> ${escapeHTML(ev.location)}</div>` : "";
            html += `<div class="event-card" style="border-left-color:${ev.color};"><div class="event-time">${time}</div><div class="event-title">${escapeHTML(ev.summary || "No title")}</div>${loc}</div>`;
        });
        html += `</div>`;
    });

    document.getElementById("agenda-events").innerHTML = html;

    // Also build week and month views
    loadCalendarEmbeds();
    applyAgendaFontSize();
}

function loadCalendarEmbeds() {
    const embedUrl = config.calendar.embedUrl || "";
    if (!embedUrl) {
        document.getElementById("cal-embed-week").src = "";
        document.getElementById("cal-embed-month").src = "";
        return;
    }
    // Set week view embed (add mode=WEEK)
    let weekUrl = embedUrl;
    if (weekUrl.includes("?")) weekUrl += "&mode=WEEK";
    else weekUrl += "?mode=WEEK";
    weekUrl += "&showTitle=0&showNav=1&showPrint=0&showTabs=0&showCalendars=0";
    document.getElementById("cal-embed-week").src = weekUrl;

    // Set month view embed (default mode)
    let monthUrl = embedUrl;
    if (monthUrl.includes("?")) monthUrl += "&mode=MONTH";
    else monthUrl += "?mode=MONTH";
    monthUrl += "&showTitle=0&showNav=1&showPrint=0&showTabs=0&showCalendars=0";
    document.getElementById("cal-embed-month").src = monthUrl;
}

// ==================== COMMUTE ====================
async function loadCommute() {
    if (config.commute.show === false) { document.getElementById("commute-widget").style.display = "none"; return; }
    const data = await fetchJSON("/api/commute");
    if (!data) { document.getElementById("commute-widget").style.display = "none"; return; }
    const items = [];
    ["commute1", "commute2"].forEach(key => {
        const c = config.commute[key];
        if (c.enabled && data[key]) {
            const d = data[key];
            const traffic = d.durationValue < 1800 ? "light" : d.durationValue < 3600 ? "moderate" : "heavy";
            const trafficLabel = traffic === "light" ? "Light" : traffic === "moderate" ? "Moderate" : "Heavy";
            items.push(`<div class="commute-item">
                <div class="commute-info"><div class="commute-name">${escapeHTML(c.label || key)}</div><div class="commute-route">via ${escapeHTML(d.summary || "")}${d.stale ? " · last known" : ""}</div></div>
                <div class="commute-eta"><div class="commute-time">${escapeHTML(d.duration)}</div><div class="commute-traffic traffic-${traffic}"><i class="fas fa-circle"></i> ${trafficLabel}</div></div>
            </div>`);
        }
    });
    if (items.length) {
        document.getElementById("commute-widget").innerHTML = '<div class="fd-label"><i class="fas fa-car"></i> Traffic</div>' + items.join('<div class="commute-divider"></div>');
        document.getElementById("commute-widget").style.display = "";
    } else {
        document.getElementById("commute-widget").style.display = "none";
    }
}

// ==================== NETWORK STATUS ====================
async function checkNetwork() {
    const data = await fetchJSON("/api/status");
    if (data) {
        // Announce an internet outage for two minutes, then stay quiet: widgets mark their
        // data as stale and the phone's System tab keeps the details.
        if (data.internet) FD.netDownSince = null;
        else if (!FD.netDownSince) FD.netDownSince = Date.now();
        const recent = FD.netDownSince && Date.now() - FD.netDownSince < 120000;
        FD.setNotice("network", recent ? "No internet. Showing the last weather, news and calendar." : "");
    }
    FD.lastStatus = data;
}

// ==================== OVERLAY CYCLE ====================
function setupOverlayCycle() {
    if (!config.display.autoCycle) return;
    const showMs = (config.display.cycleShowMin * 60 + config.display.cycleShowSec) * 1000;
    const hideMs = (config.display.cycleHideMin * 60 + config.display.cycleHideSec) * 1000;
    if (showMs <= 0 || hideMs <= 0) return;

    function cycle() {
        showOverlays();
        setTimeout(() => {
            hideOverlays();
            setTimeout(cycle, hideMs);
        }, showMs);
    }
    setTimeout(cycle, showMs);
}

function showOverlays() {
    overlaysVisible = true;
    document.getElementById("slideshow-container").classList.remove("overlays-hidden");
}

function hideOverlays() {
    overlaysVisible = false;
    document.getElementById("slideshow-container").classList.add("overlays-hidden");
}

// ==================== AUTO-HIDE (idle detection) ====================

function setupAutoHide() {
    if (!config.display.autoHide) return;
    const ms = (config.display.autoHideMin * 60 + config.display.autoHideSec) * 1000;
    if (ms <= 0) return;

    function resetAutoHide() {
        showOverlays();
        clearTimeout(autoHideTimer);
        autoHideTimer = setTimeout(hideOverlays, ms);
    }

    document.addEventListener("mousemove", resetAutoHide);
    document.addEventListener("click", resetAutoHide);
    document.addEventListener("keydown", resetAutoHide);
    // Start the timer
    autoHideTimer = setTimeout(hideOverlays, ms);
}

// ==================== BURN-IN PROTECTION ====================
let burnInInterval = null;

function setupBurnInProtection() {
    if (!config.display.burnInProtection) return;
    burnInInterval = setInterval(() => {
        const root = document.documentElement.style;
        root.setProperty("--fd-burn-x", `${Math.round(Math.random() * 10 - 5)}px`);
        root.setProperty("--fd-burn-y", `${Math.round(Math.random() * 8 - 4)}px`);
    }, 300000);
}

// ==================== SCREEN SCHEDULE ====================
let scheduleInterval = null;

function parseTimeToMinutes(timeStr) {
    const match = /(\d+):(\d+)\s*(AM|PM)/i.exec(timeStr || "");
    if (!match) return null;
    let hours = parseInt(match[1], 10);
    const mins = parseInt(match[2], 10);
    const ampm = match[3].toUpperCase();
    if (ampm === "PM" && hours !== 12) hours += 12;
    if (ampm === "AM" && hours === 12) hours = 0;
    return hours * 60 + mins;
}

function screenShouldBeOn(now) {
    if (config.display.screenSchedule !== "custom") return true;
    const weekend = now.getDay() === 0 || now.getDay() === 6;
    const on = parseTimeToMinutes(weekend ? config.display.weekendOn : config.display.weekdayOn);
    const off = parseTimeToMinutes(weekend ? config.display.weekendOff : config.display.weekdayOff);
    if (on === null || off === null || on === off) return true;
    const t = now.getHours() * 60 + now.getMinutes();
    return on < off ? (t >= on && t < off) : (t >= on || t < off);
}

let manualWakeUntil = Number(sessionStorage.getItem("fd:manual-wake-until") || 0);

function nextScheduledOn(now) {
    for (let days = 0; days < 8; days++) {
        const date = new Date(now.getFullYear(), now.getMonth(), now.getDate() + days);
        const weekend = date.getDay() === 0 || date.getDay() === 6;
        const minutes = parseTimeToMinutes(weekend ? config.display.weekendOn : config.display.weekdayOn);
        if (minutes === null) continue;
        date.setHours(Math.floor(minutes / 60), minutes % 60, 0, 0);
        if (date > now) return date;
    }
    return null;
}

function updateSleepClock() {
    const now = new Date();
    const hour = 30 * (now.getHours() % 12) + 0.5 * now.getMinutes();
    const minute = 6 * now.getMinutes() + 0.1 * now.getSeconds();
    const second = 6 * now.getSeconds();
    document.getElementById("sleep-hour").style.transform = `rotate(${hour}deg)`;
    document.getElementById("sleep-minute").style.transform = `rotate(${minute}deg)`;
    document.getElementById("sleep-second").style.transform = `rotate(${second}deg)`;
    document.querySelector(".analog-clock").setAttribute("aria-label", now.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }));
}

function setupScreenSchedule() {
    const sleepScreen = document.getElementById("sleep-screen");
    const message = document.getElementById("sleep-message");

    function wakeFor(minutes) {
        manualWakeUntil = Date.now() + Math.max(1, minutes) * 60000;
        sessionStorage.setItem("fd:manual-wake-until", String(manualWakeUntil));
        checkSchedule(true);
    }
    FD.wakeFor = wakeFor;
    document.getElementById("sleep-wake").addEventListener("click", () => wakeFor(60));

    function checkSchedule(force = false) {
        const now = new Date();
        const scheduledOn = screenShouldBeOn(now);
        const manuallyAwake = manualWakeUntil > Date.now();
        const on = scheduledOn || manuallyAwake;
        const offMode = config.display.offMode || "clock";
        const ambientClock = !on && offMode === "clock";
        const mode = on ? "on" : ambientClock ? "clock" : "monitor";
        if (!force && mode === FD.screenMode) return;
        FD.screenMode = mode;
        FD.screenOn = on;
        document.getElementById("slideshow-container").style.display = on ? "" : "none";
        sleepScreen.hidden = !ambientClock;
        document.body.style.background = "#000";
        FD.setScreenAwake(on || ambientClock);

        if (ambientClock) {
            const next = nextScheduledOn(now);
            message.textContent = next
                ? `Scheduled off · dashboard returns ${next.toLocaleString([], { weekday: "long", hour: "numeric", minute: "2-digit" })}.`
                : "Scheduled display hours are over.";
            updateSleepClock();
        }
        if (config.display.screenSchedule === "custom") {
            const action = on || ambientClock ? "screen_on" : "screen_off";
            fetch(`/api/actions/${action}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => {});
        }
    }

    updateSleepClock();
    setInterval(updateSleepClock, 1000);
    checkSchedule(true);
    scheduleInterval = setInterval(checkSchedule, 30000);
}

// ==================== THEME AND DENSITY ====================
function applyOverlayTheme() {
    FD.applyTheme(config.display.theme || "auto");
    document.documentElement.dataset.density = config.display.density || "all";
    const shade = Math.max(0, Math.min(100, Number(config.display.photoShade ?? 45)));
    document.documentElement.style.setProperty("--fd-photo-shade-opacity", String(shade / 100));
}

// ==================== PLAYBACK CONTROLS ====================
let slideshowPaused = false;

function setupPlaybackBar() {
    // Position playback bar dynamically above tickers
    updatePlaybackBarPosition();

    // Play/Pause slideshow
    document.getElementById("pb-playpause").addEventListener("click", e => {
        e.stopPropagation();
        slideshowPaused = !slideshowPaused;
        const icon = e.currentTarget.querySelector("i");
        if (slideshowPaused) {
            clearInterval(slideshowTimer);
            icon.className = "fas fa-play";
            // Pause any playing video
            document.querySelectorAll("video").forEach(v => v.pause());
        } else {
            icon.className = "fas fa-pause";
            document.querySelectorAll("video").forEach(v => v.play());
            startSlideshow();
        }
    });

    // Next
    document.getElementById("pb-next").addEventListener("click", e => {
        e.stopPropagation();
        if (slideshowPaused) { slideshowPaused = false; document.querySelector("#pb-playpause i").className = "fas fa-pause"; }
        nextSlide(); clearInterval(slideshowTimer); startSlideshow();
    });

    // Previous
    document.getElementById("pb-prev").addEventListener("click", e => {
        e.stopPropagation();
        if (slideshowPaused) { slideshowPaused = false; document.querySelector("#pb-playpause i").className = "fas fa-pause"; }
        prevSlide(); clearInterval(slideshowTimer); startSlideshow();
    });

    // Mute toggle — system mute via API
    document.getElementById("pb-mute").addEventListener("click", e => {
        e.stopPropagation();
        fetch("/api/volume/mute", { method: "POST" }).then(r => r.json()).then(data => {
            const icon = document.getElementById("pb-mute").querySelector("i");
            if (data.muted) {
                icon.className = "fas fa-volume-mute";
                document.getElementById("pb-mute").classList.add("muted");
            } else {
                icon.className = "fas fa-volume-up";
                document.getElementById("pb-mute").classList.remove("muted");
            }
        });
    });

    // Initialize mute button state from system
    fetchJSON("/api/volume").then(data => {
        if (data) {
            const muteBtn = document.getElementById("pb-mute");
            if (data.muted) {
                muteBtn.querySelector("i").className = "fas fa-volume-mute";
                muteBtn.classList.add("muted");
            }
        }
    });

    // Volume slider — controls system volume
    const volSlider = document.getElementById("pb-volume-slider");
    // Get initial volume
    fetchJSON("/api/volume").then(data => {
        if (data && data.volume !== undefined) volSlider.value = data.volume;
    });
    let volDebounce = null;
    volSlider.addEventListener("input", e => {
        e.stopPropagation();
        clearTimeout(volDebounce);
        volDebounce = setTimeout(() => {
            fetch("/api/volume", {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({volume: parseInt(e.target.value)})
            });
        }, 100);
    });
}

function updatePlaybackBarPosition() {
    layoutTickers();
}

// ==================== PANELS ====================
function setupPanels() {
    const cal = document.getElementById("calendar-panel");
    const notes = document.getElementById("notes-panel");
    const music = document.getElementById("music-panel");

    const closeAll = () => {
        cal.classList.remove("panel-visible", "panel-fullscreen");
        notes.classList.remove("panel-visible");
        music.classList.remove("panel-visible");
        FD.closeSettings();
    };
    FD.closePanels = closeAll;
    FD.openMusicPanel = () => { closeAll(); music.classList.add("panel-visible"); Music.renderQueue(); if (Music.refreshHistory) Music.refreshHistory(); };

    document.getElementById("btn-calendar").addEventListener("click", e => { e.stopPropagation(); closeAll(); cal.classList.toggle("panel-visible"); });
    document.getElementById("btn-settings").addEventListener("click", e => { e.stopPropagation(); closeAll(); FD.openSettings(); });
    document.getElementById("btn-qr").addEventListener("click", e => { e.stopPropagation(); closeAll(); FD.showOnboarding(120); });
    document.getElementById("btn-notes").addEventListener("click", e => { e.stopPropagation(); closeAll(); notes.classList.toggle("panel-visible"); });
    document.getElementById("btn-close-calendar").addEventListener("click", closeAll);
    document.getElementById("btn-close-notes").addEventListener("click", () => notes.classList.remove("panel-visible"));
    document.getElementById("btn-close-music").addEventListener("click", () => music.classList.remove("panel-visible"));
    document.getElementById("btn-music").addEventListener("click", e => { e.stopPropagation(); FD.openMusicPanel(); });
    document.getElementById("calendar-widget").addEventListener("click", e => { e.stopPropagation(); closeAll(); cal.classList.add("panel-visible"); });

    // Mic button
    document.getElementById("btn-mic").addEventListener("click", e => {
        e.stopPropagation();
        startVoiceCommand();
    });

    // Voice overlay close button
    document.getElementById("voice-close").addEventListener("click", e => {
        e.stopPropagation();
        stopVoiceCommand();
    });

    // Virtual keyboard toggle
    let vkbEnabled = false;
    document.getElementById("btn-keyboard").addEventListener("click", e => {
        e.stopPropagation();
        vkbEnabled = !vkbEnabled;
        document.getElementById("btn-keyboard").classList.toggle("fab-active", vkbEnabled);
        if (vkbEnabled) {
            // Enable: listen for focus on text fields
            document.addEventListener("focusin", vkbFocusHandler);
        } else {
            document.removeEventListener("focusin", vkbFocusHandler);
            document.getElementById("vkb-overlay").style.display = "none";
        }
    });

    function vkbFocusHandler(e) {
        if ((e.target.tagName === "INPUT" && e.target.type === "text" && !e.target.readOnly) ||
            (e.target.tagName === "TEXTAREA" && !e.target.readOnly)) {
            // Trigger VKB show — need to access the showVKB function
            vkbTarget = e.target;
            document.getElementById("vkb-preview").textContent = e.target.value;
            document.getElementById("vkb-label").textContent = (e.target.placeholder || e.target.id || "Input") + ":";
            document.querySelector("#vkb-overlay .vkb-emoji-row").style.display = e.target.tagName === "TEXTAREA" ? "" : "none";
            document.getElementById("vkb-overlay").style.display = "block";
        }
    }

    [cal, notes, music].forEach(p => p.addEventListener("click", e => e.stopPropagation()));

    document.getElementById("slideshow-container").addEventListener("click", e => {
        if (e.target.closest("#control-dock,#weather-widget,#commute-widget,#music-widget,#pinned-note,#calendar-widget")) return;
        closeAll();
    });

    // Calendar view toggle
    document.querySelectorAll(".view-toggle-btn").forEach(btn => {
        btn.addEventListener("click", e => {
            e.stopPropagation();
            document.querySelectorAll(".view-toggle-btn").forEach(b => b.classList.remove("active"));
            btn.classList.add("active");
            const view = btn.dataset.view;
            document.querySelectorAll(".cal-view-content").forEach(v => v.style.display = "none");
            document.getElementById(`cal-view-${view}`).style.display = (view === "week" || view === "month") ? "flex" : "block";
            cal.classList.toggle("panel-fullscreen", view === "week" || view === "month");
        });
    });

    // Keyboard shortcuts
    document.addEventListener("keydown", e => {
        if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA" || e.target.tagName === "SELECT") return;
        switch (e.key.toLowerCase()) {
            case "c": document.getElementById("btn-calendar").click(); break;
            case "s": document.getElementById("btn-settings").click(); break;
            case "n": document.getElementById("btn-notes").click(); break;
            case "k": document.getElementById("btn-keyboard").click(); break;
            case "m": startVoiceCommand(); break;
            case "escape": closeAll(); break;
            case "arrowright": nextSlide(); clearInterval(slideshowTimer); startSlideshow(); break;
            case "arrowleft": prevSlide(); clearInterval(slideshowTimer); startSlideshow(); break;
        }
    });

}

// ==================== APPLY CONFIG ====================
function applyConfig() {
    applyOverlayTheme();

    const clockEl = document.getElementById("clock-overlay");
    clockEl.style.fontFamily = `'${config.clock.fontFamily}', sans-serif`;
    document.getElementById("clock-time").style.fontSize = `${config.clock.fontSize}px`;
    document.getElementById("clock-time").style.fontWeight = config.clock.fontWeight;
    clockEl.style.color = themedColor(config.clock.color);
    clockEl.style.fontStyle = config.clock.italic ? "italic" : "normal";
    document.getElementById("clock-date").style.fontSize = `${Math.max(14, config.clock.dateFontSize)}px`;
    applyPosition(clockEl, config.clock.position);

    const weatherEl = document.getElementById("weather-widget");
    applyPosition(weatherEl, config.weather.position);
    weatherEl.style.background = glassBackground(config.weather.opacity, 70);
    const wScale = (config.weather.scale || 100) / 100;
    weatherEl.style.zoom = wScale !== 1 ? String(wScale) : "";
    applyWeatherFontScale();
    if (!config.weather.show) weatherEl.style.display = "none";

    applyPosition(document.getElementById("commute-widget"), config.commute.position || "tr");
    if (config.commute.show === false) document.getElementById("commute-widget").style.display = "none";
    applyPosition(document.getElementById("calendar-widget"), config.calendar.widgetPosition || "bl");
    if (config.calendar.showWidget === false) document.getElementById("calendar-widget").style.display = "none";
    const musicEl = document.getElementById("music-widget");
    applyPosition(musicEl, config.music.position || "br");
    const musicScale = Math.max(50, Math.min(150, Number(config.music.scale ?? 100))) / 100;
    musicEl.style.zoom = musicScale === 1 ? "" : String(musicScale);
    const pinnedEl = document.getElementById("pinned-note");
    applyPosition(pinnedEl, config.notes.overlayPosition || "br");
    if (config.notes.showOverlay === false) pinnedEl.style.display = "none";
    else applyNoteOverlayStyle();

    document.getElementById("progress-bar-container").style.display = config.display.showProgressBar ? "" : "none";
    document.getElementById("photo-info").style.display = config.display.showPhotoInfo ? "" : "none";

    applyNewsTickerStyle();
    applyStockTickerStyle();

    const calZoom = config.calendar.zoom || 100;
    document.querySelectorAll("#cal-embed-week, #cal-embed-month").forEach(iframe => {
        iframe.style.transform = calZoom !== 100 ? `scale(${calZoom / 100})` : "";
        iframe.style.transformOrigin = "top left";
        if (calZoom !== 100) { iframe.style.width = `${10000 / calZoom}%`; iframe.style.height = `${10000 / calZoom}%`; }
    });
    applyAgendaFontSize();
}

function applyAgendaFontSize() {
    const agendaEl = document.getElementById("agenda-events");
    if (!agendaEl) return;
    const afs = Math.max(14, config.calendar.agendaFontSize || 18);
    agendaEl.style.fontSize = `${afs}px`;
    agendaEl.querySelectorAll(".event-title").forEach(e => e.style.fontSize = `${afs}px`);
    agendaEl.querySelectorAll(".event-time").forEach(e => e.style.fontSize = `${Math.max(afs - 3, 14)}px`);
    agendaEl.querySelectorAll(".event-location").forEach(e => e.style.fontSize = `${Math.max(afs - 2, 14)}px`);
    agendaEl.querySelectorAll(".events-section h3").forEach(e => e.style.fontSize = `${Math.max(afs - 2, 14)}px`);
}

function isShown(el) {
    return !!el && getComputedStyle(el).display !== "none";
}

// Tickers sit on the top or bottom edge; the widget layer and controls keep clear of them.
function layoutTickers() {
    const news = document.getElementById("news-ticker");
    const stocks = document.getElementById("stock-ticker");
    const newsTop = config.news && config.news.position === "top";
    const newsH = isShown(news) ? (config.news.height || 52) : 0;
    const stockH = isShown(stocks) ? (config.stocks.height || 46) : 0;
    news.style.height = `${config.news.height || 52}px`;
    stocks.style.height = `${(config.stocks && config.stocks.height) || 46}px`;
    news.style.top = newsTop ? "0" : "auto";
    news.style.bottom = newsTop ? "auto" : "0";
    stocks.style.bottom = `${newsTop ? 0 : newsH}px`;
    const root = document.documentElement.style;
    root.setProperty("--fd-top-bar", `${newsTop ? newsH : 0}px`);
    root.setProperty("--fd-bottom-bar", `${(newsTop ? 0 : newsH) + stockH}px`);
}

function getBottomOffset() {
    layoutTickers();
    return parseInt(getComputedStyle(document.documentElement).getPropertyValue("--fd-bottom-bar"), 10) || 0;
}

const REGIONS = ["tl", "tc", "tr", "cl", "cr", "bl", "bc", "br"];

// A widget's position is the region it lives in; regions stack their widgets so they never overlap.
function applyPosition(el, pos) {
    if (!el) return;
    const region = document.getElementById(`region-${REGIONS.includes(pos) ? pos : "tl"}`);
    if (el.parentElement !== region) region.appendChild(el);
}

// ==================== PHOTO EFFECTS DEFAULTS ====================
const FX_DEFAULTS = { blur: 60, brightness: 30, saturation: 130, fade: true, fadeIntensity: 85, seam: 60 };

// ==================== VIRTUAL KEYBOARD (wall notes) ====================
let vkbTarget = null;
let vkbShift = false;

function setupVirtualKeyboard() {
    const overlay = document.getElementById("vkb-overlay");
    const preview = document.getElementById("vkb-preview");
    const label = document.getElementById("vkb-label");

    function syncToField() {
        if (!vkbTarget) return;
        // Directly set the native value and fire events
        const nativeSetter = Object.getOwnPropertyDescriptor(
            vkbTarget.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype, "value"
        ).set;
        nativeSetter.call(vkbTarget, vkbTarget.value);
        vkbTarget.dispatchEvent(new Event("input", { bubbles: true }));
        vkbTarget.dispatchEvent(new Event("change", { bubbles: true }));
        preview.textContent = vkbTarget.value;

    }

    function showVKB(input) {
        vkbTarget = input;
        preview.textContent = input.value;
        label.textContent = (input.placeholder || input.id || "Input") + ":";
        // Emoji belong in a note, not in a song search or a name.
        overlay.querySelector(".vkb-emoji-row").style.display = input.tagName === "TEXTAREA" ? "" : "none";
        overlay.style.display = "block";
    }

    function hideVKB() {
        overlay.style.display = "none";
        if (vkbTarget) {
            vkbTarget.dispatchEvent(new Event("input", { bubbles: true }));
            vkbTarget.dispatchEvent(new Event("change", { bubbles: true }));
        }
        vkbTarget = null;
        vkbShift = false;
    }

    document.addEventListener("focusin", e => {
        // VKB no longer auto-opens on focus — user clicks keyboard FAB to enable
    });

    document.getElementById("vkb").addEventListener("click", e => {
        e.stopPropagation();
        const btn = e.target.closest(".vkb-key");
        if (!btn || !vkbTarget) return;
        const action = btn.dataset.action;
        const key = btn.dataset.key;

        if (action === "backspace") {
            vkbTarget.value = vkbTarget.value.slice(0, -1);
        } else if (action === "done") {
            hideVKB(); return;
        } else if (action === "shift") {
            vkbShift = !vkbShift;
            btn.classList.toggle("shift-active", vkbShift);
            document.querySelectorAll(".vkb-key[data-key]").forEach(k => {
                if (k.dataset.key.length === 1 && k.dataset.key.match(/[a-z]/i))
                    k.textContent = vkbShift ? k.dataset.key.toUpperCase() : k.dataset.key.toLowerCase();
            });
            return;
        } else if (action === "symbols") {
            document.querySelector(".vkb-symbols").style.display = "block"; return;
        } else if (action === "abc") {
            document.querySelector(".vkb-symbols").style.display = "none"; return;
        } else if (key !== undefined) {
            let char = key;
            if (vkbShift && char.length === 1 && char.match(/[a-z]/i)) {
                char = char.toUpperCase();
                vkbShift = false;
                document.querySelectorAll(".vkb-key[data-action='shift']").forEach(k => k.classList.remove("shift-active"));
                document.querySelectorAll(".vkb-key[data-key]").forEach(k => {
                    if (k.dataset.key.length === 1 && k.dataset.key.match(/[a-z]/i)) k.textContent = k.dataset.key.toLowerCase();
                });
            }
            vkbTarget.value += char;
        }
        syncToField();
    });

    // Emoji keys
    document.querySelectorAll(".vkb-emoji").forEach(btn => {
        btn.addEventListener("click", e => {
            e.stopPropagation();
            if (!vkbTarget) return;
            vkbTarget.value += btn.dataset.key;
            syncToField();
        });
    });

    overlay.addEventListener("click", e => { if (e.target === overlay) hideVKB(); });

    // The wall has no keyboard: fields marked data-vkb open the on-screen keyboard when tapped.
    FD.openKeyboard = showVKB;
    FD.closeKeyboard = hideVKB;
    document.addEventListener("focusin", e => {
        if (e.target && e.target.matches && e.target.matches("[data-vkb]")) showVKB(e.target);
    });
}

// ==================== YOUTUBE MUSIC PLAYER ====================
// The YouTube IFrame API loads only while music is turned on (FD.ensureYouTube).
// The wall owns playback. The phone sends commands through the command channel
// (wall-channel.js) and reads what the wall reports to /api/display/music.
let ytPlayer = null;
let ytReady = false;
let ytQueue = [];
let ytQueueIndex = -1;
let ytWasPlaying = false;
let ytProgressTimer = null;
let ytShuffle = false;
let ytRepeat = false;
let ytPending = null;
let ytMuted = false;
let ytVolume = 60;
let ytError = null;
let ytFailedIds = new Set();
const YT_THUMB = /^https:\/\/i\.ytimg\.com\//;

function isYTPlaying() {
    return !!(ytPlayer && ytReady && window.YT && ytPlayer.getPlayerState() === YT.PlayerState.PLAYING);
}

function pauseYTForInterruption() {
    if (isYTPlaying()) {
        ytWasPlaying = true;
        ytPlayer.pauseVideo();
    }
}

function resumeYTAfterInterruption() {
    if (ytWasPlaying && ytPlayer && ytReady) {
        ytWasPlaying = false;
        ytPlayer.playVideo();
    }
}

function onYouTubeIframeAPIReady() {
    if (ytPlayer || !Music.enabled()) return;
    ytPlayer = new YT.Player("yt-player", {
        height: "1", width: "1",
        playerVars: { autoplay: 1, controls: 0, playsinline: 1, origin: window.location.origin },
        events: {
            onReady: () => {
                ytReady = true;
                ytPlayer.setVolume(ytVolume);
                if (ytMuted) ytPlayer.mute();
                FD.setNotice("music", "");
                if (ytPending) { const item = ytPending; ytPending = null; Music.playItem(item); }
                Music.render();
                Music.report();
            },
            onStateChange: (e) => {
                if (e.data === YT.PlayerState.PLAYING) { ytError = null; startYTProgress(); }
                else if (e.data !== YT.PlayerState.BUFFERING) stopYTProgress();
                if (e.data === YT.PlayerState.ENDED) playNextInQueue();
                Music.render();
                Music.report();
            },
            onError: (e) => Music.handlePlaybackError(Number(e.data) || 0),
        },
    });
}

function startYTProgress() {
    stopYTProgress();
    let ticks = 0;
    ytProgressTimer = setInterval(() => {
        Music.renderProgress();
        if (++ticks % 10 === 0) Music.report();
    }, 500);
}

function stopYTProgress() {
    if (ytProgressTimer) { clearInterval(ytProgressTimer); ytProgressTimer = null; }
    Music.renderProgress();
}

function playNextInQueue() {
    if (!ytQueue.length) return;
    if (ytRepeat) { Music.playItem(ytQueue[ytQueueIndex]); return; }
    Music.step(1);
}

function playYTVideo(item) {
    Music.play(item);
}

function updateUpNext() {
    Music.render();
}

async function searchAndPlayMusic(query) {
    if (!Music.enabled()) { speakText("Music is turned off in settings."); return; }
    const data = await fetchJSON(`/api/youtube/search?q=${encodeURIComponent(query)}`);
    if (!data || !data.results || !data.results.length) {
        speakText("Sorry, I couldn't find that song.");
        return;
    }
    Music.play({ ...data.results[0], queue: data.results });
    speakText("Playing " + data.results[0].title);
}

function cleanTrack(t) {
    return {
        videoId: String(t.videoId || ""),
        title: String(t.title || "").slice(0, 200),
        channel: String(t.channel || "").slice(0, 100),
        thumbnail: YT_THUMB.test(t.thumbnail || "") ? t.thumbnail : "",
    };
}

function fmtTime(sec) {
    sec = Math.max(0, Math.floor(sec || 0));
    return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
}

function setIcon(button, icon) {
    const i = button.querySelector("i");
    if (i) i.className = `fas ${icon}`;
}

const Music = {
    enabled() { return !!(config.music && config.music.show); },

    init() {
        ytVolume = Number.isInteger(config.music.volume) ? config.music.volume : 60;
        const $ = (id) => document.getElementById(id);
        const stop = (fn) => (e) => { e.stopPropagation(); fn(); };
        const safely = (fn) => () => { try { fn(); } catch (e) { Music.flash(e.message); } };
        $("music-play-btn").addEventListener("click", stop(safely(() => Music.toggle())));
        $("music-next-btn").addEventListener("click", stop(safely(() => Music.next())));
        $("music-prev-btn").addEventListener("click", stop(safely(() => Music.prev())));
        $("music-mute-btn").addEventListener("click", stop(safely(() => Music.setMuted(null))));
        $("music-expand-btn").addEventListener("click", stop(() => FD.openMusicPanel()));
        const vol = $("music-volume");
        vol.value = ytVolume;
        vol.addEventListener("click", (e) => e.stopPropagation());
        vol.addEventListener("input", (e) => { e.stopPropagation(); Music.setVolume(parseInt(vol.value, 10)); });
        $("music-shuffle-btn").addEventListener("click", stop(() => { ytShuffle = !ytShuffle; Music.render(); Music.report(); }));
        $("music-repeat-btn").addEventListener("click", stop(() => { ytRepeat = !ytRepeat; Music.render(); Music.report(); }));
        Music.setupSearch();
        Music.applyVisibility();
        Music.render();
    },

    applyVisibility() {
        const on = Music.enabled();
        document.getElementById("music-widget").style.display = on ? "" : "none";
        document.getElementById("btn-music").style.display = on ? "" : "none";
        if (on) FD.ensureYouTube();
        else if (isYTPlaying()) ytPlayer.pauseVideo();
    },

    require() {
        if (!Music.enabled()) throw new Error("Music is turned off in Settings");
    },

    current() { return ytQueue[ytQueueIndex] || null; },

    handlePlaybackError(code) {
        stopYTProgress();
        const failed = Music.current();
        if (failed) ytFailedIds.add(failed.videoId);
        let nextIndex = -1;
        for (let offset = 1; offset <= ytQueue.length; offset++) {
            const candidate = (ytQueueIndex + offset) % ytQueue.length;
            if (!ytFailedIds.has(ytQueue[candidate].videoId)) { nextIndex = candidate; break; }
        }
        if (nextIndex >= 0) {
            ytQueueIndex = nextIndex;
            const next = ytQueue[nextIndex];
            ytError = `Skipping a video YouTube cannot play here (error ${code})…`;
            Music.render(); Music.report();
            setTimeout(() => {
                if (Music.current() && Music.current().videoId === next.videoId) Music.playItem(next);
            }, 500);
            return;
        }
        ytQueue = [];
        ytQueueIndex = -1;
        ytPending = null;
        ytError = `None of these results can be played here. Try another search (YouTube error ${code}).`;
        Music.render(); Music.report();
    },

    playItem(item) {
        if (!ytPlayer || !ytReady) {
            ytPending = item;
            FD.ensureYouTube();
            Music.render();
            Music.report();
            return;
        }
        ytError = null;
        ytPlayer.loadVideoById(item.videoId);
        Music.render();
        Music.report();
    },

    play(args) {
        Music.require();
        ytFailedIds = new Set();
        const first = cleanTrack(args);
        const queue = (Array.isArray(args.queue) && args.queue.length ? args.queue : [args]).map(cleanTrack);
        let idx = queue.findIndex((q) => q.videoId === first.videoId);
        if (idx < 0) { queue.unshift(first); idx = 0; }
        ytQueue = queue.slice(0, 25);
        ytQueueIndex = Math.min(idx, ytQueue.length - 1);
        Music.playItem(ytQueue[ytQueueIndex]);
        Music.renderQueue();
    },

    playIndex(index) {
        Music.require();
        if (!ytQueue[index]) throw new Error("There is no song at that position");
        ytQueueIndex = index;
        Music.playItem(ytQueue[index]);
        Music.renderQueue();
    },

    step(dir) {
        Music.require();
        if (!ytQueue.length) throw new Error("Nothing is queued");
        if (ytShuffle && dir > 0 && ytQueue.length > 1) {
            let n = Math.floor(Math.random() * ytQueue.length);
            if (n === ytQueueIndex) n = (n + 1) % ytQueue.length;
            ytQueueIndex = n;
        } else {
            ytQueueIndex = (ytQueueIndex + dir + ytQueue.length) % ytQueue.length;
        }
        Music.playItem(ytQueue[ytQueueIndex]);
        Music.renderQueue();
    },

    next() { Music.step(1); },

    prev() {
        Music.require();
        if (ytPlayer && ytReady && ytPlayer.getCurrentTime() > 5 && Music.current()) { ytPlayer.seekTo(0, true); return; }
        Music.step(-1);
    },

    toggle() {
        Music.require();
        if (!Music.current()) throw new Error("Nothing is playing");
        if (!ytPlayer || !ytReady) throw new Error("Music is still loading");
        if (isYTPlaying()) ytPlayer.pauseVideo(); else ytPlayer.playVideo();
    },

    pause() {
        Music.require();
        if (!ytPlayer || !ytReady) throw new Error("Music is still loading");
        ytPlayer.pauseVideo();
    },

    resume() {
        Music.require();
        if (!ytPlayer || !ytReady || !Music.current()) throw new Error("Nothing is playing");
        ytPlayer.playVideo();
    },

    setMuted(muted) {
        Music.require();
        ytMuted = muted === null || muted === undefined ? !ytMuted : !!muted;
        if (ytPlayer && ytReady) { if (ytMuted) ytPlayer.mute(); else ytPlayer.unMute(); }
        Music.render();
        Music.report();
    },

    setVolume(level) {
        Music.require();
        ytVolume = Math.max(0, Math.min(100, Math.round(Number(level) || 0)));
        if (ytPlayer && ytReady) {
            ytPlayer.setVolume(ytVolume);
            if (ytMuted && ytVolume > 0) { ytMuted = false; ytPlayer.unMute(); }
        }
        Music.render();
        Music.report();
    },

    state() {
        const ready = !!(ytPlayer && ytReady);
        return {
            ready, playing: isYTPlaying(), muted: ytMuted, volume: ytVolume,
            index: Music.current() ? ytQueueIndex : -1,
            position: ready ? Math.min(86400, Math.max(0, ytPlayer.getCurrentTime() || 0)) : 0,
            duration: ready ? Math.min(86400, Math.max(0, ytPlayer.getDuration() || 0)) : 0,
            current: Music.current(), queue: ytQueue, shuffle: ytShuffle, repeat: ytRepeat,
            error: ytError || (ytPending ? "Loading the music player…" : null),
        };
    },

    _reportTimer: null,
    report() {
        clearTimeout(Music._reportTimer);
        Music._reportTimer = setTimeout(() => {
            fetch("/api/display/music", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(Music.state()) })
                .catch(() => { /* the phone shows the last report until the backend is back */ });
        }, 150);
    },

    flash(message) {
        const el = document.getElementById("music-artist-display");
        if (!el) return;
        const keep = el.textContent;
        el.textContent = message;
        setTimeout(() => { if (el.textContent === message) el.textContent = keep; Music.render(); }, 4000);
    },

    render() {
        const cur = Music.current();
        const $ = (id) => document.getElementById(id);
        $("music-title-display").textContent = cur ? (cur.title || "Playing") : "Nothing playing";
        $("music-artist-display").textContent = ytError || (cur ? (cur.channel || "YouTube Music") : "Search from your phone or here");
        const art = $("music-art-display");
        const thumb = cur && cur.thumbnail;
        const img = art.querySelector("img");
        if (thumb) {
            if (!img || img.getAttribute("src") !== thumb) {
                const el = document.createElement("img");
                el.alt = "";
                el.src = thumb;
                art.replaceChildren(el);
            }
        } else if (img || !art.querySelector("i")) {
            art.innerHTML = '<i class="fas fa-music"></i>';
        }
        const playing = isYTPlaying();
        const play = $("music-play-btn");
        setIcon(play, playing ? "fa-pause" : "fa-play");
        play.setAttribute("aria-label", playing ? "Pause" : "Play");
        const mute = $("music-mute-btn");
        setIcon(mute, ytMuted ? "fa-volume-xmark" : "fa-volume-high");
        mute.setAttribute("aria-pressed", String(ytMuted));
        mute.setAttribute("aria-label", ytMuted ? "Unmute music" : "Mute music");
        const vol = $("music-volume");
        if (document.activeElement !== vol) vol.value = ytVolume;
        $("music-shuffle-btn").setAttribute("aria-pressed", String(ytShuffle));
        $("music-repeat-btn").setAttribute("aria-pressed", String(ytRepeat));
        const upNext = $("music-up-next");
        const next = !ytShuffle && ytQueue.length > 1 ? ytQueue[(ytQueueIndex + 1) % ytQueue.length] : null;
        if (next) {
            const label = document.createElement("span");
            label.className = "up-next-label";
            label.textContent = "Up next";
            const title = document.createElement("span");
            title.className = "up-next-title";
            title.textContent = next.title;
            upNext.replaceChildren(label, title);
            upNext.style.display = "flex";
        } else {
            upNext.style.display = "none";
        }
        Music.renderProgress();
        Music.renderQueue();
    },

    renderProgress() {
        const bar = document.getElementById("music-progress-bar");
        const time = document.getElementById("music-time-display");
        if (!ytPlayer || !ytReady || !Music.current()) { bar.style.width = "0%"; time.textContent = ""; return; }
        const dur = ytPlayer.getDuration() || 0;
        const cur = ytPlayer.getCurrentTime() || 0;
        bar.style.width = dur > 0 ? `${Math.min(100, (cur / dur) * 100)}%` : "0%";
        time.textContent = dur > 0 ? `${fmtTime(cur)} / ${fmtTime(dur)}` : "";
    },

    trackButton(item, onClick, extraClass) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = extraClass;
        const art = document.createElement("span");
        art.className = "music-result-art";
        if (item.thumbnail) { const img = document.createElement("img"); img.alt = ""; img.src = item.thumbnail; art.append(img); }
        else art.innerHTML = '<i class="fas fa-music"></i>';
        const info = document.createElement("span");
        info.className = "music-result-info";
        const t = document.createElement("span");
        t.className = "music-result-title";
        t.style.display = "block";
        t.textContent = item.title;
        const c = document.createElement("span");
        c.className = "music-result-artist";
        c.style.display = "block";
        c.textContent = item.channel;
        info.append(t, c);
        const icon = document.createElement("i");
        icon.className = "fas fa-play";
        b.append(art, info, icon);
        b.addEventListener("click", (e) => { e.stopPropagation(); try { onClick(); } catch (err) { Music.flash(err.message); } });
        return b;
    },

    renderQueue() {
        const list = document.getElementById("music-queue");
        if (!list) return;
        if (!ytQueue.length) {
            const empty = document.createElement("div");
            empty.className = "music-status";
            empty.textContent = "Nothing queued yet. Search above or from your phone.";
            list.replaceChildren(empty);
            return;
        }
        list.replaceChildren(...ytQueue.map((item, i) => {
            const b = Music.trackButton(item, () => Music.playIndex(i), `music-queue-item${i === ytQueueIndex ? " current" : ""}`);
            b.dataset.index = String(i);
            return b;
        }));
    },

    setupSearch() {
        const input = document.getElementById("music-search-input");
        const results = document.getElementById("music-search-results");
        const status = document.getElementById("music-search-status");
        const history = document.getElementById("music-search-history");
        let timer = null;
        let seq = 0;

        const loadHistory = async () => {
            let queries = [];
            try { queries = (await fetch("/api/youtube/history", { cache: "no-store" }).then((r) => r.json())).queries || []; }
            catch (e) { /* history is optional while offline */ }
            const buttons = queries.map((query) => {
                const b = document.createElement("button");
                b.type = "button"; b.className = "music-history-query"; b.textContent = query;
                b.addEventListener("click", () => { input.value = query; run(); });
                return b;
            });
            if (queries.length) {
                const clear = document.createElement("button");
                clear.type = "button"; clear.className = "music-history-clear"; clear.textContent = "Clear";
                clear.addEventListener("click", async () => {
                    await fetch("/api/youtube/history", { method: "DELETE", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => {});
                    loadHistory();
                });
                buttons.push(clear);
            }
            history.replaceChildren(...buttons);
            history.hidden = !buttons.length;
        };
        const remember = async (query) => {
            await fetch("/api/youtube/history", { method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ query }) }).catch(() => {});
            loadHistory();
        };
        const run = async () => {
            const q = input.value.trim();
            if (q.length < 2) { results.replaceChildren(); status.textContent = ""; return; }
            const mine = ++seq;
            status.textContent = "Searching…";
            let data = null;
            try {
                const r = await fetch(`/api/youtube/search?q=${encodeURIComponent(q)}`, { cache: "no-store" });
                data = await r.json();
            } catch (e) { data = { results: [], error: "Search is unavailable while offline" }; }
            if (mine !== seq) return;
            const items = (data.results || []).map(cleanTrack);
            status.textContent = data.error || (items.length ? "" : "No results");
            results.replaceChildren(...items.map((item) => Music.trackButton(item, () => {
                remember(q);
                Music.play({ ...item, queue: items });
                if (FD.closeKeyboard) FD.closeKeyboard();
            }, "music-result-item")));
        };
        Music.refreshHistory = loadHistory;
        loadHistory();
        input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(run, 450); });
        input.addEventListener("keydown", (e) => { if (e.key === "Enter") { clearTimeout(timer); run(); } });
        document.getElementById("music-search-clear").addEventListener("click", (e) => {
            e.stopPropagation();
            input.value = "";
            results.replaceChildren();
            status.textContent = "";
        });
    },
};
window.Music = Music;

// ==================== VOICE COMMANDS (GEMINI) ====================
let voiceRecognition = null;
let voiceWarmTimer = null;
let voiceActive = false;

function speakText(text) {
    if (!text) return;
    const u = new SpeechSynthesisUtterance(text);
    u.rate = 1.0; u.pitch = 1.0;
    u.onend = () => { startWarmListening(); };
    window.speechSynthesis.speak(u);
}

function startVoiceCommand() {
    if (voiceActive) { stopVoiceCommand(); return; }
    if (!("webkitSpeechRecognition" in window) && !("SpeechRecognition" in window)) return;

    voiceActive = true;
    const voiceEl = document.getElementById("voice-overlay");
    voiceEl.style.display = "flex";
    voiceEl.classList.add("voice-visible");
    document.getElementById("voice-history").innerHTML = "";
    document.getElementById("btn-mic").classList.add("active");
    fetch("/api/voice/reset", { method: "POST" });

    // Pause YouTube and mute slideshow videos during conversation
    pauseYTForInterruption();
    document.querySelectorAll("video").forEach(v => v.muted = true);

    startListening();
}

function stopVoiceCommand() {
    voiceActive = false;
    clearTimeout(voiceWarmTimer);
    if (voiceRecognition) { try { voiceRecognition.abort(); } catch {} }
    const voiceEl = document.getElementById("voice-overlay");
    voiceEl.classList.remove("voice-visible");
    setTimeout(() => { voiceEl.style.display = "none"; }, 400);
    document.getElementById("btn-mic").classList.remove("active");
    document.getElementById("voice-ring-progress").style.strokeDashoffset = "0";

    // Resume YouTube and restore video mute state
    resumeYTAfterInterruption();
    document.querySelectorAll("video").forEach(v => v.muted = config.slideshow.muteVideo !== false);
}

function startListening() {
    if (!voiceActive) return;
    clearTimeout(voiceWarmTimer);
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    voiceRecognition = new SR();
    voiceRecognition.continuous = false;
    voiceRecognition.interimResults = false;
    voiceRecognition.lang = "en-US";

    document.getElementById("voice-mic").className = "voice-mic listening";
    document.getElementById("voice-status").textContent = "Listening...";
    document.getElementById("voice-transcript").textContent = "";
    document.getElementById("voice-ring-progress").style.strokeDashoffset = "0";

    voiceRecognition.onresult = async (event) => {
        const transcript = event.results[0][0].transcript.trim();
        addVoiceBubble(transcript, "user");
        document.getElementById("voice-transcript").textContent = `"${transcript}"`;
        document.getElementById("voice-mic").className = "voice-mic thinking";
        document.getElementById("voice-status").textContent = "Thinking...";

        // Send to Gemini
        try {
            const resp = await fetch("/api/voice", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ text: transcript })
            });
            const result = await resp.json();

            if (result.error && !result.speech) {
                document.getElementById("voice-status").textContent = result.error;
                startWarmListening();
                return;
            }

            // Show response
            document.getElementById("voice-mic").className = "voice-mic speaking";
            document.getElementById("voice-status").textContent = result.action !== "none" ? `Action: ${result.action}` : "Speaking...";
            document.getElementById("voice-transcript").style.color = "rgba(255,255,255,0.7)";
            document.getElementById("voice-transcript").textContent = result.speech || "";
            addVoiceBubble(result.speech || "Done.", "ai");

            // Execute action
            executeVoiceAction(result);

            // Speak response
            if (result.speech) speakText(result.speech);
            else startWarmListening();

        } catch (e) {
            document.getElementById("voice-status").textContent = "Error connecting to AI";
            startWarmListening();
        }
    };

    voiceRecognition.onerror = () => { startWarmListening(); };
    voiceRecognition.onend = () => { /* handled by warm listening */ };
    voiceRecognition.start();
}

function startWarmListening() {
    if (!voiceActive) return;
    document.getElementById("voice-mic").className = "voice-mic warm";
    document.getElementById("voice-status").textContent = `Listening... (${config.voice?.warmTimeout || 15}s)`;
    document.getElementById("voice-transcript").textContent = "";

    // Start countdown ring
    const ring = document.getElementById("voice-ring-progress");
    ring.style.transition = "none";
    ring.style.strokeDashoffset = "0";
    ring.offsetHeight;
    ring.style.transition = `stroke-dashoffset ${config.voice?.warmTimeout || 15}s linear`;
    ring.style.strokeDashoffset = "421";
    ring.style.stroke = "rgba(251,188,4,0.4)";

    clearTimeout(voiceWarmTimer);
    voiceWarmTimer = setTimeout(() => {
        if (voiceActive) stopVoiceCommand();
    }, (config.voice?.warmTimeout || 15) * 1000);

    // Start listening again
    setTimeout(() => { if (voiceActive) startListening(); }, 500);
}

function addVoiceBubble(text, type) {
    const h = document.getElementById("voice-history");
    const b = document.createElement("div");
    b.className = `vbubble ${type}`;
    b.textContent = text;
    h.appendChild(b);
    h.scrollTop = h.scrollHeight;
}

function executeVoiceAction(result) {
    const action = result.action;
    if (!action || action === "none") return;

    switch (action) {
        case "play_music":
            if (result.query) searchAndPlayMusic(result.query);
            break;
        case "pause_music":
            try { Music.pause(); } catch (e) { /* nothing playing */ }
            break;
        case "resume_music":
            try { Music.resume(); } catch (e) { /* nothing playing */ }
            break;
        case "next_song":
            try { Music.next(); } catch (e) { /* nothing queued */ }
            break;
        case "volume_up":
            try { Music.setVolume(ytVolume + 20); } catch (e) { /* music off */ }
            break;
        case "volume_down":
            try { Music.setVolume(ytVolume - 20); } catch (e) { /* music off */ }
            break;
        case "show_calendar":
            document.getElementById("btn-calendar").click();
            if (result.view) setTimeout(() => { const btn = document.querySelector(`[data-view="${result.view}"]`); if (btn) btn.click(); }, 300);
            break;
        case "show_weather":
            document.getElementById("weather-widget").style.display = "";
            if (result.view) { const btn = document.querySelector(`[data-wview="${result.view}"]`); if (btn) btn.click(); }
            break;
        case "add_note":
            if (result.text) {
                fetch("/api/notes", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: result.text, author: "Voice", color: "#fbbc04" }) })
                    .then(() => loadNotes())
                    .then(() => { if (result.pin) { const pins = document.querySelectorAll(".note-pin"); if (pins[0]) pins[0].click(); } });
            }
            break;
        case "pin_note":
            const pins = document.querySelectorAll(".note-pin");
            if (pins.length > 0) pins[0].click();
            break;
        case "hide_note":
            document.getElementById("pinned-note").style.display = "none";
            break;
        case "show_notes":
            document.getElementById("btn-notes").click();
            break;
        case "next_photo":
            nextSlide(); clearInterval(slideshowTimer); startSlideshow();
            break;
        case "prev_photo":
            prevSlide(); clearInterval(slideshowTimer); startSlideshow();
            break;
        case "pause_slideshow":
            slideshowPaused = true;
            clearInterval(slideshowTimer);
            document.querySelector("#pb-playpause i").className = "fas fa-play";
            document.querySelectorAll("video").forEach(v => v.pause());
            break;
        case "resume_slideshow":
            slideshowPaused = false;
            document.querySelector("#pb-playpause i").className = "fas fa-pause";
            document.querySelectorAll("video").forEach(v => v.play());
            startSlideshow();
            break;
        case "set_volume":
            if (result.level !== undefined) {
                fetch("/api/volume", { method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify({volume: result.level}) });
                const slider = document.getElementById("pb-volume-slider");
                if (slider) slider.value = result.level;
            }
            break;
        case "close_panels":
            document.querySelectorAll(".panel-visible").forEach(p => p.classList.remove("panel-visible", "panel-fullscreen"));
            break;
        case "mute":
            fetch("/api/volume/mute", { method: "POST" });
            document.getElementById("pb-mute").querySelector("i").className = "fas fa-volume-mute";
            document.getElementById("pb-mute").classList.add("muted");
            break;
        case "unmute":
            fetch("/api/volume/mute", { method: "POST" });
            document.getElementById("pb-mute").querySelector("i").className = "fas fa-volume-up";
            document.getElementById("pb-mute").classList.remove("muted");
            break;
    }
}

// ==================== START ====================
document.addEventListener("DOMContentLoaded", () => { init(); });
