// @ts-check
// Settings > Enterprise Licence (discreet, Settings-only).
// Nothing Enterprise appears on the main screen, sidebar or header. The section
// lives only inside Settings, and the verified details show only after the
// server has re-checked the Ed25519 signature of the stored licence.
import { h } from "./app-dom.js";
import { HOSTED } from "./app-state.js";
import { mwCopyBtn } from "./ui-kit.js";

const COMMERCIAL_URL = "https://ymmiah.com";

/** @type {{active: boolean, entitlements: string[]}} */
let cached = { active: false, entitlements: [] };

/** Frontend helper for future Enterprise panels: true only when verified and entitled. */
export function mewlithEnterpriseHas(featureId) {
  return !!cached.active && Array.isArray(cached.entitlements) && cached.entitlements.includes(String(featureId));
}

/** Refresh the cached verified status (no UI is drawn by this call). */
export async function refreshEnterpriseStatus(api) {
  if (HOSTED) { cached = { active: false, entitlements: [] }; return cached; }
  try {
    const s = await api("/api/enterprise/status");
    cached = { active: s?.active === true, entitlements: Array.isArray(s?.entitlements) ? s.entitlements : [] };
  } catch { cached = { active: false, entitlements: [] }; }
  return cached;
}

function fmtDate(value) {
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? String(value || "") : d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

const REASONS = {
  expired: "The saved Enterprise licence has expired.",
  not_yet_valid: "The saved Enterprise licence is not valid yet.",
  wrong_machine: "The saved Enterprise licence is bound to a different computer.",
  revoked: "The saved Enterprise licence has been revoked.",
  bad_signature: "The saved Enterprise licence could not be verified.",
};

/** Build the Settings section node (only mounted inside the Settings page). */
export function enterpriseSection(ctx) {
  if (HOSTED) return null;
  const api = (...a) => ctx.api(...a);
  const toast = (...a) => ctx.toast(...a);
  const confirmDialog = (...a) => ctx.confirmDialog(...a);
  const body = h("div", { id: "enterpriseBody", "aria-live": "polite" });
  const section = h("div", { class: "set-block", id: "enterpriseLicence", dataset: { enterpriseSection: "1" } },
    h("h4", null, "Enterprise Licence"),
    h("p", "set-lead", "For organisations with a Mewlith Enterprise licence. Paste the signed licence key you received to activate it on this computer."),
    body);

  const copyRow = (label, value) => h("div", "row",
    h("span", "muted", `${label}: `), h("code", { dataset: { enterpriseValue: label }, style: "overflow-wrap:anywhere" }, value),
    mwCopyBtn({ text: value, label, labelText: "Copy", small: true }));

  async function machineRow() {
    try {
      const m = await api("/api/enterprise/machine-id");
      return copyRow("Machine ID", String(m.machine_fingerprint || ""));
    } catch { return h("p", "muted", "Machine ID unavailable."); }
  }

  function commercialLink() {
    return h("p", "muted", "Commercial and Enterprise licences: ",
      h("a", { href: COMMERCIAL_URL, target: "_blank", rel: "noopener noreferrer" }, "ymmiah.com"));
  }

  async function draw() {
    let status;
    try { status = await api("/api/enterprise/status"); }
    catch (err) { body.replaceChildren(h("p", "muted", err.message || "Enterprise status unavailable.")); return; }
    cached = { active: status?.active === true, entitlements: Array.isArray(status?.entitlements) ? status.entitlements : [] };
    window.dispatchEvent(new CustomEvent("mewlith-enterprise-changed", { detail: { active: cached.active } }));
    const machine = await machineRow();
    if (status?.active === true) {
      const catalog = status.catalog || {};
      const ents = status.entitlements || [];
      const deactivate = h("button", { type: "button", class: "btn sm", id: "enterpriseDeactivate" }, "Deactivate");
      deactivate.onclick = async () => {
        if (!(await confirmDialog("Deactivate the Enterprise licence on this computer? You can activate it again later with the same key."), { ok: "Deactivate", danger: false })) return;
        try { await api("/api/enterprise/deactivate", {}); toast("Enterprise licence deactivated"); }
        catch (err) { toast(err.message, "bad"); }
        await draw();
      };
      body.replaceChildren(
        h("p", null, h("b", null, "Enterprise licence active")),
        h("dl", "kv",
          h("dt", null, "Organisation"), h("dd", null, String(status.org || "")),
          h("dt", null, "Licence ID"), h("dd", null, String(status.lic_id || "")),
          h("dt", null, "Expires"), h("dd", null, fmtDate(status.expires_at)),
          h("dt", null, "Seats"), h("dd", null, String(status.seats ?? "")),
          h("dt", null, "Machine-bound"), h("dd", null, status.machine_bound ? "Yes" : "No")),
        copyRow("Licence ID", String(status.lic_id || "")),
        h("p", null, h("b", null, "Unlocked entitlements")),
        ents.length
          ? h("ul", { id: "enterpriseEntitlements" }, ents.map((e) => h("li", null, catalog[e] ? `${e} - ${catalog[e]}` : e)))
          : h("p", "muted", "No extra entitlements are listed on this licence."),
        machine,
        h("div", "row", deactivate),
        commercialLink());
      return;
    }
    const input = h("textarea", { id: "enterpriseKey", rows: "3", spellcheck: "false", autocomplete: "off",
      "aria-label": "Enterprise licence key", placeholder: "MEWLITH-ENT-1...", dataset: { sensitive: "1", noCopy: "1" } });
    const msg = h("p", { id: "enterpriseMsg", class: "muted", role: "status" },
      status?.reason && REASONS[status.reason] ? REASONS[status.reason] : "");
    const activate = h("button", { type: "button", class: "btn sm primary", id: "enterpriseActivate" }, "Activate");
    activate.onclick = async () => {
      const token = input.value.trim();
      if (!token) { msg.textContent = "Paste the Enterprise licence key first."; input.focus(); return; }
      activate.disabled = true;
      try {
        const r = await api("/api/enterprise/activate", { token });
        input.value = "";
        if (r && r.active === true) { toast("Enterprise licence activated"); await draw(); return; }
        msg.textContent = "The licence key could not be activated.";
      } catch (err) {
        msg.textContent = err.message || "The licence key could not be activated.";
      } finally { activate.disabled = false; }
    };
    body.replaceChildren(
      h("label", { class: "field", for: "enterpriseKey" }, h("span", null, "Licence key"), input),
      h("div", "row", activate),
      msg,
      machine,
      commercialLink());
  }

  void draw();
  return section;
}
