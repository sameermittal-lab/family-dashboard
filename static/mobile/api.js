// Phone UI: HTTP helpers, toasts, and action calls that wait for the wall's acknowledgement.

const MESSAGES = {
  supervisor_unavailable: "The kiosk supervisor is not running, so restarts and updates are unavailable.",
  unsupported_platform: "That only works on the Windows kiosk.",
  invalid_args: "That request was not valid.",
  unknown_action: "That action is not supported.",
  forbidden: "The dashboard refused the request.",
};

export class ApiError extends Error {
  constructor(status, body) {
    super((body && (body.detail || MESSAGES[body.error] || body.error)) || `HTTP ${status}`);
    this.status = status;
    this.body = body || {};
  }
}

export async function api(path, { method = "GET", body, timeout = 15000 } = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout);
  const init = { method, signal: ctrl.signal, cache: "no-store", headers: {} };
  if (method !== "GET") {
    init.headers["X-FD-Request"] = "1";
    if (body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(body);
    }
  }
  try {
    const r = await fetch(path, init);
    const data = (r.headers.get("content-type") || "").includes("json") ? await r.json() : null;
    if (!r.ok) throw new ApiError(r.status, data);
    return data;
  } catch (e) {
    if (e instanceof ApiError) throw e;
    throw new ApiError(0, { error: e.name === "AbortError" ? "The dashboard did not answer in time." : "Cannot reach the dashboard." });
  } finally {
    clearTimeout(timer);
  }
}

let toastTimer = null;
export function toast(text, kind = "info", ms = 3200) {
  const el = document.getElementById("toast");
  el.textContent = text;
  el.dataset.kind = kind;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, ms);
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Runs an action. Display actions are confirmed by polling until the wall acks.
export async function act(name, args = {}, { quiet = false, label } = {}) {
  let res;
  try {
    res = await api(`/api/actions/${encodeURIComponent(name)}`, { method: "POST", body: args });
  } catch (e) {
    toast(e.message, "error", 5000);
    throw e;
  }
  if (!res.queued) {
    if (!quiet) toast(`${label || "Done"}`, "ok");
    return res;
  }
  if (!quiet) toast("Sent to the wall…");
  for (let i = 0; i < 16; i++) {
    await sleep(i < 4 ? 300 : 700);
    let st;
    try { st = await api(`/api/actions/status/${res.seq}`); } catch { continue; }
    if (st.state === "done") { if (!quiet) toast(label || "Done on the wall", "ok"); return res; }
    if (st.state === "failed") { toast(`The wall could not do that${st.error ? `: ${st.error}` : ""}`, "error", 5000); return res; }
    if (st.state === "expired") break;
  }
  toast("The wall did not confirm. Is the display on?", "warn", 6000);
  return res;
}

// Waits for a supervisor request (restart, update, rollback) to finish. The backend may
// restart in the middle, so connection errors are retried.
export async function waitForSupervisor(requestId, onUpdate, timeoutMs = 6 * 60 * 1000) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    await sleep(2000);
    try {
      const st = await api(`/api/supervisor/requests/${encodeURIComponent(requestId)}`, { timeout: 5000 });
      if (st.state === "done") return st.result;
      onUpdate && onUpdate("working");
    } catch {
      onUpdate && onUpdate("restarting");
    }
  }
  return { ok: false, message: "No result yet. Check System > Logs > watchdog." };
}

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(node.dataset, v);
    else node.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

export function icon(id) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#${id}`);
  svg.append(use);
  return svg;
}

export function ago(seconds) {
  if (seconds === null || seconds === undefined) return "never";
  if (seconds < 90) return `${Math.round(seconds)} s ago`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 172800) return `${Math.round(seconds / 3600)} h ago`;
  return `${Math.round(seconds / 86400)} days ago`;
}
