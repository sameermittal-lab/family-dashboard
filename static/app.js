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
    config = await FD.bootstrapConfig();
    FD.setNotice("boot", FD.degradedStart ? "Showing saved settings while the dashboard service restarts" : "");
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
    applyOverlayTheme();
    applyPhotoEffects();
    if (config.music.show) {
        document.getElementById("music-widget").style.display = "";
        FD.ensureYouTube();
    }
    document.getElementById("btn-mic").style.display = config.voice && config.voice.enabled ? "" : "none";
    FD.started = true;
    setInterval(checkNetwork, 30000);
    setInterval(loadCalendar, 300000);
    setInterval(loadNotes, 120000);
    setInterval(loadWeather, 600000);
    setInterval(loadCommute, 300000);
    setInterval(loadNews, (config.news.refreshInterval || 15) * 60000);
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
    if (data.scanning && !data.photos.length) {
        FD.setNotice("photos", `Scanning photos… ${data.scanProgress || 0} of ${data.scanTotal || "?"}`);
        setTimeout(loadPhotos, 3000);
        return;
    }
    FD.setNotice("photos", data.error ? "Photo folder is offline. Showing saved photos." : "");
    const wasEmpty = photos.length === 0;
    photos = data.photos.filter(p => !FD.badPhotos.has(p.id));
    if (config.slideshow.shuffle) shuffleArray(photos);
    if (wasEmpty && photos.length && FD.started) { currentIndex = 0; startSlideshow(); }
    if (data.scanning) setTimeout(loadPhotos, 5000);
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
const WMO_CODES = {0:"☀️",1:"🌤️",2:"⛅",3:"☁️",45:"🌫️",48:"🌫️",51:"🌦️",53:"🌧️",55:"🌧️",61:"🌧️",63:"🌧️",65:"🌧️",71:"🌨️",73:"🌨️",75:"🌨️",77:"🌨️",80:"🌦️",81:"🌧️",82:"🌧️",85:"🌨️",86:"🌨️",95:"⛈️",96:"⛈️",99:"⛈️"};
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
    const icon = WMO_CODES[code] || "🌡️";
    const desc = WMO_DESC[code] || "Unknown";
    const temp = Math.round(cw.temperature || 0);
    const wind = Math.round(cw.windspeed || 0);

    const hourly = data.hourly || {};
    const daily = data.daily || {};
    const nowHour = new Date().getHours();

    let hourlyHTML = "";
    for (let i = 0; i < 8; i++) {
        const idx = nowHour + i;
        if (idx >= (hourly.time || []).length) break;
        const t = Math.round(hourly.temperature_2m[idx]);
        const c = WMO_CODES[hourly.weathercode[idx]] || "🌡️";
        const precip = Number(hourly.precipitation_probability ? hourly.precipitation_probability[idx] : 0) || 0;
        const label = i === 0 ? "Now" : `${(idx % 24) > 12 ? (idx%24)-12 : (idx%24)||12}${idx%24>=12?"p":"a"}`;
        const precipHTML = precip > 20 ? `<span class="wf-precip">${precip}%</span>` : "";
        hourlyHTML += `<div class="weather-forecast-item${i===0?" now":""}"><span class="wf-time">${label}</span><span class="wf-icon">${c}</span><span class="wf-temp">${t}${sym}</span>${precipHTML}</div>`;
    }

    let dailyHTML = "";
    let daily3HTML = "";
    const dayNames = ["Sun","Mon","Tue","Wed","Thu","Fri","Sat"];
    for (let i = 0; i < Math.min(7, (daily.time || []).length); i++) {
        const hi = Math.round(daily.temperature_2m_max[i]);
        const lo = Math.round(daily.temperature_2m_min[i]);
        const c = WMO_CODES[daily.weathercode[i]] || "🌡️";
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
            <div class="weather-current-details">Humidity ${humidity}% · Wind ${wind}mph</div></div>
        </div>
        <div id="weather-hourly" class="weather-forecast">${hourlyHTML}</div>
        <div id="weather-daily" class="weather-forecast" style="display:none;">${daily3HTML}</div>
        <div id="weather-weekly" class="weather-forecast" style="display:none;">${dailyHTML}</div>
    `;
}

function applyPhotoEffects() {
    const fx = config.effects || FX_DEFAULTS;
    const blur = fx.blur || 60;
    const brightness = (fx.brightness || 30) / 100;
    const saturation = (fx.saturation || 130) / 100;
    const fade = fx.fade !== false;
    const fadeInt = fx.fadeIntensity || 85;
    const seam = fx.seam || 60;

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
        ".weather-temp-big": 56, ".weather-icon-big": 44, ".weather-condition": 20,
        ".weather-current-details": 16, ".weather-location": 16, ".wf-time": 15,
        ".wf-icon": 24, ".wf-temp": 18, ".wf-temp-range": 15, ".wf-precip": 13,
        ".weather-view-btn": 14
    };
    for (const [sel, base] of Object.entries(sizes)) {
        w.querySelectorAll(sel).forEach(el => el.style.fontSize = `${Math.round(base * scale)}px`);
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
async function loadNews(force) {
    if (!config.news.show) {
        document.getElementById("news-ticker").style.display = "none";
        document.getElementById("news-cards").style.display = "none";
        return;
    }
    const url = force ? "/api/news?force=true" : "/api/news";
    const data = await fetchJSON(url);
    if (!data || !data.articles || !data.articles.length) return;

    // Ticker
    const tickerEl = document.getElementById("ticker-content");
    let tickerHTML = "";
    data.articles.forEach(a => {
        tickerHTML += `<span class="ticker-item"><span class="ticker-source">${escapeHTML(a.source)}</span> ${escapeHTML(a.title)}</span><span class="ticker-sep">•</span>`;
    });
    tickerEl.innerHTML = tickerHTML + tickerHTML; // duplicate for seamless loop

    // Cards
    const cardsEl = document.getElementById("news-cards");
    let cardsHTML = "";
    data.articles.slice(0, 5).forEach(a => {
        cardsHTML += `<div class="news-card"><span class="news-card-source">${escapeHTML(a.source)}</span><span class="news-card-title">${escapeHTML(a.title)}</span></div>`;
    });
    cardsEl.innerHTML = cardsHTML;

    if (config.news.style === "ticker") {
        document.getElementById("news-ticker").style.display = "flex";
        document.getElementById("news-cards").style.display = "none";
    } else {
        document.getElementById("news-ticker").style.display = "none";
        document.getElementById("news-cards").style.display = "flex";
    }
    // Apply font sizes after content is loaded
    applyNewsTickerStyle();
}

function applyNewsTickerStyle() {
    const ticker = document.getElementById("news-ticker");
    if (!ticker) return;
    const nfs = config.news.fontSize || 14;
    const nfont = config.news.font || "Outfit";
    ticker.style.height = `${config.news.height || 42}px`;
    ticker.style.fontFamily = `'${nfont}', sans-serif`;
    ticker.querySelectorAll(".ticker-item").forEach(i => i.style.fontSize = `${nfs}px`);
    ticker.querySelectorAll(".ticker-source").forEach(i => i.style.fontSize = `${Math.max(nfs - 3, 8)}px`);
    const label = ticker.querySelector(".ticker-label");
    if (label) label.style.fontSize = `${Math.max(nfs - 3, 8)}px`;
    // Apply scroll speed proportional to content width
    // Speed setting is now px/sec directly from the slider
    const pxPerSec = parseInt(config.news.speed) || 150;
    const content = ticker.querySelector(".ticker-content");
    if (content) {
        // Content is duplicated, so half the scrollWidth is one full set
        const halfWidth = content.scrollWidth / 2;
        const duration = Math.max(halfWidth / pxPerSec, 10);
        content.style.animationDuration = `${duration}s`;
    }
}

// ==================== STOCKS ====================
async function loadStocks(force) {
    if (!config.stocks || !config.stocks.show) {
        document.getElementById("stock-ticker").style.display = "none";
        return;
    }
    const url = force ? "/api/stocks?force=true" : "/api/stocks";
    const data = await fetchJSON(url);
    if (!data || !data.articles || !data.articles.length) {
        document.getElementById("stock-ticker").style.display = "none";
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
    st.querySelectorAll(".ticker-item").forEach(i => i.style.fontSize = `${sfs}px`);
    st.querySelectorAll(".ticker-source").forEach(i => i.style.fontSize = `${Math.max(sfs - 2, 8)}px`);
    const label = st.querySelector(".ticker-label");
    if (label) label.style.fontSize = `${Math.max(sfs - 2, 8)}px`;
    // Scale animation duration to content width
    const content = st.querySelector(".ticker-content");
    if (content) {
        const halfWidth = content.scrollWidth / 2;
        const duration = Math.max(halfWidth / 150, 10);
        content.style.animationDuration = `${duration}s`;
    }
    // Position news ticker below stock ticker
    const newsTicker = document.getElementById("news-ticker");
    if (newsTicker && st.style.display !== "none") {
        newsTicker.style.bottom = "0";
        st.style.bottom = `${newsTicker.offsetHeight || 42}px`;
    }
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
    if (!notes || notes.length === 0) {
        el.style.display = "none";
        return;
    }
    let html = "";
    notes.forEach(n => {
        html += `<div class="pinned-note-item" style="margin-bottom:8px;padding-bottom:8px;border-bottom:1px solid rgba(255,255,255,0.08);">
            <div class="pinned-note-text">${escapeHTML(n.text)}</div>
            <div class="pinned-note-meta">${escapeHTML(n.author)} · ${getTimeAgo(n.timestamp)}</div>
        </div>`;
    });
    el.querySelector(".pinned-note-icon").innerHTML = `<i class="fas fa-thumbtack"></i> <span class="pinned-count">${notes.length}</span>`;
    // Replace the single text/meta with the multi-note container
    let container = el.querySelector(".pinned-notes-container");
    if (!container) {
        container = document.createElement("div");
        container.className = "pinned-notes-container";
        container.style.cssText = "max-height:300px;overflow-y:auto;";
        // Remove old single-note elements
        const oldText = el.querySelector(".pinned-note-text");
        const oldMeta = el.querySelector(".pinned-note-meta");
        if (oldText) oldText.style.display = "none";
        if (oldMeta) oldMeta.style.display = "none";
        el.appendChild(container);
    }
    container.innerHTML = html;
    applyNoteOverlayStyle();
    el.style.display = "block";
}

function applyNoteOverlayStyle() {
    const el = document.getElementById("pinned-note");
    const textEl = el.querySelector(".pinned-note-text");
    textEl.style.fontFamily = `'${config.notes.overlayFont}', sans-serif`;
    textEl.style.fontSize = `${config.notes.overlayFontSize}px`;
    textEl.style.color = config.notes.overlayColor;
    textEl.style.fontWeight = config.notes.overlayWeight || "500";
    textEl.style.fontStyle = config.notes.overlayItalic ? "italic" : "normal";
    el.style.maxWidth = `${config.notes.overlayWidth}px`;
    const alpha = (config.notes.overlayOpacity / 100) * 0.7;
    el.style.background = `rgba(0,0,0,${alpha})`;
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
async function loadCalendar() {
    if (!config.calendar.connected) return;
    const data = await fetchJSON("/api/calendar");
    if (!data || !data.events || !data.events.length) {
        document.getElementById("agenda-events").innerHTML = '<p style="opacity:0.4;text-align:center;padding:40px;">No upcoming events</p>';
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
    // Apply agenda font size after events are rendered
    applyConfig();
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
                <div class="commute-icon"><i class="fas fa-car"></i></div>
                <div class="commute-info"><div class="commute-name">${escapeHTML(c.label || key)}</div><div class="commute-route">via ${escapeHTML(d.summary || "")}${d.stale ? " · last known" : ""}</div></div>
                <div class="commute-eta"><div class="commute-time">${escapeHTML(d.duration)}</div><div class="commute-traffic traffic-${traffic}"><i class="fas fa-circle"></i> ${trafficLabel}</div></div>
            </div>`);
        }
    });
    if (items.length) {
        document.getElementById("commute-widget").innerHTML = items.join('<div class="commute-divider"></div>');
        document.getElementById("commute-widget").style.display = "";
    } else {
        document.getElementById("commute-widget").style.display = "none";
    }
}

// ==================== NETWORK STATUS ====================
async function checkNetwork() {
    const data = await fetchJSON("/api/status");
    const el = document.getElementById("network-status");
    if (!data || !data.internet || !data.nas) {
        el.className = "network-error";
    } else {
        el.className = "network-ok";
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
    // Slowly shift all overlay positions by a few pixels every 5 minutes
    burnInInterval = setInterval(() => {
        const offset = Math.floor(Math.random() * 10) - 5; // -5 to +5 px
        const offsetY = Math.floor(Math.random() * 10) - 5;
        document.querySelectorAll("#clock-overlay, #weather-widget, #commute-widget, #music-widget, #pinned-note, #news-ticker, #stock-ticker, #playback-bar").forEach(el => {
            const currentTop = parseInt(el.style.top) || 0;
            const currentLeft = parseInt(el.style.left) || 0;
            if (el.style.top && el.style.top !== "auto") el.style.marginTop = `${offset}px`;
            if (el.style.left && el.style.left !== "auto") el.style.marginLeft = `${offsetY}px`;
            if (el.style.bottom && el.style.bottom !== "auto") el.style.marginBottom = `${offset}px`;
            if (el.style.right && el.style.right !== "auto") el.style.marginRight = `${offsetY}px`;
        });
    }, 300000); // Every 5 minutes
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

function setupScreenSchedule() {
    function checkSchedule() {
        const on = screenShouldBeOn(new Date());
        if (on === FD.screenOn) return;
        FD.screenOn = on;
        document.getElementById("slideshow-container").style.display = on ? "" : "none";
        document.body.style.background = "#000";
        FD.setScreenAwake(on);
        if (config.display.screenSchedule === "custom") {
            fetch(`/api/actions/${on ? "screen_on" : "screen_off"}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => {});
        }
    }
    checkSchedule();
    scheduleInterval = setInterval(checkSchedule, 30000);
}

// ==================== OVERLAY THEME ====================
function applyOverlayTheme() {
    const theme = config.display.overlayTheme || "auto";
    const container = document.getElementById("slideshow-container");
    // Remove existing theme classes
    container.classList.remove("theme-light", "theme-dark");
    if (theme === "light") {
        container.classList.add("theme-light");
    } else if (theme === "dark") {
        container.classList.add("theme-dark");
    }
    // "auto" = default styling, no class added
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
    const bar = document.getElementById("playback-bar");
    if (!bar) return;
    const bottomOff = getBottomOffset() + 8;
    bar.style.bottom = `${bottomOff}px`;
}

// ==================== PANELS ====================
function setupPanels() {
    const cal = document.getElementById("calendar-panel");
    const notes = document.getElementById("notes-panel");

    const closeAll = () => {
        cal.classList.remove("panel-visible", "panel-fullscreen");
        notes.classList.remove("panel-visible");
        FD.closeSettings();
    };

    document.getElementById("btn-calendar").addEventListener("click", e => { e.stopPropagation(); closeAll(); cal.classList.toggle("panel-visible"); });
    document.getElementById("btn-settings").addEventListener("click", e => { e.stopPropagation(); closeAll(); FD.openSettings(); });
    document.getElementById("btn-notes").addEventListener("click", e => { e.stopPropagation(); closeAll(); notes.classList.toggle("panel-visible"); });
    document.getElementById("btn-close-calendar").addEventListener("click", closeAll);
    document.getElementById("btn-close-notes").addEventListener("click", () => notes.classList.remove("panel-visible"));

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
            document.getElementById("vkb-overlay").style.display = "block";
        }
    }

    [cal, notes].forEach(p => p.addEventListener("click", e => e.stopPropagation()));

    document.getElementById("slideshow-container").addEventListener("click", e => {
        if (e.target.closest("#fab-container,#weather-widget,#commute-widget,#music-widget,#pinned-note")) return;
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
    // Clock
    const clockEl = document.getElementById("clock-overlay");
    clockEl.style.fontFamily = `'${config.clock.fontFamily}', sans-serif`;
    document.getElementById("clock-time").style.fontSize = `${config.clock.fontSize}px`;
    document.getElementById("clock-time").style.fontWeight = config.clock.fontWeight;
    clockEl.style.color = config.clock.color;
    clockEl.style.fontStyle = config.clock.italic ? "italic" : "normal";
    document.getElementById("clock-date").style.fontSize = `${config.clock.dateFontSize}px`;
    applyPosition(clockEl, config.clock.position);

    // Weather
    const weatherEl = document.getElementById("weather-widget");
    applyPosition(weatherEl, config.weather.position);
    const wAlpha = (config.weather.opacity / 100) * 0.7;
    weatherEl.style.background = `rgba(0,0,0,${wAlpha})`;
    const wScale = config.weather.scale || 100;
    const wFontScale = config.weather.fontScale || 100;
    // Widget scale via transform
    weatherEl.style.transform = wScale !== 100 ? `scale(${wScale / 100})` : "";
    weatherEl.style.transformOrigin = (config.weather.position || "bl").includes("r") ? "bottom right" : "bottom left";
    // Font scale — only affects text, not box size
    weatherEl.style.zoom = "";
    weatherEl.style.fontSize = "";
    applyWeatherFontScale();

    // Commute position
    const commuteEl = document.getElementById("commute-widget");
    if (commuteEl) applyPosition(commuteEl, config.commute.position || "tr");

    // Music position — offset from FABs if bottom-right
    const musicEl = document.getElementById("music-widget");
    if (musicEl) {
        const musicPos = config.music.position || "br";
        applyPosition(musicEl, musicPos);
        if (musicPos === "br") {
            musicEl.style.right = "100px"; // Offset from FABs
        }
    }

    // Pinned note position
    const pinnedEl = document.getElementById("pinned-note");
    if (pinnedEl) applyPosition(pinnedEl, config.notes.overlayPosition || "cr");

    // Progress bar
    document.getElementById("progress-bar-container").style.display = config.display.showProgressBar ? "" : "none";
    document.getElementById("photo-info").style.display = config.display.showPhotoInfo ? "" : "none";

    // News ticker size
    applyNewsTickerStyle();
    // Reposition playback bar
    updatePlaybackBarPosition();
    // Apply overlay theme
    applyOverlayTheme();

    // Stock ticker position (above news)
    const stockEl = document.getElementById("stock-ticker");
    const newsEl = document.getElementById("news-ticker");
    if (stockEl && newsEl) {
        const newsH = newsEl.style.display !== "none" ? (config.news.height || 42) : 0;
        stockEl.style.bottom = `${newsH}px`;
    }

    // Calendar zoom
    const calZoom = config.calendar.zoom || 100;
    document.querySelectorAll("#cal-embed-week, #cal-embed-month").forEach(iframe => {
        if (iframe) iframe.style.transform = calZoom !== 100 ? `scale(${calZoom / 100})` : "";
        if (iframe) iframe.style.transformOrigin = "top left";
        if (iframe && calZoom !== 100) { iframe.style.width = `${10000 / calZoom}%`; iframe.style.height = `${10000 / calZoom}%`; }
    });
    // Agenda font size — apply to all child elements
    const agendaEl = document.getElementById("agenda-events");
    if (agendaEl) {
        const afs = config.calendar.agendaFontSize || 14;
        agendaEl.style.fontSize = `${afs}px`;
        agendaEl.querySelectorAll(".event-title").forEach(e => e.style.fontSize = `${afs}px`);
        agendaEl.querySelectorAll(".event-time").forEach(e => e.style.fontSize = `${Math.max(afs - 3, 8)}px`);
        agendaEl.querySelectorAll(".event-location").forEach(e => e.style.fontSize = `${Math.max(afs - 2, 8)}px`);
        agendaEl.querySelectorAll(".events-section h3").forEach(e => e.style.fontSize = `${Math.max(afs - 2, 10)}px`);
    }
}

function getBottomOffset() {
    // Calculate bottom offset based on visible ticker heights
    let offset = 8;
    const newsTicker = document.getElementById("news-ticker");
    const stockTicker = document.getElementById("stock-ticker");
    if (newsTicker && newsTicker.style.display !== "none") offset += newsTicker.offsetHeight || 42;
    if (stockTicker && stockTicker.style.display !== "none") offset += stockTicker.offsetHeight || 36;
    return offset;
}

function applyPosition(el, pos) {
    // Reset all position properties explicitly to auto
    el.style.top = "auto";
    el.style.bottom = "auto";
    el.style.left = "auto";
    el.style.right = "auto";
    el.style.transform = "none";
    const bottomOff = getBottomOffset() + "px";
    switch (pos) {
        case "tl": el.style.top = "30px"; el.style.left = "36px"; break;
        case "tc": el.style.top = "30px"; el.style.left = "50%"; el.style.transform = "translateX(-50%)"; break;
        case "tr": el.style.top = "30px"; el.style.right = "36px"; break;
        case "bl": el.style.bottom = bottomOff; el.style.left = "36px"; break;
        case "bc": el.style.bottom = bottomOff; el.style.left = "50%"; el.style.transform = "translateX(-50%)"; break;
        case "br": el.style.bottom = bottomOff; el.style.right = "36px"; break;
        case "cl": el.style.top = "50%"; el.style.left = "36px"; el.style.transform = "translateY(-50%)"; break;
        case "cr": el.style.top = "50%"; el.style.right = "36px"; el.style.transform = "translateY(-50%)"; break;
    }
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
}

// ==================== YOUTUBE MUSIC PLAYER ====================
let ytPlayer = null;
let ytReady = false;
let ytQueue = [];
let ytQueueIndex = 0;
let ytWasPlaying = false;
let ytProgressTimer = null;
let ytShuffle = false;
let ytRepeat = false;

function isYTPlaying() {
    return ytPlayer && ytReady && ytPlayer.getPlayerState() === YT.PlayerState.PLAYING;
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
    ytPlayer = new YT.Player("yt-player", {
        height: "1", width: "1",
        playerVars: { autoplay: 1, controls: 0, origin: window.location.origin },
        events: {
            onReady: () => { ytReady = true; if (ytPending) { const it = ytPending; ytPending = null; playYTVideo(it); } },
            onStateChange: (e) => {
                const playBtn = document.getElementById("music-play-btn");
                if (!playBtn) return;
                if (e.data === YT.PlayerState.PLAYING) {
                    playBtn.innerHTML = '<i class="fas fa-pause"></i>';
                    startYTProgress();
                } else {
                    playBtn.innerHTML = '<i class="fas fa-play"></i>';
                    if (e.data !== YT.PlayerState.BUFFERING) stopYTProgress();
                }
                if (e.data === YT.PlayerState.ENDED) {
                    playNextInQueue();
                }
            }
        }
    });
}

function startYTProgress() {
    stopYTProgress();
    ytProgressTimer = setInterval(() => {
        if (!ytPlayer || !ytReady) return;
        const dur = ytPlayer.getDuration();
        const cur = ytPlayer.getCurrentTime();
        if (dur > 0) {
            const pct = (cur / dur) * 100;
            const bar = document.getElementById("music-progress-bar");
            if (bar) bar.style.width = `${pct}%`;
            // Update time display
            const timeEl = document.getElementById("music-time-display");
            if (timeEl) {
                const fmt = s => { const m = Math.floor(s/60); const sec = Math.floor(s%60); return `${m}:${sec.toString().padStart(2,"0")}`; };
                timeEl.textContent = `${fmt(cur)} / ${fmt(dur)}`;
            }
        }
    }, 500);
}

function stopYTProgress() {
    if (ytProgressTimer) { clearInterval(ytProgressTimer); ytProgressTimer = null; }
}

function playNextInQueue() {
    if (ytQueue.length === 0) return;
    if (ytRepeat) {
        playYTVideo(ytQueue[ytQueueIndex]);
        return;
    }
    if (ytShuffle) {
        let next = Math.floor(Math.random() * ytQueue.length);
        if (next === ytQueueIndex && ytQueue.length > 1) next = (next + 1) % ytQueue.length;
        ytQueueIndex = next;
    } else {
        ytQueueIndex++;
    }
    if (ytQueueIndex < ytQueue.length) {
        playYTVideo(ytQueue[ytQueueIndex]);
    } else if (ytQueue.length > 0) {
        // Loop back to start
        ytQueueIndex = 0;
        playYTVideo(ytQueue[ytQueueIndex]);
    }
    updateUpNext();
}

let ytPending = null;
function playYTVideo(item) {
    if (!ytPlayer || !ytReady) { ytPending = item; FD.ensureYouTube(); return; }
    ytPlayer.loadVideoById(item.videoId);
    document.getElementById("music-title-display").textContent = item.title || "Playing";
    document.getElementById("music-artist-display").textContent = item.channel || "";
    // Reset progress
    const bar = document.getElementById("music-progress-bar");
    if (bar) bar.style.width = "0%";
    const timeEl = document.getElementById("music-time-display");
    if (timeEl) timeEl.textContent = "";
    updateUpNext();
}

function updateUpNext() {
    const el = document.getElementById("music-up-next");
    if (!el) return;
    if (ytQueue.length <= 1) { el.style.display = "none"; return; }
    const nextIdx = ytShuffle ? -1 : (ytQueueIndex + 1) % ytQueue.length;
    if (nextIdx < 0 || nextIdx >= ytQueue.length) { el.style.display = "none"; return; }
    const next = ytQueue[nextIdx];
    el.style.display = "flex";
    el.innerHTML = `<span class="up-next-label">Up next</span>
        <span class="up-next-title">${escapeHTML(next.title)}</span>`;
}

async function searchAndPlayMusic(query) {
    FD.ensureYouTube();
    const results = await fetchJSON(`/api/youtube/search?q=${encodeURIComponent(query)}`);
    if (!results || !results.results || !results.results.length) {
        speakText("Sorry, I couldn't find that song.");
        return;
    }
    ytQueue = results.results;
    ytQueueIndex = 0;
    playYTVideo(ytQueue[0]);
    speakText("Playing " + ytQueue[0].title);
}

function setupMusicWidget() {
    const playBtn = document.getElementById("music-play-btn");
    const nextBtn = document.getElementById("music-next-btn");
    const prevBtn = document.getElementById("music-prev-btn");
    const searchToggle = document.getElementById("music-search-toggle");
    const searchPanel = document.getElementById("music-search-panel");
    const searchInput = document.getElementById("music-search-input");
    const searchResults = document.getElementById("music-search-results");

    if (playBtn) playBtn.addEventListener("click", e => {
        e.stopPropagation();
        if (!ytPlayer || !ytReady) return;
        if (ytPlayer.getPlayerState() === YT.PlayerState.PLAYING) ytPlayer.pauseVideo();
        else ytPlayer.playVideo();
    });

    if (nextBtn) nextBtn.addEventListener("click", e => {
        e.stopPropagation();
        if (ytQueue.length > 0) { ytQueueIndex = (ytQueueIndex + 1) % ytQueue.length; playYTVideo(ytQueue[ytQueueIndex]); }
    });

    if (prevBtn) prevBtn.addEventListener("click", e => {
        e.stopPropagation();
        if (ytQueue.length > 0) { ytQueueIndex = (ytQueueIndex - 1 + ytQueue.length) % ytQueue.length; playYTVideo(ytQueue[ytQueueIndex]); }
    });

    // Shuffle button
    const shuffleBtn = document.getElementById("music-shuffle-btn");
    if (shuffleBtn) shuffleBtn.addEventListener("click", e => {
        e.stopPropagation();
        ytShuffle = !ytShuffle;
        shuffleBtn.classList.toggle("active", ytShuffle);
        updateUpNext();
    });

    // Repeat button
    const repeatBtn = document.getElementById("music-repeat-btn");
    if (repeatBtn) repeatBtn.addEventListener("click", e => {
        e.stopPropagation();
        ytRepeat = !ytRepeat;
        repeatBtn.classList.toggle("active", ytRepeat);
    });

    if (searchToggle) searchToggle.addEventListener("click", e => {
        e.stopPropagation();
        searchPanel.style.display = searchPanel.style.display === "none" ? "block" : "none";
    });

    // Close search panel
    const searchClose = document.getElementById("music-search-close");
    if (searchClose) searchClose.addEventListener("click", e => {
        e.stopPropagation();
        searchPanel.style.display = "none";
        if (searchInput) { searchInput.value = ""; searchResults.innerHTML = ""; }
    });

    if (searchInput) {
        let debounce = null;
        searchInput.addEventListener("input", () => {
            clearTimeout(debounce);
            debounce = setTimeout(async () => {
                const q = searchInput.value.trim();
                if (q.length < 2) { searchResults.innerHTML = ""; return; }
                const data = await fetchJSON(`/api/youtube/search?q=${encodeURIComponent(q)}`);
                if (!data || !data.results) return;
                searchResults.innerHTML = data.results.map(r =>
                    `<div class="music-result-item" data-vid="${escapeHTML(r.videoId)}" data-title="${escapeHTML(r.title)}" data-channel="${escapeHTML(r.channel)}">
                        <div class="music-result-art">${/^https:\/\//.test(r.thumbnail || "") ? `<img src="${escapeHTML(r.thumbnail)}" alt="" style="width:40px;height:40px;border-radius:6px;object-fit:cover;">` : "🎵"}</div>
                        <div class="music-result-info"><div class="music-result-title">${escapeHTML(r.title)}</div><div class="music-result-artist">${escapeHTML(r.channel)}</div></div>
                    </div>`
                ).join("");
                searchResults.querySelectorAll(".music-result-item").forEach(item => {
                    item.addEventListener("click", () => {
                        ytQueue = data.results;
                        ytQueueIndex = data.results.findIndex(r => r.videoId === item.dataset.vid);
                        playYTVideo({ videoId: item.dataset.vid, title: item.dataset.title, channel: item.dataset.channel });
                        searchInput.value = "";
                        searchResults.innerHTML = "";
                        searchPanel.style.display = "none";
                    });
                });
            }, 400);
        });
    }
}

document.addEventListener("DOMContentLoaded", setupMusicWidget);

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
            if (ytPlayer && ytReady) ytPlayer.pauseVideo();
            break;
        case "resume_music":
            if (ytPlayer && ytReady) ytPlayer.playVideo();
            break;
        case "next_song":
            if (ytQueue.length > 0) { ytQueueIndex = (ytQueueIndex + 1) % ytQueue.length; playYTVideo(ytQueue[ytQueueIndex]); }
            break;
        case "volume_up":
            if (ytPlayer && ytReady) ytPlayer.setVolume(Math.min(ytPlayer.getVolume() + 20, 100));
            break;
        case "volume_down":
            if (ytPlayer && ytReady) ytPlayer.setVolume(Math.max(ytPlayer.getVolume() - 20, 0));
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
