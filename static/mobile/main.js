// Phone remote: Control, Notes, Settings and System tabs. Every control is a direct,
// validated API call; nothing depends on the voice assistant.
import { act, ago, api, el, icon, toast, waitForSupervisor } from "./api.js";
import { renderDisplay } from "./display.js";
import { renderMusic } from "./music.js";
import { renderSettings } from "./settings.js";

const params = new URLSearchParams(location.search);
const embedded = params.get("embed") === "wall";
let currentTab = "home";
let lastBoot = null;
let volumeSupported = true;

// ---------- tabs ----------
function showTab(name) {
  currentTab = name;
  for (const sec of document.querySelectorAll(".tab")) sec.hidden = sec.id !== `tab-${name}`;
  for (const b of document.querySelectorAll(".tabbar button")) b.toggleAttribute("aria-current", b.dataset.tab === name);
  if (name === "home") { document.dispatchEvent(new Event("fd-home")); wallStatus(); }
  if (name === "notes") loadNotes();
  if (name === "settings") renderSettings(document.getElementById("settings-root"));
  if (name === "system") renderSystem();
  window.scrollTo(0, 0);
}

// ---------- connection ----------
async function heartbeat() {
  const conn = document.getElementById("conn");
  const text = document.getElementById("conn-text");
  try {
    const live = await api("/health/live", { timeout: 6000 });
    conn.dataset.state = "ok";
    text.textContent = "Connected";
    if (lastBoot && live.boot_id !== lastBoot) toast("The dashboard restarted and is back.", "ok");
    lastBoot = live.boot_id;
    document.getElementById("banner").hidden = true;
  } catch {
    conn.dataset.state = "down";
    text.textContent = "Reconnecting…";
    const b = document.getElementById("banner");
    b.textContent = embedded
      ? "Cannot reach the dashboard service. It may be restarting; this panel reconnects automatically."
      : "Cannot reach the dashboard. If you are away from home, check that Tailscale is on.";
    b.hidden = false;
  }
}

async function wallStatus() {
  const box = document.getElementById("wall-status");
  try {
    const [ready, display] = await Promise.all([
      fetch("/health/ready", { cache: "no-store" }).then((r) => r.json()),
      api("/api/display/state"),
    ]);
    const age = ready.display_heartbeat_age_s;
    const heartbeatOnline = age !== null && age < 120;
    const stateFresh = display.state && display.age_s !== null && display.age_s < 10;
    const state = stateFresh ? display.state : null;
    const online = heartbeatOnline && !!state;
    const details = [];
    if (state) {
      details.push(state.photo_count ? `Photo ${state.photo_index + 1} of ${state.photo_count}` : "No photos loaded");
      details.push(state.slideshow_paused ? "Slideshow paused" : "Slideshow running");
      if (!state.screen_on) details.push("Screen scheduled off");
      if (state.panel !== "none") details.push(`${state.panel[0].toUpperCase()}${state.panel.slice(1)} open`);
    } else if (heartbeatOnline) details.push("Waiting for the wall's current state…");
    else details.push(age === null ? "The wall has not checked in yet" : `Last seen ${ago(age)}`);

    const pause = document.querySelector("[data-action='pause_slideshow']");
    const resume = document.querySelector("[data-action='resume_slideshow']");
    for (const [button, active] of [[pause, state && state.slideshow_paused], [resume, state && !state.slideshow_paused]]) {
      if (!button) continue;
      button.classList.toggle("active", !!active);
      button.setAttribute("aria-pressed", String(!!active));
    }

    box.replaceChildren(
      el("div", { class: "field-head" },
        el("span", { class: "label", text: online ? "Wall display is in sync" : heartbeatOnline ? "Wall display is connecting" : "Wall display is not responding" }),
        el("span", { class: `pill ${online ? "ok" : "warn"}`, text: state ? `synced ${ago(display.age_s)}` : heartbeatOnline ? `seen ${ago(age)}` : "offline" })),
      el("p", { class: "muted small", id: "wall-live-state", text: details.join(" · ") }));
  } catch {
    box.replaceChildren(el("span", { class: "muted", text: "Status unavailable" }));
  }
}

// ---------- control tab ----------
function wireActions() {
  document.body.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-action]");
    if (!btn) return;
    const args = btn.dataset.panel ? { panel: btn.dataset.panel } : {};
    btn.disabled = true;
    act(btn.dataset.action, args).catch(() => {}).finally(() => { btn.disabled = false; });
  });
}

async function setupVolume() {
  const slider = document.getElementById("vol");
  const out = document.getElementById("vol-out");
  const mute = document.getElementById("vol-mute");
  try {
    const v = await api("/api/volume");
    if (v.supported === false) throw Object.assign(new Error("unsupported"), { status: 501 });
    slider.value = v.volume; out.textContent = `${v.volume}%`;
    mute.firstElementChild.replaceWith(icon(v.muted ? "i-mute" : "i-vol"));
  } catch (e) {
    if (e.status === 501) {
      volumeSupported = false;
      slider.disabled = true; mute.disabled = true; out.textContent = "–";
      document.getElementById("vol-note").hidden = false;
    }
  }
  let t = null;
  slider.addEventListener("input", () => {
    out.textContent = `${slider.value}%`;
    clearTimeout(t);
    t = setTimeout(() => act("volume_set", { level: parseInt(slider.value, 10) }, { quiet: true }).catch(() => {}), 200);
  });
  mute.addEventListener("click", async () => {
    if (!volumeSupported) return;
    const res = await act("volume_mute", {}, { quiet: true }).catch(() => null);
    if (res && res.result) mute.firstElementChild.replaceWith(icon(res.result.muted ? "i-mute" : "i-vol"));
  });
}

// ---------- notes tab ----------
let noteColor = "#fbbc04";
function setupNotes() {
  for (const s of document.querySelectorAll(".swatch")) {
    s.style.background = s.dataset.color;
    s.addEventListener("click", () => {
      noteColor = s.dataset.color;
      for (const o of document.querySelectorAll(".swatch")) o.setAttribute("aria-pressed", String(o === s));
    });
  }
  document.getElementById("note-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const text = document.getElementById("note-text").value.trim();
    if (!text) return;
    try {
      await api("/api/notes", { method: "POST", body: { text, author: document.getElementById("note-author").value.trim(), color: noteColor,
        pinned: document.getElementById("note-pin").checked } });
      document.getElementById("note-text").value = "";
      toast("Note posted", "ok");
      loadNotes();
    } catch (e) { toast(e.message, "error", 5000); }
  });
}

async function loadNotes() {
  const list = document.getElementById("notes-list");
  let data;
  try { data = await api("/api/notes"); } catch (e) { list.replaceChildren(el("li", { class: "error", text: e.message })); return; }
  if (!data.notes.length) { list.replaceChildren(el("li", { class: "muted", text: "No notes yet." })); return; }
  list.replaceChildren(...data.notes.map((n) => el("li", { class: "note" },
    el("span", { class: "note-dot", style: `background:${/^#[0-9a-f]{6}$/i.test(n.color) ? n.color : "#fbbc04"}` }),
    el("span", { class: "grow" }, el("span", { class: "block", text: n.text }), el("span", { class: "muted small", text: `${n.author || "Family"} · ${n.timestamp || ""}` })),
    el("button", { type: "button", class: `icon-btn ${n.pinned ? "active" : ""}`, "aria-label": n.pinned ? "Unpin from wall" : "Pin on wall", "aria-pressed": String(!!n.pinned),
      onclick: async () => { await api(`/api/notes/${n.id}/pin`, { method: "POST", body: { pinned: !n.pinned } }).catch((e) => toast(e.message, "error")); loadNotes(); } }, icon("i-pin")),
    el("button", { type: "button", class: "icon-btn", "aria-label": "Delete note",
      onclick: async () => { if (!confirm("Delete this note?")) return; await api(`/api/notes/${n.id}`, { method: "DELETE" }).catch((e) => toast(e.message, "error")); loadNotes(); } }, icon("i-trash")))));
}

// ---------- system tab ----------
function kv(label, value, cls) { return el("div", { class: "kv" }, el("span", { class: "muted", text: label }), el("span", { class: cls || "", text: value })); }

async function supervisorAction(name, question) {
  if (question && !confirm(question)) return;
  let res;
  try { res = await act(name, {}, { quiet: true }); } catch { return; }
  const id = res.result && res.result.request_id;
  if (!id) return;
  toast("Working on it…", "info", 60000);
  const result = await waitForSupervisor(id, (s) => toast(s === "restarting" ? "Dashboard restarting…" : "Working on it…", "info", 60000));
  toast(result.message || (result.ok ? "Done" : "Failed"), result.ok ? "ok" : "error", 8000);
  renderSystem();
}

async function renderSystem() {
  const root = document.getElementById("system-root");
  let d;
  try { d = await api("/api/diagnostics"); } catch (e) { root.replaceChildren(el("p", { class: "error", text: e.message })); return; }
  const sup = d.supervisor;
  const svc = Object.entries(d.services || {}).sort();
  const logView = el("pre", { class: "log", text: "Choose a log to view." });
  const logPick = el("select", { "aria-label": "Log file" }, ["app", "watchdog", "installer", "backend-console"].map((n) => el("option", { value: n, text: n })));
  const showLog = async () => {
    logView.textContent = "Loading…";
    try { logView.textContent = (await api(`/api/logs/${logPick.value}?lines=300`)).lines.join("\n") || "(empty)"; }
    catch (e) { logView.textContent = e.message; }
  };
  let onboarding = null;
  try { onboarding = await api("/api/onboarding"); } catch { /* optional */ }
  root.replaceChildren(
    el("h2", { text: "Health" }),
    el("div", { class: "card" },
      kv("Status", d.ready ? "Healthy" : `Degraded (${d.reasons.join(", ")})`, d.ready ? "ok" : "warn"),
      kv("Version", `${d.version} (settings schema v${d.schemaVersion})`),
      kv("Running for", ago(d.uptime_s).replace(" ago", "")),
      kv("Wall display", d.display_heartbeat_age_s === null ? "not seen yet" : `seen ${ago(d.display_heartbeat_age_s)}`),
      kv("Photos", `${d.photos.count}${d.photos.source_available === false ? " (folder offline, showing cached)" : ""}`),
      kv("Settings", d.config.recovered ? `recovered from ${d.config.recovered_from}` : `ok · ${d.config.backups} backups`),
      kv("Keys stored in", d.secrets_store),
      kv("Supervisor", sup ? `running · backend restarts today ${sup.backend.restarts_24h} · browser restarts ${sup.browser.restarts_24h}` : "not running (manual start or not Windows)", sup ? "" : "warn"),
      sup && sup.backend.last_restart_reason ? kv("Last recovery", sup.backend.last_restart_reason) : null),
    el("h2", { text: "Services" }),
    el("div", { class: "card" }, svc.length ? svc.map(([name, s]) => kv(name, s.ok ? `ok · ${s.latency_ms} ms` : `failing · ${s.error_class || "error"}`, s.ok ? "ok" : "warn"))
      : el("p", { class: "muted", text: "No external calls yet." })),
    el("h2", { text: "Restart and update" }),
    el("div", { class: "card stack" },
      sup ? null : el("p", { class: "muted small", text: "These need the Windows supervisor (installed by setup.bat)." }),
      el("div", { class: "row2" },
        el("button", { type: "button", class: "secondary", disabled: !sup, text: "Restart browser", onclick: () => supervisorAction("restart_browser") }),
        el("button", { type: "button", class: "secondary", disabled: !sup, text: "Restart dashboard", onclick: () => supervisorAction("restart_backend", "Restart the dashboard service? The wall reloads in about 20 seconds.") })),
      el("div", { class: "row2" },
        el("button", { type: "button", class: "ghost", disabled: !sup, text: "Check for update", onclick: () => supervisorAction("update_check") }),
        el("button", { type: "button", class: "primary", disabled: !sup, text: "Update now", onclick: () => supervisorAction("update_apply", "Install the latest version? It rolls back by itself if the new version does not start.") })),
      el("button", { type: "button", class: "ghost", disabled: !sup || !(sup.update && sup.update.previous), text: "Roll back to previous version", onclick: () => supervisorAction("rollback", "Go back to the previous version?") }),
      sup && sup.update && sup.update.last_result ? el("p", { class: "muted small", text: `Last update: ${sup.update.last_result}` }) : null),
    el("h2", { text: "Phone access" }),
    el("div", { class: "card stack" },
      el("p", { class: "small", text: onboarding && onboarding.remote_url ? `Private address: ${onboarding.remote_url}` : "Phone access uses Tailscale Serve. See docs/MOBILE.md to set it up." }),
      el("button", { type: "button", class: "secondary", onclick: () => act("show_onboarding", { seconds: 120 }, { label: "QR code shown on the wall" }) }, icon("i-qr"), "Show QR code on the wall")),
    el("h2", { text: "Logs and support" }),
    el("div", { class: "card stack" },
      el("div", { class: "search" }, logPick, el("button", { type: "button", class: "secondary", text: "View", onclick: showLog })), logView,
      el("a", { class: "button ghost", href: "/api/diagnostics/bundle", download: "", text: "Download support bundle" }),
      el("p", { class: "muted small", text: "Logs and the bundle are redacted: no keys, notes, calendar entries, photo names or paths." })));
}

// ---------- start ----------
function start() {
  if (embedded) {
    document.body.classList.add("embed");
    document.getElementById("embed-close").addEventListener("click", () => window.parent.postMessage({ type: "fd-close-settings" }, location.origin));
  }
  for (const b of document.querySelectorAll(".tabbar button")) b.addEventListener("click", () => showTab(b.dataset.tab));
  wireActions();
  setupVolume();
  renderDisplay(document.getElementById("display-root"));
  renderMusic(document.getElementById("music-root"), () => currentTab === "home");
  setupNotes();
  heartbeat();
  wallStatus();
  setInterval(heartbeat, 10000);
  setInterval(() => { if (currentTab === "home") wallStatus(); }, 2000);
  const hash = location.hash.slice(1);
  const sectionTabs = { calendar: "settings", photos: "settings", settings: "settings", notes: "notes", system: "system" };
  if (params.get("oauth") || sectionTabs[hash]) showTab(sectionTabs[hash] || "settings");
  if (embedded && !hash) showTab("settings");
}

start();
