// Phone: what the wall shows. Density, widget visibility, theme (with live preview) and the
// recommended combined layout. Every change is saved at once and the wall applies it in place.
import { act, api, el, toast } from "./api.js";

const DENSITIES = [
  ["all", "All widgets", "Clock, weather, traffic, calendar, notes, music and news"],
  ["essentials", "Essentials", "Clock, weather, traffic and news"],
  ["photos", "Photos only", "Just the photos and a small clock"],
];
const WIDGETS = [
  ["clock.show", "Clock and date"],
  ["weather.show", "Weather"],
  ["commute.show", "Traffic"],
  ["calendar.showWidget", "Calendar"],
  ["notes.showOverlay", "Pinned notes"],
  ["music.show", "Music"],
  ["news.show", "News ticker"],
  ["stocks.show", "Stocks ticker"],
];

let themesDoc = null;
let cfg = null;
const listeners = new Set();

export async function loadThemes() {
  if (!themesDoc) themesDoc = await api(`/static/themes.json?v=${document.body.dataset.assetVersion || ""}`);
  return themesDoc;
}

function getPath(obj, dotted) {
  return dotted.split(".").reduce((o, k) => (o && typeof o === "object" ? o[k] : undefined), obj);
}

function patchFor(dotted, value) {
  const out = {};
  const parts = dotted.split(".");
  let cur = out;
  parts.slice(0, -1).forEach((p) => { cur = cur[p] = {}; });
  cur[parts[parts.length - 1]] = value;
  return out;
}

export async function saveSetting(dotted, value) {
  const res = await api("/api/config", { method: "POST", body: patchFor(dotted, value) });
  cfg = res.config;
  listeners.forEach((fn) => fn(cfg));
  return cfg;
}

export function onConfig(fn) { listeners.add(fn); }

function themeById(id) {
  return themesDoc.themes.find((t) => t.id === id) || null;
}

function themeName(id) {
  return id === "auto" ? themesDoc.auto.name : (themeById(id) || { name: id }).name;
}

function applyTokens(node, theme) {
  for (const token of themesDoc.tokens) node.style.setProperty(`--t-${token}`, theme[token]);
  node.dataset.scheme = theme.scheme;
}

// A small, faithful rendering of the wall in a theme: photo, clock, a glass card and the ticker.
function preview(theme, { large = false } = {}) {
  const box = el("div", { class: `theme-preview${large ? " large" : ""}`, "aria-hidden": "true" },
    el("div", { class: "tp-photo" }),
    el("div", { class: "tp-shade" }),
    el("div", { class: "tp-clock", text: "7:42" }),
    el("div", { class: "tp-card" }, el("span", { class: "tp-temp", text: "48°" }), el("span", { class: "tp-muted", text: "Clear" })),
    el("div", { class: "tp-ticker" }, el("span", { class: "tp-label", text: "News" }), el("span", { class: "tp-line" })));
  applyTokens(box, theme);
  return box;
}

function autoPreview(large) {
  const wrap = el("div", { class: `theme-preview-split${large ? " large" : ""}`, "aria-hidden": "true" });
  wrap.append(preview(themeById(themesDoc.auto.dark), { large }), preview(themeById(themesDoc.auto.light), { large }));
  return wrap;
}

export async function openThemePicker() {
  await loadThemes();
  if (!cfg) cfg = await api("/api/config");
  const sheet = document.getElementById("sheet");
  const body = document.getElementById("sheet-body");
  const current = () => (cfg.display && cfg.display.theme) || "auto";
  const big = el("div", { class: "theme-big" });
  const caption = el("p", { class: "muted small", "aria-live": "polite" });
  const showBig = (id) => {
    big.replaceChildren(id === "auto" ? autoPreview(true) : preview(themeById(id), { large: true }));
    caption.textContent = `${themeName(id)} is on the wall now.`;
  };
  const grid = el("div", { class: "theme-grid", role: "radiogroup", "aria-label": "Theme" });
  const cards = [["auto", themesDoc.auto.name, themesDoc.auto.mood], ...themesDoc.themes.map((t) => [t.id, t.name, t.mood])];
  const render = () => {
    grid.replaceChildren(...cards.map(([id, name, mood]) => {
      const card = el("button", { type: "button", class: "theme-card", role: "radio", "aria-checked": String(id === current()), dataset: { theme: id } },
        id === "auto" ? autoPreview(false) : preview(themeById(id)),
        el("span", { class: "tc-name", text: name }), el("span", { class: "tc-mood", text: mood }));
      card.addEventListener("click", async () => {
        const before = current();
        cfg.display.theme = id;
        render();
        showBig(id);
        try {
          await saveSetting("display.theme", id);
          toast(`${name} on the wall`, "ok", 1800);
        } catch (e) {
          cfg.display.theme = before;
          render();
          showBig(before);
          toast(e.message, "error", 5000);
        }
      });
      return card;
    }));
  };
  render();
  showBig(current());
  body.replaceChildren(
    el("div", { class: "sheet-head" }, el("h3", { text: "Theme" }),
      el("button", { type: "button", class: "ghost", text: "Done", onclick: () => sheet.close() })),
    big, caption, grid);
  if (!sheet.open) sheet.showModal();
  sheet.querySelector(`.theme-card[aria-checked="true"]`)?.scrollIntoView({ block: "nearest" });
}

export async function renderDisplay(root) {
  try {
    [cfg] = await Promise.all([api("/api/config"), loadThemes()]);
  } catch (e) {
    root.replaceChildren(el("p", { class: "error", text: e.message }));
    return;
  }
  const seg = el("div", { class: "seg", role: "radiogroup", "aria-label": "Widgets on the wall" });
  const segHelp = el("p", { class: "muted small" });
  const drawSeg = () => {
    const cur = cfg.display.density || "all";
    seg.replaceChildren(...DENSITIES.map(([id, label]) => el("button", {
      type: "button", role: "radio", "aria-checked": String(id === cur), dataset: { density: id }, text: label,
      onclick: async () => {
        try { await saveSetting("display.density", id); toast(`${label} on the wall`, "ok", 1800); }
        catch (e) { toast(e.message, "error", 5000); }
      },
    })));
    segHelp.textContent = DENSITIES.find((d) => d[0] === cur)[2];
  };
  const themeBtn = el("button", { type: "button", class: "theme-current", id: "theme-open", onclick: () => openThemePicker() });
  const drawTheme = () => {
    const id = cfg.display.theme || "auto";
    themeBtn.replaceChildren(id === "auto" ? autoPreview(false) : preview(themeById(id)),
      el("span", { class: "grow" }, el("span", { class: "label block", text: "Theme" }), el("span", { class: "muted small block", text: themeName(id) })),
      el("span", { class: "chev", text: "›" }));
  };
  const toggles = el("div", { class: "toggle-list" });
  const drawToggles = () => {
    toggles.replaceChildren(...WIDGETS.map(([key, label]) => {
      const input = el("input", { type: "checkbox", role: "switch", id: `w-${key.replace(".", "-")}`, checked: getPath(cfg, key) !== false });
      input.addEventListener("change", async () => {
        try { await saveSetting(key, input.checked); toast(`${label} ${input.checked ? "shown" : "hidden"}`, "ok", 1600); }
        catch (e) { input.checked = !input.checked; toast(e.message, "error", 5000); }
      });
      return el("label", { class: "switch-row", for: input.id }, el("span", { text: label }), input);
    }));
  };
  const redraw = () => { drawSeg(); drawTheme(); drawToggles(); };
  onConfig(redraw);
  redraw();
  root.replaceChildren(seg, segHelp, themeBtn,
    el("details", { class: "widgets" }, el("summary", { text: "Show or hide widgets" }), toggles),
    el("button", { type: "button", class: "ghost", text: "Use the recommended layout", onclick: async () => {
      try { await act("layout_reset", {}, { label: "Recommended layout applied" }); cfg = await api("/api/config"); redraw(); }
      catch (e) { /* toast shown by act */ }
    } }),
    el("p", { class: "muted small", text: "Recommended: clock top left, weather and traffic top right, calendar bottom left, notes and music bottom right, news along the bottom." }));
}
