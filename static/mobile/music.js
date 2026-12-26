// Phone: the wall's music player. Commands go through the command channel; the card shows
// what the wall reports to /api/display/music, so phone and wall always agree.
import { act, ago, api, el, icon, toast } from "./api.js";
import { onConfig, saveSetting } from "./display.js";

const THUMB = /^https:\/\/i\.ytimg\.com\//;
let root = null;
let state = null;
let stateAt = 0;
let pollTimer = null;
let enabled = false;
let visibleFn = () => true;
const nodes = {};

function fmt(sec) {
  sec = Math.max(0, Math.floor(sec || 0));
  return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
}

function art(url, size) {
  const box = el("span", { class: "m-art", style: `width:${size}px;height:${size}px` });
  if (url && THUMB.test(url)) box.append(el("img", { src: url, alt: "" }));
  else box.append(icon("i-music"));
  return box;
}

function trackRow(item, onTap, current) {
  return el("li", {}, el("button", { type: "button", class: `row-btn track${current ? " current" : ""}`, onclick: onTap },
    art(item.thumbnail, 48),
    el("span", { class: "grow" }, el("span", { class: "ellipsis block", text: item.title }), el("span", { class: "muted small ellipsis block", text: item.channel || "" })),
    icon("i-play")));
}

async function send(name, args = {}, label) {
  try {
    await act(name, args, { quiet: !label, label });
  } catch { /* act shows the error */ }
  setTimeout(poll, 250);
}

function draw() {
  if (!root) return;
  if (!enabled) return;
  const s = state;
  const cur = s && s.current;
  nodes.title.textContent = cur ? cur.title : "Nothing playing";
  nodes.artist.textContent = s && s.error ? s.error : cur ? (cur.channel || "YouTube Music") : "Search below to start music on the wall.";
  nodes.art.replaceWith(nodes.art = art(cur && cur.thumbnail, 64));
  const playing = !!(s && s.playing);
  nodes.play.replaceChildren(icon(playing ? "i-pause" : "i-play"));
  nodes.play.setAttribute("aria-label", playing ? "Pause music" : "Play music");
  nodes.mute.replaceChildren(icon(s && s.muted ? "i-mute" : "i-vol"));
  nodes.mute.setAttribute("aria-pressed", String(!!(s && s.muted)));
  nodes.mute.setAttribute("aria-label", s && s.muted ? "Unmute music" : "Mute music");
  if (document.activeElement !== nodes.vol && s) { nodes.vol.value = s.volume; nodes.volOut.textContent = `${s.volume}%`; }
  const elapsed = playing ? (Date.now() - stateAt) / 1000 : 0;
  const pos = s ? Math.min(s.duration || 0, (s.position || 0) + elapsed) : 0;
  nodes.bar.style.width = s && s.duration ? `${Math.min(100, (pos / s.duration) * 100)}%` : "0%";
  nodes.time.textContent = s && s.duration ? `${fmt(pos)} / ${fmt(s.duration)}` : "";
  const queue = (s && s.queue) || [];
  nodes.queueHead.hidden = queue.length < 2;
  nodes.queue.replaceChildren(...(queue.length > 1 ? queue.map((q, i) => trackRow(q, () => send("music_play_index", { index: i }, "Playing on the wall"), i === s.index)) : []));
  nodes.seen.textContent = stateAt ? `Wall updated ${ago((Date.now() - stateAt) / 1000)}` : "The wall has not reported yet.";
}

async function poll() {
  if (!root || !enabled) return;
  try {
    const r = await api("/api/display/music", { timeout: 6000 });
    state = r.state;
    stateAt = r.age_s === null ? 0 : Date.now() - r.age_s * 1000;
  } catch { /* keep the last state */ }
  draw();
}

function schedule() {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(async () => {
    if (document.visibilityState === "visible" && visibleFn()) await poll();
    schedule();
  }, 1500);
}

function buildOn() {
  nodes.art = art("", 64);
  nodes.title = el("span", { class: "ellipsis block label", id: "pm-title" });
  nodes.artist = el("span", { class: "muted small ellipsis block", id: "pm-artist" });
  nodes.bar = el("span", { class: "m-bar-fill" });
  nodes.time = el("span", { class: "muted small m-time" });
  nodes.play = el("button", { type: "button", class: "big primary", id: "pm-play", onclick: () => send("music_toggle") });
  nodes.mute = el("button", { type: "button", class: "big", id: "pm-mute", onclick: () => send("music_mute", { muted: !(state && state.muted) }) });
  nodes.vol = el("input", { type: "range", min: 0, max: 100, step: 1, value: 60, id: "pm-volume", "aria-label": "Music volume" });
  nodes.volOut = el("output", { for: "pm-volume", text: "–" });
  let vt = null;
  nodes.vol.addEventListener("input", () => {
    nodes.volOut.textContent = `${nodes.vol.value}%`;
    clearTimeout(vt);
    vt = setTimeout(() => send("music_volume", { level: parseInt(nodes.vol.value, 10) }), 200);
  });
  const q = el("input", { type: "search", placeholder: "Search songs or artists", "aria-label": "Search music", maxlength: 100, id: "pm-q" });
  const results = el("ul", { class: "list", id: "pm-results" });
  const history = el("div", { class: "m-history", id: "pm-history", hidden: true });
  const form = el("form", { class: "search", autocomplete: "off" }, q, el("button", { class: "primary", type: "submit", text: "Search" }));
  const loadHistory = async () => {
    let queries = [];
    try { queries = (await api("/api/youtube/history")).queries || []; } catch { /* optional while offline */ }
    const buttons = queries.map((query) => el("button", { type: "button", class: "history-query", text: query,
      onclick: () => { q.value = query; runSearch(query); } }));
    if (queries.length) buttons.push(el("button", { type: "button", class: "history-clear", text: "Clear",
      onclick: async () => { await api("/api/youtube/history", { method: "DELETE", body: {} }).catch(() => {}); loadHistory(); } }));
    history.replaceChildren(...buttons);
    history.hidden = !buttons.length;
  };
  const remember = async (query) => {
    await api("/api/youtube/history", { method: "POST", body: { query } }).catch(() => {});
    loadHistory();
  };
  const runSearch = async (text) => {
    text = text.trim();
    if (text.length < 2) return;
    results.replaceChildren(el("li", { class: "muted", text: "Searching…" }));
    try {
      const res = await api(`/api/youtube/search?q=${encodeURIComponent(text)}`);
      if (res.error) { results.replaceChildren(el("li", { class: "muted", text: res.error })); return; }
      if (!res.results.length) { results.replaceChildren(el("li", { class: "muted", text: "No results" })); return; }
      const queue = res.results.slice(0, 25).map((r) => ({ videoId: r.videoId, title: r.title.slice(0, 200), channel: (r.channel || "").slice(0, 100),
        thumbnail: THUMB.test(r.thumbnail || "") ? r.thumbnail : "" }));
      results.replaceChildren(...queue.map((t) => trackRow(t, () => { q.blur(); remember(text); send("play_music", { ...t, queue }, "Playing on the wall"); })));
    } catch (e) { results.replaceChildren(el("li", { class: "error", text: e.message })); }
  };
  form.addEventListener("submit", (ev) => { ev.preventDefault(); runSearch(q.value); });
  loadHistory();
  nodes.queue = el("ul", { class: "list", id: "pm-queue" });
  nodes.queueHead = el("p", { class: "label", text: "Up next" });
  nodes.seen = el("p", { class: "muted small" });
  root.replaceChildren(
    el("div", { class: "now-playing" }, nodes.art, el("span", { class: "grow" }, nodes.title, nodes.artist)),
    el("div", { class: "m-progress" }, el("span", { class: "m-bar" }, nodes.bar), nodes.time),
    el("div", { class: "row4" },
      el("button", { type: "button", class: "big", "aria-label": "Previous song", id: "pm-prev", onclick: () => send("prev_song") }, icon("i-prev")),
      nodes.play,
      el("button", { type: "button", class: "big", "aria-label": "Next song", id: "pm-next", onclick: () => send("next_song") }, icon("i-next")),
      nodes.mute),
    el("div", { class: "volume" }, icon("i-vol"), nodes.vol, nodes.volOut),
    form, history, results, nodes.queueHead, nodes.queue, nodes.seen);
  draw();
}

function buildOff() {
  root.replaceChildren(
    el("p", { text: "Music is turned off on the wall, so nothing from YouTube is loaded." }),
    el("button", { type: "button", class: "primary", id: "pm-enable", text: "Turn on music", onclick: async () => {
      try { await saveSetting("music.show", true); toast("Music is on", "ok"); } catch (e) { toast(e.message, "error", 5000); }
    } }),
    el("p", { class: "muted small", text: "Searching needs a YouTube Data API key (Settings › Music)." }));
}

function setEnabled(on) {
  if (on === enabled && root.childElementCount) return;
  enabled = on;
  if (on) { buildOn(); poll(); } else buildOff();
}

export async function renderMusic(container, isVisible) {
  root = container;
  visibleFn = isVisible || visibleFn;
  let cfg;
  try { cfg = await api("/api/config"); } catch (e) { root.replaceChildren(el("p", { class: "error", text: e.message })); return; }
  enabled = null;
  setEnabled(!!(cfg.music && cfg.music.show));
  onConfig((c) => setEnabled(!!(c.music && c.music.show)));
  schedule();
}

export function refreshMusic() { poll(); }
