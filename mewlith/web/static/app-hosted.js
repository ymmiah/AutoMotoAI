// @ts-check
// Hosted (multi-user) mode (MEW-02): usage meter, account and admin pages.
import * as shell from "./shell.js";
import { $, $$, h, frag, iconNode, fillTable, statusPillNode, optionNode } from "./app-dom.js";
import { state, PAGES, BRAND_SHORT, HOSTED } from "./app-state.js";

/** @param {any} ctx late-bound helpers (api, toast, page, confirmDialog, promptDialog, copyText, timeAgo) @returns {any} */

export function createHosted(ctx) {
  const api = (...a) => ctx.api(...a);
  const toast = (...a) => ctx.toast(...a);
  const page = (...a) => ctx.page(...a);
  const confirmDialog = (...a) => ctx.confirmDialog(...a);
  const promptDialog = (...a) => ctx.promptDialog(...a);
  const copyText = (...a) => ctx.copyText(...a);
  const timeAgo = (...a) => ctx.timeAgo(...a);
  // ---------------------------------------------------------------- hosted mode: usage meter, account, admin
  const fmtMin = (m) => m == null ? "∞" : m >= 60 ? `${Math.floor(m / 60)}h ${Math.round(m % 60)}m` : `${Math.max(0, Math.round(m * 10) / 10)} min`;
  const untilText = (ts) => { const s = Math.max(0, ts - Date.now() / 1000); return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`; };
  const resetText = (ts) => new Date(ts * 1000).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" });
  function limitText(q) { return `Usage limit reached: ${q.reason || "no time left"}. It resets ${resetText(q.resets_at)} (in ${untilText(q.resets_at)}).`; }
  function limitCard(detail) {
    const q = detail.quota || {};
    const box = document.createElement("div");
    box.className = "limit-card"; box.setAttribute("role", "alert");
    box.append(
      h("div", "limit-icon", iconNode("clock")),
      h("div", null,
        h("h3", null, "You've reached your usage limit"),
        h("p", null, `${q.reason ? q.reason.charAt(0).toUpperCase() + q.reason.slice(1) : "No time left"}. Your allowance resets `,
          h("b", null, resetText(q.resets_at)), ` (in ${untilText(q.resets_at)}).`),
        h("div", { class: "meter big", "aria-hidden": "true" }, h("span", { style: "width:100%" })),
        h("p", "muted small", `Used ${fmtMin(q.used_minutes)} of ${fmtMin(q.allowance_minutes)}${q.bonus_minutes ? ` (incl. ${fmtMin(q.bonus_minutes)} bonus)` : ""}. Need more? Ask the admin for bonus time.`)));
    ($("#thread") || $("#view")).appendChild(box);
    box.scrollIntoView({ block: "end", behavior: "smooth" });
  }
  async function refreshMe() {
    if (!HOSTED) return;
    try { const d = await api("/api/me"); state.me = d.user; state.quota = d.quota; state.limits = d.limits; } catch { return; }
    shell.setAvatar(state.me?.display_name || state.me?.username || "");
    drawMeter();
  }
  function drawMeter() {
    const box = $("#usageMeter"); if (!box || !state.quota) return;
    const q = state.quota;
    if (q.unlimited) {
      box.replaceChildren(h("div", "meter-row",
        h("span", null, iconNode("clock"), " Unlimited"), h("span", "muted", state.me?.role || "")));
      return;
    }
    const pct = q.allowance_minutes > 0 ? Math.min(100, (q.used_minutes / q.allowance_minutes) * 100) : 100;
    box.className = "usage" + (q.blocked ? " out" : pct > 80 ? " low" : "");
    box.replaceChildren(
      h("div", "meter-row",
        h("span", null, iconNode("clock"), " " + (q.blocked ? "Limit reached" : `${fmtMin(q.left_minutes)} left`)),
        h("span", "muted", `resets in ${untilText(q.resets_at)}`)),
      h("div", { class: "meter", role: "progressbar", "aria-label": "Usage today", "aria-valuemin": "0",
        "aria-valuemax": "100", "aria-valuenow": String(Math.round(pct)) }, h("span", { style: `width:${pct}%` })),
      h("div", "meter-row muted", h("span", null,
        `${fmtMin(q.used_minutes)} of ${fmtMin(q.allowance_minutes)}${q.bonus_minutes ? ` · +${fmtMin(q.bonus_minutes)} bonus` : ""}`)));
  }
  async function logout() { try { await api("/api/auth/logout", {}); } catch { /* ignore */ } location.replace("/"); }
  function setupHosted() {
    document.body.classList.add("hosted");
    ["routines", "settings", "developer"].forEach((p) => { const a = $(`.nav a[data-page="${p}"]`); if (a) a.remove(); });
    const nav = $(".nav");
    const navLink = (pg, ico, label) => h("a", { href: `#/${pg}`, dataset: { page: pg } },
      h("span", null, iconNode(ico)), label);
    const links = [navLink("account", "user", "Account")];
    if (state.me?.role === "admin") links.push(navLink("admin", "shield", "Admin"));
    const help = $("#helpLink");
    if (help) help.before(...links); else nav.append(...links);
    $(".side-foot").before(h("div", { class: "usage", id: "usageMeter", "aria-live": "polite" }));
    $(".side-foot").prepend(
      h("button", { class: "linkish", id: "logoutBtn" }, `Sign out ${state.me?.username || ""}`), " · ");
    $("#logoutBtn").onclick = logout;
    drawMeter();
    setInterval(refreshMe, 30000);
  }

  PAGES.account = async () => {
    await refreshMe();
    const q = state.quota || {}, u = state.me || {};
    const card = (ico, title, ...children) => h("div", "card", h("h3", null, iconNode(ico), " " + title), ...children);
    const root = page("Account",
      frag("Signed in as ", h("b", null, u.username), ` (${u.role}). Your chats, memory and files are private to you.`),
      frag(
        card("clock", "Usage this period", h("div", { id: "acctMeter" }),
          h("p", "muted small",
            "Usage time counts while the AI is working for you (model replies and tool runs), not while you read, type or approve. " +
            `It resets ${resetText(q.resets_at)}.${q.request_cap ? ` Request cap: ${q.requests}/${q.request_cap}.` : ""}` +
            (q.token_cap ? ` Token cap (estimated): ${q.tokens.toLocaleString()}/${q.token_cap.toLocaleString()}.` : ""))),
        card("folder", "Limits", h("p", "muted small",
          `Uploads up to ${state.limits?.max_upload_mb} MB · storage ${state.limits?.storage_mb} MB · ${state.limits?.max_tasks} runs at a time. ` +
          "On this shared server the agent can research the web and work on Office, archive and data files in your own workspace. It can't run shell commands or control a computer.")),
        card("wrench", "Advanced (for developers)",
          h("p", "muted small", `${BRAND_SHORT} picks the right tools and skills for each task by itself. Look under the hood here.`),
          h("div", "row",
            h("a", { class: "btn sm", href: "#/tools" }, iconNode("wrench"), " Tools"),
            h("a", { class: "btn sm", href: "#/skills" }, iconNode("book"), " Skills"))),
        card("monitor", "My devices",
          h("p", "muted small", "Apps (Windows, Mac, Linux, phone, VS Code) and browsers signed in to this account. They all see the same chats, files and usage time. Sign out any you don't recognise."),
          h("div", "tbl-wrap", h("table", { class: "tbl small", id: "devList" }))),
        card("lock", "Change password",
          h("form", { id: "pwForm", class: "stack" },
            h("input", { class: "input", type: "password", name: "current", placeholder: "Current password", autocomplete: "current-password", required: true }),
            h("input", { class: "input", type: "password", name: "new", placeholder: "New password (12+ characters, not a common one)", autocomplete: "new-password", required: true }),
            h("div", "row", h("button", "btn primary", "Change password"))))));
    const m = $("#usageMeter"); if (m) $("#acctMeter").replaceChildren(...[...m.childNodes].map((n) => n.cloneNode(true)));
    const loadDevices = async () => {
      let d; try { d = await api("/api/devices"); } catch { return; }
      const box = $("#devList"); if (!box) return;
      fillTable(box, ["Device", "Signed in", "Last used", ""], d.devices.map((x) => h("tr", null,
        h("td", null, h("b", null, x.name), x.id === d.current ? frag(" ", h("span", "pill on", "this one")) : null,
          h("div", "muted small", (x.kind === "app" ? `${x.platform || "app"} app` : "browser") + (x.last_ip ? ` · ${x.last_ip}` : ""))),
        h("td", "muted small", timeAgo(x.created)),
        h("td", "muted small", timeAgo(x.last_seen)),
        h("td", null, x.id === d.current ? null
          : h("button", { class: "btn sm danger", dataset: { dev: x.id, name: x.name } }, "Sign out")))),
        "No other devices.");
      $$("[data-dev]", box).forEach((b) => b.onclick = async () => {
        if (!(await confirmDialog(`Sign out "${b.dataset.name}"? It will need the password again.`, { ok: "Sign out" }))) return;
        try { await api(`/api/devices/${b.dataset.dev}`, undefined, "DELETE"); toast("Signed out"); loadDevices(); } catch (err) { toast(err.message, "bad"); }
      });
    };
    loadDevices();
    $("#pwForm", root).onsubmit = async (e) => {
      e.preventDefault(); const f = new FormData(e.target);
      try { await api("/api/auth/password", { current: f.get("current"), new: f.get("new") }); toast("Password changed - other sessions and apps were signed out"); setTimeout(() => location.reload(), 900); }
      catch (err) { toast(err.message, "bad"); }
    };
  };

  PAGES.admin = async () => {
    if (state.me?.role !== "admin") { page("Admin", "Admins only.", ""); return; }
    const card = (ico, title, ...children) => h("div", "card", h("h3", null, iconNode(ico), " " + title), ...children);
    const tbl = (id, cls = "tbl small") => h("div", "tbl-wrap", h("table", { class: cls, id }));
    const field = (label, input) => h("label", null, label, input);
    const root = page("Admin", "Users, usage limits, bonus time, invites and the audit log for this hosted server.", frag(
      card("settings", "Defaults", h("form", { id: "admSet", class: "grid-form" })),
      card("user", "Users", tbl("admUsers", "tbl"),
        h("details", "mt", h("summary", null, "Add a user"),
          h("form", { id: "admNew", class: "grid-form" },
            h("input", { class: "input", name: "username", placeholder: "username", required: true }),
            h("input", { class: "input", name: "password", type: "password", placeholder: "temporary password (10+)", required: true, autocomplete: "new-password" }),
            h("input", { class: "input", name: "quota", type: "number", min: "0", step: "1", placeholder: "minutes (blank = default)" }),
            h("select", { class: "input", name: "role" }, optionNode("user", "user"), optionNode("admin", "admin")),
            h("button", "btn primary", "Create")))),
      card("key", "Invite codes",
        h("form", { id: "admInv", class: "grid-form" },
          field("Label", h("input", { class: "input", name: "label", placeholder: "e.g. classmates" })),
          field("Uses", h("input", { class: "input", name: "uses", type: "number", min: "1", max: "1000", value: "5" })),
          field("Valid for (days)", h("input", { class: "input", name: "days", type: "number", min: "1", max: "365", value: "7" })),
          h("button", "btn primary", "Create invite")),
        h("div", { id: "admCode" }), h("div", { id: "admInvites", class: "muted small" })),
      card("monitor", "Signed-in apps",
        h("p", "muted small", "Every app signed in to this server. Sign one out if a device is lost or someone shouldn't have it."),
        tbl("admDevices")),
      card("activity", "Usage log", tbl("admUsage")),
      card("shield", "Audit log", tbl("admAudit"))));
    const ts = (t) => new Date(t * 1000).toLocaleString([], { dateStyle: "short", timeStyle: "short" });
    const load = async () => {
      const [u, inv, us, au, dv] = await Promise.all([api("/api/admin/users"), api("/api/admin/invites"), api("/api/admin/usage?limit=40"), api("/api/admin/audit?limit=40"), api("/api/admin/devices")]);
      fillTable($("#admDevices"), ["User", "Device", "Last used", ""], dv.devices.map((x) => h("tr", null,
        h("td", null, x.user),
        h("td", null, h("b", null, x.name),
          h("div", "muted small", `${x.platform || "app"}${x.last_ip ? ` · ${x.last_ip}` : ""} · since ${ts(x.created)}`)),
        h("td", "muted small", timeAgo(x.last_seen)),
        h("td", null, h("button", { class: "btn sm danger", dataset: { adev: x.id, name: `${x.user} / ${x.name}` } }, "Sign out")))),
        "No apps signed in yet.");
      $$("[data-adev]", root).forEach((b) => b.onclick = async () => {
        if (!(await confirmDialog(`Sign out ${b.dataset.name}?`, { ok: "Sign out" }))) return;
        try { await api(`/api/admin/devices/${b.dataset.adev}`, undefined, "DELETE"); toast("Device signed out"); load(); } catch (err) { toast(err.message, "bad"); }
      });
      const st = u.settings;
      const numField = (label, name, value, extra = {}) =>
        h("label", null, label, h("input", { class: "input", name, type: "number", value, ...extra }));
      $("#admSet").replaceChildren(
        numField("Default minutes / period", "default_quota_minutes", st.default_quota_minutes, { min: "0", step: "1" }),
        h("label", null, "Period", h("select", { class: "input", name: "period_days" },
          optionNode("1", "daily", st.period_days == 1 ? { selected: true } : {}),
          optionNode("7", "weekly", st.period_days == 7 ? { selected: true } : {}))),
        numField("Resets at (UTC hour)", "reset_hour", st.reset_hour, { min: "0", max: "23" }),
        h("label", null, "Sign-up", h("select", { class: "input", name: "signup" },
          ["open", "invite", "closed"].map((m) => optionNode(m, m, st.signup === m ? { selected: true } : {})))),
        numField("AI requests cap (0 = none)", "default_request_cap", st.default_request_cap, { min: "0" }),
        numField("Storage per user (MB)", "storage_mb", st.storage_mb, { min: "0" }),
        h("button", "btn primary", "Save defaults"));
      fillTable($("#admUsers"), ["User", "Status", "Used / allowance", "Resets", "Actions"], u.users.map((x) => {
        const q = x.quota; const pct = q.unlimited ? 0 : Math.min(100, q.allowance_minutes ? q.used_minutes / q.allowance_minutes * 100 : 100);
        const act = (a, label, cls = "btn sm") => h("button", { class: cls, dataset: { a } }, label);
        return h("tr", { dataset: { id: x.id, name: x.username } },
          h("td", null, h("b", null, x.username),
            h("div", "muted small", x.role + (x.running_tasks ? ` · ${x.running_tasks} running` : "") + (x.last_login ? ` · seen ${timeAgo(x.last_login)}` : ""))),
          h("td", null, statusPillNode(x.status === "active" ? (q.blocked ? "limit" : "active") : "suspended")),
          h("td", null,
            q.unlimited ? "unlimited" : frag(`${fmtMin(q.used_minutes)} / ${fmtMin(q.allowance_minutes)}`,
              q.bonus_minutes ? h("span", "muted", ` (+${fmtMin(q.bonus_minutes)})`) : null),
            q.unlimited ? null : h("div", "meter sm" + (q.blocked ? " out" : ""), h("span", { style: `width:${pct}%` })),
            h("div", "muted small", `${x.quota_minutes == null ? "default quota" : `custom ${x.quota_minutes} min`} · ${q.requests} requests`)),
          h("td", "muted small", untilText(q.resets_at)),
          h("td", "actions", act("bonus", "+ Bonus"), act("quota", "Quota"), act("reset", "Reset"),
            x.id === state.me.id ? null : frag(
              act(x.status === "active" ? "suspend" : "unsuspend", x.status === "active" ? "Suspend" : "Unsuspend"),
              act("delete", "Delete", "btn sm danger"))));
      }));
      $("#admInvites").replaceChildren(...(inv.invites.length
        ? ["Active invites: ", ...inv.invites.flatMap((i, ix) => [
            ...(ix ? [" · "] : []),
            `${i.label} (${i.uses_left} left, until ${ts(i.expires)}) `,
            h("button", { class: "linkish", dataset: { inv: i.id } }, "revoke")])]
        : ["No active invites."]));
      fillTable($("#admUsage"), ["When", "User", "Kind", "Seconds", "Detail"], us.usage.map((r) => h("tr", null,
        h("td", null, ts(r.ts)), h("td", null, r.user), h("td", null, r.kind),
        h("td", null, String(r.seconds)), h("td", null, r.detail))), "No usage yet.");
      fillTable($("#admAudit"), ["When", "Who", "Action", "Target", "Detail"], au.audit.map((r) => h("tr", null,
        h("td", null, ts(r.ts)), h("td", null, r.actor), h("td", null, r.action),
        h("td", null, r.target), h("td", "muted", r.detail))));
      $$("[data-inv]", root).forEach((b) => b.onclick = async () => { await api(`/api/admin/invites/${b.dataset.inv}`, undefined, "DELETE"); toast("Invite revoked"); load(); });
    };
    $("#admSet").onsubmit = async (e) => {
      e.preventDefault(); const f = new FormData(e.target);
      const body = { default_quota_minutes: +f.get("default_quota_minutes"), period_days: +f.get("period_days"), reset_hour: +f.get("reset_hour"), signup: f.get("signup"), default_request_cap: +f.get("default_request_cap"), storage_mb: +f.get("storage_mb") };
      try { await api("/api/admin/settings", body, "PUT"); toast("Defaults saved"); load(); refreshMe(); } catch (err) { toast(err.message, "bad"); }
    };
    $("#admNew").onsubmit = async (e) => {
      e.preventDefault(); const f = new FormData(e.target);
      try { await api("/api/admin/users", { username: f.get("username"), password: f.get("password"), role: f.get("role"), quota_minutes: f.get("quota") === "" ? null : +f.get("quota") }); e.target.reset(); toast("User created. They must choose a new password when they sign in."); load(); }
      catch (err) { toast(err.message, "bad"); }
    };
    $("#admInv").onsubmit = async (e) => {
      e.preventDefault(); const f = new FormData(e.target);
      try {
        const r = await api("/api/admin/invites", { label: f.get("label"), uses: +f.get("uses"), days: +f.get("days") });
        const link = `${location.origin}/?invite=${encodeURIComponent(r.code)}`;
        $("#admCode").replaceChildren(h("div", "note ok", "Invite code (shown once): ", h("code", null, r.code),
          " · link: ", h("code", null, link), " ", h("button", { class: "btn sm", id: "cpInv" }, "Copy link")));
        $("#cpInv").onclick = (ev) => copyText(link, ev.currentTarget); load();
      } catch (err) { toast(err.message, "bad"); }
    };
    $("#admUsers").onclick = async (e) => {
      const b = e.target.closest("button[data-a]"); if (!b) return;
      const tr = b.closest("tr"), id = tr.dataset.id, name = tr.dataset.name, a = b.dataset.a;
      try {
        if (a === "bonus") {
          const v = await promptDialog(`Bonus minutes for ${name} (until the period ends)`, "30", { ok: "Give bonus" });
          if (!v) return; await api(`/api/admin/users/${id}/bonus`, { minutes: +v }); toast(`Gave ${name} ${v} bonus minutes`);
        } else if (a === "quota") {
          const v = await promptDialog(`Minutes per period for ${name} (number, "default" or "unlimited")`, "60", { ok: "Set quota" });
          if (!v) return;
          const body = v === "unlimited" ? { unlimited: true } : v === "default" ? { default_quota: true, unlimited: false } : { quota_minutes: +v, unlimited: false };
          await api(`/api/admin/users/${id}`, body, "PATCH"); toast(`Quota for ${name} updated`);
        } else if (a === "reset") {
          await api(`/api/admin/users/${id}/reset`, {}); toast(`Usage reset for ${name}`);
        } else if (a === "suspend" || a === "unsuspend") {
          await api(`/api/admin/users/${id}`, { status: a === "suspend" ? "suspended" : "active" }, "PATCH"); toast(`${name} ${a}ed`);
        } else if (a === "delete") {
          if (!(await confirmDialog(`Delete ${name} and all their chats and files?`))) return;
          await api(`/api/admin/users/${id}`, undefined, "DELETE"); toast(`Deleted ${name}`);
        }
        load();
      } catch (err) { toast(err.message, "bad"); }
    };
    await load();
  };

  return { refreshMe, drawMeter, setupHosted, limitCard, limitText };
}
