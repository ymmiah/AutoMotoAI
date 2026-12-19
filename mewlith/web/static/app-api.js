// @ts-check
// Server calls for the GUI (MEW-02): one fetch wrapper with the launch-token
// and CSRF headers, plus saveSetting for PUT /api/settings.
import { TOKEN, CSRF, HOSTED, state } from "./app-state.js";

/**
 * @param {any} ctx late-bound helpers (toast, drawMeter)
 * @returns {{api: Function, saveSetting: Function, authHeaders: Function}}
 */
export function createApi(ctx) {
  const toast = (...a) => ctx.toast(...a);
  const drawMeter = (...a) => ctx.drawMeter(...a);

  /** @param {string} path @param {any} [body] @param {string} [method] @returns {Promise<any>} */
  async function api(path, body, method) {
    const raw = typeof Blob !== "undefined" && body instanceof Blob; // file pieces go as raw bytes, never JSON
    const r = await fetch(path, {
      method: method || (body !== undefined ? "POST" : "GET"),
      headers: { "Content-Type": raw ? "application/octet-stream" : "application/json", ...(TOKEN ? { "X-Mewlith-Token": TOKEN } : {}), ...(CSRF ? { "X-CSRF-Token": CSRF } : {}) },
      credentials: "same-origin",
      body: body === undefined ? undefined : raw ? body : JSON.stringify(body),
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      const d = data.detail;
      if (r.status === 401 && HOSTED) { location.replace("/"); }
      if (d && typeof d === "object" && !Array.isArray(d) && d.quota) { state.quota = d.quota; drawMeter(); }
      const msg = typeof d === "string" ? d : Array.isArray(d) ? d.map((x) => x.msg).join("; ") : d?.message || data.error || r.statusText;
      throw Object.assign(new Error(msg), { data, status: r.status });
    }
    return data;
  }

  /** Headers for the few raw fetch() calls (multipart uploads, downloads). @param {boolean} [csrf] */
  const authHeaders = (csrf = false) => ({
    ...(TOKEN ? { "X-Mewlith-Token": TOKEN } : {}),
    ...(csrf && CSRF ? { "X-CSRF-Token": CSRF } : {}),
  });

  /** Save one settings patch; returns false (and toasts) when the server refuses. @param {any} patch @returns {Promise<boolean>} */
  async function saveSetting(patch) {
    try { state.settings = await api("/api/settings", patch, "PUT"); return true; }
    catch (e) { toast(e.message, "bad"); return false; }
  }

  return { api, saveSetting, authHeaders };
}
