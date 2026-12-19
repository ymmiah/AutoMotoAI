// @ts-check
// Settings > AI providers (MEW-02): provider order, drag reorder, tests and
// the keys-for-this-tab form handling.
import { $, $$, h, frag, iconNode, statusPillNode, recPillNode } from "./app-dom.js";
import { state, keys, GIT_KEY_IDS } from "./app-state.js";

/** @param {any} ctx late-bound helpers (api, toast, saveSetting, refreshStatus, provAboutNode) @returns {any} */

export function createSettingsProviders(ctx) {
  const api = (...a) => ctx.api(...a);
  const toast = (...a) => ctx.toast(...a);
  const saveSetting = (...a) => ctx.saveSetting(...a);
  const refreshStatus = (...a) => ctx.refreshStatus(...a);
  const provAboutNode = (...a) => ctx.provAboutNode(...a);
  /** @param {any} s settings @param {any} st status */
  function wireProviders(s, st) {
      const all = st.providers.map((p) => p.id);
      const pOf = (id) => st.providers.find((x) => x.id === id);
      const LOCALS = ["local", "ollama", "custom"];
      const ready = (p) => p.configured || p.id === "local";
      // Default order = the recommendation: AI on this computer, then free providers you added, then your others
      const tier = (p) => (LOCALS.includes(p.id) ? 0 : p.configured && p.free_tier ? 1 : p.configured ? 2 : 3);
      const PREF = ["gemini", "groq", "openrouter"];
      const prefIx = (x) => (PREF.includes(x) ? PREF.indexOf(x) : 9);
      const recommendedOrder = () => [...all].sort((x, y) => tier(pOf(x)) - tier(pOf(y)) || prefIx(x) - prefIx(y) || all.indexOf(x) - all.indexOf(y));
      let order = s.provider_order?.length ? [...s.provider_order] : recommendedOrder();
      order = [...order.filter((x) => all.includes(x)), ...all.filter((x) => !order.includes(x))];
      const TESTS_KEY = "mewlith_provider_tests";
      const tests = (() => { try { return JSON.parse(localStorage.getItem(TESTS_KEY) || "{}"); } catch { return {}; } })();
      const saveTests = () => { try { localStorage.setItem(TESTS_KEY, JSON.stringify(tests)); } catch { /* private mode */ } };
      const ago = (t) => { const m = Math.round((Date.now() - t) / 60000); return m < 1 ? "just now" : m < 60 ? m + " min ago" : m < 1440 ? Math.round(m / 60) + " h ago" : new Date(t).toLocaleDateString(); };
      const statusOf = (p) => {
        const t = tests[p.id];
        if (!ready(p)) return { k: "nokey", label: "No key" };
        if (p.id === "local" && !p.configured) return { k: "nokey", label: "No model yet" };
        if (t && !t.ok) return { k: "error", label: "Error" };
        return { k: "ready", label: t?.ok ? "Ready" : "Ready (not tested)" };
      };
      const rowNode = (id, i, n) => {
        const p = pOf(id); const stt = statusOf(p); const test = tests[id];
        const last = test ? h("span", { class: "prov-last" + (test.ok ? "" : " bad"), title: test.msg || "" },
          `${test.ok ? "Passed" : "Failed"} ${ago(test.at)}${test.msg ? ": " + String(test.msg).slice(0, 80) : ""}`) : null;
        const act = p.id === "local" && !p.configured
          ? h("button", { class: "btn sm", dataset: { gotoSet: "offline" } }, "Set up")
          : h("button", { class: "btn sm", dataset: { ptest: id }, title: `Send one tiny request to ${p.label}` }, "Test");
        const moveBtn = (dataset, ico, label, disabled) =>
          h("button", { class: "icon-btn sm", dataset, "aria-label": label, disabled }, iconNode(ico));
        return h("div", { class: "order-item prov-row", role: "listitem", dataset: { pid: id } },
          h("span", { class: "drag-h", title: "Drag to reorder", "aria-hidden": "true" }, "⋮⋮"),
          h("span", "n", String(i + 1)),
          h("span", { class: `prov-dot ${stt.k}`, role: "img", "aria-label": stt.label, title: stt.label }),
          h("span", "nm",
            h("span", "prov-title", h("span", "prov-name", p.label), recPillNode(p),
              h("span", `prov-state ${stt.k}`, stt.label)),
            provAboutNode(p.id), last),
          h("span", "prov-act", act),
          moveBtn({ u: i }, "up", `Move ${p.label} up`, i === 0),
          moveBtn({ d: i }, "down", `Move ${p.label} down`, i === n - 1));
      };
      const drawOrder = () => {
        const main = order.filter((id) => ready(pOf(id))), more = order.filter((id) => !ready(pOf(id)));
        $("#orderList").replaceChildren(...(main.length ? main.map((id, i) => rowNode(id, i, main.length))
          : [h("p", "muted small", "No provider is ready yet. Set up Offline AI or add a free key above.")]));
        $("#moreList").replaceChildren(...(more.length ? more.map((id) => {
          const p = pOf(id);
          return h("div", "order-item prov-row prov-more-row",
            h("span", { class: "prov-dot nokey", "aria-hidden": "true" }),
            h("span", "nm",
              h("span", "prov-title", h("span", "prov-name", p.label), recPillNode(p),
                h("span", "prov-state nokey", "No key")),
              provAboutNode(p.id)),
            h("span", "prov-act", h("button", { class: "btn sm", dataset: { addkey: id } }, "Add key")));
        }) : [h("p", "muted small", "Every provider has a key.")]));
        $("#provMore summary").textContent = `Add more providers (${more.length})`;
        const move = (from, to) => { const ids = main.slice(); const [x] = ids.splice(from, 1); ids.splice(to, 0, x); order = [...ids, ...more]; drawOrder(); };
        $$("#orderList [data-u]").forEach((b) => b.onclick = () => move(+b.dataset.u, +b.dataset.u - 1));
        $$("#orderList [data-d]").forEach((b) => b.onclick = () => move(+b.dataset.d, +b.dataset.d + 1));
        $$("#orderList [data-ptest]").forEach((b) => b.onclick = () => testProvider(b.dataset.ptest, b));
        $$("#orderList [data-goto-set]").forEach((b) => b.onclick = (e) => { e.preventDefault(); $(`[data-set="${b.dataset.gotoSet}"]`)?.click(); });
        $$("#moreList [data-addkey]").forEach((b) => b.onclick = () => { const f = $(`#freeBody [data-free="${b.dataset.addkey}"] .free-key`) || $(`#keyForm input[name="${b.dataset.addkey}"]`); f?.scrollIntoView({ block: "center" }); f?.focus(); });
        // drag to reorder (pointer events: mouse, touch and pen, in every web view)
        $$("#orderList .drag-h").forEach((hnd) => hnd.addEventListener("pointerdown", (ev) => {
          if (ev.button !== 0) return; ev.preventDefault();
          const rowEl = hnd.closest(".prov-row"); const rows = $$("#orderList .prov-row"); const from = rows.indexOf(rowEl);
          let to = from; rowEl.classList.add("dragging"); hnd.setPointerCapture?.(ev.pointerId);
          const mv = (m) => {
            const below = rows.filter((r) => r !== rowEl && m.clientY > r.getBoundingClientRect().top + r.getBoundingClientRect().height / 2).length;
            to = Math.max(0, Math.min(rows.length - 1, below));
            rows.forEach((r, k) => { r.classList.toggle("drop-above", to < from && k === to); r.classList.toggle("drop-below", to > from && k === to); });
          };
          const up = () => { hnd.removeEventListener("pointermove", mv); hnd.removeEventListener("pointerup", up); hnd.removeEventListener("pointercancel", up); if (to !== from) move(from, to); else drawOrder(); };
          hnd.addEventListener("pointermove", mv); hnd.addEventListener("pointerup", up); hnd.addEventListener("pointercancel", up);
        }));
      };
      const testProvider = async (id, b) => {
        const label = b?.textContent; if (b) { b.disabled = true; b.textContent = "Testing…"; }
        let ok = false, msg = "";
        try {
          if (id === "local") {
            const loc = await api("/api/local"); const model = loc.gguf?.selected;
            if (!model) throw new Error("No offline model is chosen yet. Pick one in Settings > Offline AI.");
            const t = await api("/api/local/test", { model, engine: "gguf" });
            ok = !!t.ok; msg = ok ? `answered in ${t.seconds ?? "?"} s${t.tokens_per_s ? `, ${t.tokens_per_s} tokens/s` : ""}` : "the offline model did not answer";
          } else {
            const rep = await api("/api/doctor", { keys: keys(), only: id });
            const p = rep.providers?.[0];
            if (!p) throw new Error("No key for this provider yet.");
            ok = !!p.working?.length; msg = ok ? `works: ${p.working.slice(0, 2).join(", ")}` : `${p.key_ok === false ? "key rejected" : "no model answered"}. ${rep.hints?.[0] || ""}`;
          }
        } catch (err) { ok = false; msg = err.message; }
        tests[id] = { ok, msg, at: Date.now() }; saveTests();
        if (b) { b.disabled = false; b.textContent = label; }
        drawOrder();
        return ok;
      };
      drawOrder();
      $("#testAll").onclick = async (e) => {
        const btn = e.currentTarget; btn.disabled = true; const out = $("#testAllOut");
        const ids = order.filter((id) => ready(pOf(id)) && !(id === "local" && !pOf(id).configured));
        let pass = 0;
        for (const [k, id] of ids.entries()) { out.textContent = `Testing ${pOf(id).label} (${k + 1} of ${ids.length})…`; if (await testProvider(id)) pass += 1; }
        out.textContent = ids.length ? `Test all: ${pass} passed, ${ids.length - pass} failed` : "Nothing to test yet.";
        btn.disabled = false;
      };
      $("#orderSave").onclick = async () => { if (await saveSetting({ provider_order: order })) toast("Provider order saved"); };
      $("#orderRecommended").onclick = async () => {
        const next = recommendedOrder();
        if (await saveSetting({ provider_order: next })) { order = next; drawOrder(); toast("Recommended order applied and saved: Offline AI, then your free providers, then the others"); }
      };
      $("#orderReset").onclick = async () => { if (await saveSetting({ provider_order: [] })) { order = recommendedOrder(); drawOrder(); toast("Back to the default order (the recommended one)"); } };
      const STATE_LABEL = { ok: "answers", busy: "rate-limited (works)", missing: "404 not available", key: "key rejected", error: "error" };
      if ($("#doctorRun")) $("#doctorRun").onclick = async (e) => {
        const btn = e.currentTarget, out = $("#doctorOut"); btn.disabled = true; out.replaceChildren(h("span", "muted", "Testing… (one tiny request per model)"));
        try {
          const rep = await api("/api/doctor", { keys: keys() });
          if (!rep.configured) { out.replaceChildren(h("span", "muted", "No keys configured yet.")); return; }
        out.replaceChildren(
          ...rep.providers.flatMap((p) => [
            h("p", { style: "margin:8px 0 4px" }, h("b", null, p.label),
              p.key_ok === false ? frag(" ", statusPillNode("key rejected")) : null),
            ...p.models.map((m) => h("div", "order-item",
              h("span", "nm", h("code", null, m.model), " ",
                h("span", { class: "muted", style: "font-size:12px" }, m.roles.join(", "))),
              h("span", m.ok ? "" : "muted", iconNode(m.ok ? "check" : "x"),
                ` ${STATE_LABEL[m.state] || m.state}${m.status && !m.ok ? " (" + m.status + ")" : ""}`))),
          ]),
          ...(rep.hints.length ? [
            h("p", { style: "margin:10px 0 4px" }, h("b", null, "Suggestions")),
            h("ul", { style: "margin:0;padding-left:18px" },
              rep.hints.map((hint) => h("li", null, h("code", { style: "white-space:normal" }, hint)))),
          ] : []));
        } catch (err) { out.replaceChildren(h("span", "bad", err.message)); }
        finally { btn.disabled = false; }
      };
      $("#keyForm").onsubmit = async (e) => {
        e.preventDefault();
        const obj = {}; for (const [n, v] of new FormData(e.target)) if (String(v).trim() && !GIT_KEY_IDS.includes(n)) obj[n] = String(v).trim();
        sessionStorage.setItem("mewlith_keys", JSON.stringify(obj));
        await refreshStatus(); toast(Object.keys(obj).length ? "Keys set for this tab only" : "No keys entered");
      };

  }

  return { wireProviders };
}
