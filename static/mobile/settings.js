// Phone settings: one form per schema section (/api/config/schema), saved as partial config.
import { api, act, el, toast, waitForSupervisor } from "./api.js";
import { loadThemes, openThemePicker } from "./display.js";

const TIMES = [];
for (let h = 0; h < 24; h++) for (const m of ["00", "30"]) {
  const hr = h % 12 === 0 ? 12 : h % 12;
  TIMES.push(`${hr}:${m} ${h < 12 ? "AM" : "PM"}`);
}

function getPath(obj, dotted) {
  return dotted.split(".").reduce((o, k) => (o && typeof o === "object" ? o[k] : undefined), obj);
}

function setPath(obj, dotted, value) {
  const parts = dotted.split(".");
  let cur = obj;
  for (const p of parts.slice(0, -1)) cur = cur[p] = cur[p] || {};
  cur[parts[parts.length - 1]] = value;
}

function fieldId(key) { return `f-${key.replace(/\./g, "-")}`; }

function listEditor(field, values) {
  const wrap = el("div", { class: "list-editor", id: fieldId(field.key) });
  const rows = el("ul", { class: "list compact" });
  const render = (items) => {
    rows.replaceChildren(...items.map((v, i) => el("li", {},
      el("span", { class: "grow ellipsis", text: v }),
      el("button", { type: "button", class: "icon-btn", "aria-label": `Remove ${v}`, onclick: () => { items.splice(i, 1); render(items); wrap.dispatchEvent(new Event("change", { bubbles: true })); } }, "×"))));
  };
  const items = [...(values || [])];
  wrap.getValue = () => [...items];
  const input = el("input", { type: field.type === "urllist" ? "url" : "text", placeholder: field.type === "urllist" ? "https://…" : "host name", "aria-label": `Add to ${field.label}` });
  const add = el("button", { type: "button", class: "secondary", text: "Add", onclick: () => {
    const v = input.value.trim();
    if (!v) return;
    if (items.length >= (field.maxItems || 20)) { toast("That list is full", "warn"); return; }
    items.push(v); input.value = ""; render(items); wrap.dispatchEvent(new Event("change", { bubbles: true }));
  } });
  render(items);
  wrap.append(rows, el("div", { class: "search" }, input, add));
  return wrap;
}

function control(field, value) {
  const id = fieldId(field.key);
  const t = field.type;
  if (field.readOnly) return el("output", { id, text: value === true ? "Yes" : value === false ? "No" : String(value ?? "") });
  if (t === "bool") return el("input", { id, type: "checkbox", role: "switch", checked: !!value });
  if (t === "theme") {
    const name = (field.options.find((o) => o[0] === value) || [value, value])[1];
    return el("button", { id, type: "button", class: "secondary", dataset: { value }, onclick: () => openThemePicker() }, `${name} · Change`);
  }
  if (t === "enum" || (t === "int" && field.options)) {
    const sel = el("select", { id }, field.options.map(([v, label]) => el("option", { value: String(v), text: label })));
    sel.value = String(value);
    sel.dataset.kind = t;
    return sel;
  }
  if (t === "int") {
    const wrap = el("div", { class: "range" });
    const r = el("input", { id, type: "range", min: field.min, max: field.max, step: 1, value });
    const out = el("output", { for: id, text: String(value) });
    r.addEventListener("input", () => { out.textContent = r.value; });
    wrap.append(r, out);
    return wrap;
  }
  if (t === "color") return el("input", { id, type: "color", value: value || "#ffffff" });
  if (t === "time12") {
    const sel = el("select", { id }, TIMES.map((x) => el("option", { value: x, text: x })));
    if (!TIMES.includes(value)) sel.prepend(el("option", { value, text: value }));
    sel.value = value;
    return sel;
  }
  if (t === "urllist" || t === "hostlist") return listEditor(field, value);
  const input = el("input", { id, type: t === "url" ? "url" : "text", value: value ?? "", maxlength: field.maxLength || 2048, autocomplete: "off" });
  if (field.autocomplete) attachAutocomplete(input, field.autocomplete);
  return input;
}

function readControl(field, root) {
  const node = root.querySelector(`#${CSS.escape(fieldId(field.key))}`);
  if (!node || field.readOnly) return undefined;
  const t = field.type;
  if (t === "theme") return undefined;
  if (t === "bool") return node.checked;
  if (t === "urllist" || t === "hostlist") return node.getValue();
  if (t === "int") return parseInt(node.value, 10);
  return node.value;
}

let acTimer = null;
function attachAutocomplete(input, kind) {
  const listId = `${input.id}-list`;
  const list = el("datalist", { id: listId });
  input.setAttribute("list", listId);
  input.after(list);
  input.addEventListener("input", () => {
    clearTimeout(acTimer);
    const q = input.value.trim();
    if (q.length < 3) return;
    acTimer = setTimeout(async () => {
      try {
        const res = await api(`/api/autocomplete/${kind}?q=${encodeURIComponent(q)}`);
        list.replaceChildren(...(res.results || []).map((r) => el("option", { value: r })));
      } catch { /* suggestions are optional */ }
    }, 350);
  });
}

function secretField(field, isSet) {
  const name = field.key;
  const status = el("span", { class: "pill" });
  const input = el("input", { type: "password", autocomplete: "new-password", "aria-label": field.label, maxlength: 1000 });
  const clear = el("button", { type: "button", class: "ghost", text: "Remove key" });
  const show = (set) => {
    status.className = `pill ${set ? "ok" : ""}`;
    status.textContent = set ? "Saved" : "Not set";
    input.placeholder = set ? "Enter a new value to replace it" : "Paste the key";
    clear.hidden = !set;
  };
  const save = el("button", { type: "button", class: "secondary", text: "Save key", onclick: async () => {
    if (!input.value.trim()) return;
    try {
      await api(`/api/credentials/${encodeURIComponent(name)}`, { method: "PUT", body: { value: input.value } });
      input.value = ""; show(true); toast("Key saved on the kiosk", "ok");
    } catch (e) { toast(e.message, "error", 5000); }
  } });
  clear.addEventListener("click", async () => {
    if (!confirm(`Remove the ${field.label}?`)) return;
    try { await api(`/api/credentials/${encodeURIComponent(name)}`, { method: "DELETE" }); show(false); toast("Key removed", "ok"); }
    catch (e) { toast(e.message, "error"); }
  });
  show(!!isSet);
  return el("div", { class: "field secret" }, el("div", { class: "field-head" }, el("span", { class: "label", text: field.label }), status),
    el("div", { class: "search" }, input, save), clear,
    el("p", { class: "muted small", text: "Keys are stored on the kiosk (Windows Credential Manager) and are never shown again." }));
}

async function folderBrowser(input) {
  const sheet = document.getElementById("sheet");
  const body = document.getElementById("sheet-body");
  const show = async (path) => {
    body.replaceChildren(el("p", { class: "muted", text: "Loading…" }));
    let res;
    try { res = await api(`/api/browse${path ? `?path=${encodeURIComponent(path)}` : ""}`, { timeout: 12000 }); }
    catch (e) { res = { folders: [], current: path, error: e.message }; }
    const items = (res.folders || []).map((f) => el("li", {}, el("button", { type: "button", class: "row-btn", onclick: () => show(f.path) }, el("span", { class: "ellipsis", text: f.name }))));
    body.replaceChildren(
      el("h3", { text: "Choose the photo folder" }),
      el("p", { class: "muted small ellipsis", text: res.current || "Drives" }),
      res.error ? el("p", { class: "error", text: res.error }) : null,
      el("ul", { class: "list compact scroll" }, res.parent ? el("li", {}, el("button", { type: "button", class: "row-btn", onclick: () => show(res.parent), text: "↑ Up one level" })) : null, items),
      el("div", { class: "row2" },
        el("button", { type: "button", class: "ghost", text: "Cancel", onclick: () => sheet.close() }),
        el("button", { type: "button", class: "primary", text: "Use this folder", disabled: !res.current, onclick: () => { input.value = res.current; input.dispatchEvent(new Event("change", { bubbles: true })); sheet.close(); } })),
      el("p", { class: "muted small", text: "Network shares can be typed directly, e.g. \\\\nas\\photos." }));
  };
  sheet.showModal();
  await show(input.value || "");
}

async function calendarExtras(onChange) {
  const box = el("div", { class: "card stack" });
  let st;
  try { st = await api("/api/oauth/status"); } catch (e) { box.append(el("p", { class: "error", text: e.message })); return box; }
  const params = new URLSearchParams(location.search);
  if (params.get("oauth") === "ok") box.append(el("p", { class: "ok", text: "Google Calendar connected." }));
  if (params.get("oauth") === "error") box.append(el("p", { class: "error", text: `Google sign-in did not finish (${params.get("reason") || "error"}).` }));
  box.append(el("div", { class: "field-head" }, el("span", { class: "label", text: "Google Calendar" }),
    el("span", { class: `pill ${st.connected ? "ok" : ""}`, text: st.connected ? "Connected" : "Not connected" })));
  if (!st.client_configured) {
    const ta = el("textarea", { rows: 4, placeholder: "Paste the OAuth client JSON downloaded from Google Cloud Console", "aria-label": "OAuth client JSON" });
    box.append(el("p", { class: "muted small", text: "Step 1: create an OAuth client (Desktop app, or Web app with your Tailscale address as redirect) and paste its JSON here." }), ta,
      el("button", { type: "button", class: "secondary", text: "Save client", onclick: async () => {
        try { await api("/api/credentials/google.oauthClient", { method: "PUT", body: { value: ta.value } }); toast("OAuth client saved", "ok"); onChange(); }
        catch (e) { toast(e.message, "error", 6000); }
      } }));
    return box;
  }
  if (!st.connected) {
    box.append(el("a", { class: "button primary", href: "/oauth/start", text: "Connect Google Calendar" }));
    if (st.client_type !== "web") {
      const paste = el("input", { type: "url", placeholder: "http://localhost:5000/oauth/callback?state=…", "aria-label": "Address after approving" });
      box.append(el("p", { class: "muted small", text: "After you approve access, your phone may show a page that cannot load (it points at the kiosk's own address). Copy that page's full address and paste it here:" }),
        el("div", { class: "search" }, paste, el("button", { type: "button", class: "secondary", text: "Finish", onclick: async () => {
          try { await api("/api/oauth/complete", { method: "POST", body: { url: paste.value } }); toast("Calendar connected", "ok"); onChange(); }
          catch (e) { toast(e.message, "error", 6000); }
        } })));
    }
  } else {
    box.append(el("button", { type: "button", class: "ghost", text: "Disconnect calendar", onclick: async () => {
      if (!confirm("Disconnect Google Calendar?")) return;
      await api("/api/oauth/disconnect", { method: "POST" }); toast("Disconnected", "ok"); onChange();
    } }));
  }
  return box;
}

function photoExtras(section) {
  return el("div", { class: "row2" },
    el("button", { type: "button", class: "secondary", text: "Scan for new photos", onclick: () => act("photos_scan", { full: false }, { label: "Scan started" }) }),
    el("button", { type: "button", class: "ghost", text: "Full rescan", onclick: () => act("photos_scan", { full: true }, { label: "Full rescan started" }) }));
}

export async function renderSettings(root, { openSection } = {}) {
  let schema, cfg;
  try { [schema, cfg] = await Promise.all([api("/api/config/schema"), api("/api/config"), loadThemes()]); }
  catch (e) { root.replaceChildren(el("p", { class: "error", text: e.message })); return; }
  const rerender = () => renderSettings(root, { openSection: root.querySelector("details[open]")?.dataset.section });
  const nodes = [];
  if (cfg._meta && cfg._meta.recovered) {
    nodes.push(el("p", { class: "notice warn", text: "The dashboard recovered its settings from a backup after a problem. Check them below." }));
  }
  for (const section of schema.sections) {
    const det = el("details", { class: "card section", dataset: { section: section.id }, open: section.id === (openSection || location.hash.slice(1)) });
    det.append(el("summary", { text: section.title }));
    const form = el("form", { class: "stack", novalidate: true });
    for (const field of section.fields) {
      if (field.type === "secret") { form.append(secretField(field, cfg._secrets?.[field.key])); continue; }
      const value = getPath(cfg, field.key);
      if (value === undefined && field.optional) continue;
      const ctl = control(field, value);
      const row = el("div", { class: `field ${field.type === "bool" ? "inline" : ""}` },
        el("label", { for: fieldId(field.key), class: "label", text: field.label }), ctl,
        field.help ? el("p", { class: "muted small", text: field.help }) : null,
        el("p", { class: "error small", hidden: true, dataset: { errorFor: field.key } }));
      if (field.type === "path") {
        row.append(el("button", { type: "button", class: "ghost", onclick: () => folderBrowser(ctl) }, "Browse folders"));
      }
      form.append(row);
    }
    if (section.id === "photos") form.append(photoExtras(section));
    if (section.id === "calendar") calendarExtras(rerender).then((box) => form.prepend(box));
    const save = el("button", { type: "submit", class: "primary sticky-save", text: "Save" });
    form.append(save);
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const patch = {};
      for (const field of section.fields) {
        if (field.type === "secret" || field.readOnly) continue;
        const v = readControl(field, form);
        if (v !== undefined) setPath(patch, field.key, v);
      }
      form.querySelectorAll("[data-error-for]").forEach((p) => { p.hidden = true; });
      save.disabled = true;
      try {
        await api("/api/config", { method: "POST", body: patch });
        toast(`${section.title} saved. The wall updates now.`, "ok");
      } catch (e) {
        const fields = e.body && e.body.fields;
        if (fields) for (const [k, msg] of Object.entries(fields)) {
          const p = form.querySelector(`[data-error-for="${CSS.escape(k)}"]`);
          if (p) { p.textContent = `${msg}`; p.hidden = false; }
        }
        toast(fields ? "Some values need fixing" : e.message, "error", 5000);
      } finally { save.disabled = false; }
    });
    det.append(form);
    nodes.push(det);
  }
  root.replaceChildren(...nodes);
}

export { waitForSupervisor };
