// @ts-check
// Settings panels (MEW-02): AI models, Free AI (Mewlith router) and
// Video & media. Dynamic content is built as DOM nodes (app-dom.js).
import { installCopyButtons } from "./copy.js";
import { createLangPicker } from "./lang-picker.js";
import { $, $$, h, frag, iconNode, optionNode } from "./app-dom.js";
import { state, HOSTED } from "./app-state.js";

/** @param {any} ctx late-bound helpers (api, toast, saveSetting, confirmDialog, publicLinkNode) @returns {any} */

export function createSettingsModels(ctx) {
  const api = (...a) => ctx.api(...a);
  const toast = (...a) => ctx.toast(...a);
  const saveSetting = (...a) => ctx.saveSetting(...a);
  const confirmDialog = (...a) => ctx.confirmDialog(...a);
  const publicLinkNode = (...a) => ctx.publicLinkNode(...a);
  const ACCENTS = ["#7C3AED", "#A78BFA", "#4da3ff", "#ff7ab6", "#ffb020", "#ff5d5d", "#22d3ee"];

  // ---------------------------------------------------------------- Settings > AI models
  // Which AI does each job (chat, assistant, video plan, pictures), where the AI on this computer listens, and a
  // custom OpenAI-compatible endpoint. Keys never come here: they stay in AI providers (this tab only).
  const AI_GROUPS = [["Ready to use", (p) => p.ready], ["On this computer or your own server", (p) => !p.ready && p.tier === 0],
    ["Free cloud tier (needs a free key)", (p) => !p.ready && p.tier === 1], ["Paid (needs a key)", (p) => !p.ready && p.tier === 2]];
  const AI_NEED = { agent: "tools", vision: "vision" };
  async function drawModels(tabKeys) {
    const box = $("#modelsBody"); if (!box) return;
    let cat, gate = { url: "http://localhost:3001/v1", model: "auto", configured: false, keychain: "" };
    try { cat = await api("/api/ai/catalog", { keys: tabKeys }); }
    catch (e) { box.removeAttribute("aria-busy"); box.className = ""; box.replaceChildren(h("p", "bad", `The AI list could not load: ${e.message}`)); return; }
    try { gate = { ...gate, ...(await api("/api/freellmapi")) }; } catch { /* the box still offers the default address */ }
    box.removeAttribute("aria-busy"); box.className = "";
    const P = cat.providers || [];
    const byId = Object.fromEntries(P.map((p) => [p.id, p]));
    const opts = (task, cur) => {
      const ok = P.filter((p) => !AI_NEED[task] || (p.capabilities || []).includes(AI_NEED[task]));
      return [optionNode("auto", "Automatic (with failover)", cur === "auto" ? { selected: true } : {}),
        ...AI_GROUPS.flatMap(([g, f]) => {
          const ps = ok.filter(f);
          return ps.length ? [h("optgroup", { label: g }, ps.map((p) =>
            optionNode(p.id, p.label + (p.ready ? "" : " - not set up"), p.id === cur ? { selected: true } : {})))] : [];
        })];
    };
    const pl = cat.planner || {};
    const plannerRow = !HOSTED && pl.engine ? h("div", "ai-planner", pl.ready || pl.installed
      ? frag(iconNode("check"), " Built-in planner ", h("b", null, pl.label), " is on this computer.")
      : frag(iconNode("cpu"), " Built-in planner: ", h("b", null, pl.label),
          ` (${pl.size_gb} GB, ${pl.licence}). Runs on this computer with no key or account. `,
          h("button", { type: "button", class: "btn sm", id: "plannerGet" }, iconNode("download"), " Download"))) : null;
    const field = (label, control) => h("label", "field", h("span", null, label), control);
    const textField = (label, id, placeholder, value, extra = {}) =>
      field(label, h("input", { class: "input", id, placeholder, value: value || "", spellcheck: "false", ...extra }));
    const job = (task, meta) => h("div", { class: "ai-job", dataset: { job: task } },
      h("div", "ai-job-name", h("b", null, meta.label),
        h("span", "set-hint", (meta.hint || "") + (meta.local_first ? " Tries AI on this computer first, then free cloud." : ""))),
      field("AI", h("select", { class: "input", dataset: { prov: "" }, "aria-label": `${meta.label}: AI` }, opts(task, meta.provider))),
      field("Model", frag(
        h("input", { class: "input", dataset: { model: "" }, list: `dl-${task}`, maxlength: "160", spellcheck: "false",
          placeholder: "The provider's default", value: meta.model || "", "aria-label": `${meta.label}: model` }),
        h("datalist", { id: `dl-${task}` }))),
      h("button", { type: "button", class: "btn sm ghost", dataset: { list: "" } }, iconNode("refresh"), " List models"),
      task === "video_script" ? plannerRow : null);
    const free = P.filter((p) => p.tier === 1);
    const btn = (id, ico, label, cls = "btn sm") =>
      h("button", { type: "button", class: cls, id }, ico ? iconNode(ico) : null, (ico ? " " : "") + label);
    box.replaceChildren(
      h("div", "ai-jobs", Object.entries(cat.tasks || {}).map(([task, m]) => job(task, m))),
      h("p", "set-hint", "Pictures, clips, voices, music, captions and the AI label for Make a video are in ",
        h("a", { href: "#", dataset: { gotoSet: "providers" } }, "AI providers > Video & media"), "."),
      h("div", "row", btn("jobsSave", "check", "Save choices", "btn primary sm"), btn("jobsAuto", null, "Reset to defaults", "btn ghost sm"),
        h("span", "muted small", "Defaults: the video plan uses the built-in AI on this computer; everything else is Automatic.")),
      HOSTED ? null : frag(
        h("h4", null, "AI on this computer"),
        h("p", "set-hint", "Leave empty for the usual addresses. Only addresses on this computer or your home network are accepted."),
        h("div", "ai-custom",
          textField("Ollama", "ollamaUrl", "http://127.0.0.1:11434", state.settings?.ollama_url),
          textField("LM Studio, llama.cpp or another OpenAI-compatible server", "localUrl", "http://127.0.0.1:1234/v1", state.settings?.local_llm_url)),
        h("div", "row", btn("localSave", "check", "Save addresses"),
          h("button", { type: "button", class: "btn sm ghost", dataset: { check: "ollama" } }, "Test Ollama"),
          h("button", { type: "button", class: "btn sm ghost", dataset: { check: "local" } }, "Test local server")),
        h("pre", null, "ollama pull qwen3:8b"),
        h("pre", null, "llama-server -m ./model.gguf --port 8080")),
      h("h4", { id: "keylessTitle" }, "Free public AI (no sign-up, no API key)"),
      h("p", "set-hint", "Mewlith can answer with public anonymous providers, each with its own free allowance per internet address: Kilo AI Gateway, then OVH AI Endpoints, then LLM7.io, then AI Horde. If one is busy or rate-limited, the next one answers. They are only used when this is on, after your own providers and offline models, and never while Offline only is on. These public services may keep what you send, so do not send private information. Choose “Free Keyless” in the chat model menu to use them first."),
      h("label", { class: "set-row", for: "freeAiToggle" },
        h("input", { type: "checkbox", id: "freeAiToggle", checked: state.settings?.free_public_ai === true }),
        h("span", null, "Use free public AI")),
      h("ul", { class: "set-hint", id: "keylessList" },
        ...["kilo", "ovh", "llm7", "aihorde"].map((id) => {
          const p = byId[id];
          if (!p) return null;
          const models = (p.models || []).slice(0, 6).join(", ");
          return h("li", null, `${p.label}${models ? ": " + models : ""}`);
        }).filter(Boolean)),
      h("h4", { id: "freellmTitle" }, "FreeLLMApi"),
      h("p", "set-hint", "Connect a FreeLLMApi gateway. It speaks the OpenAI chat API. The key is saved in your password store, not in settings, and is never shown again."),
      h("div", { class: "ai-custom", id: "freellmBox" },
        textField("Base URL", "freellmUrl", "http://localhost:3001/v1", gate.url || "http://localhost:3001/v1"),
        textField("API key", "freellmKey", "freellmapi-...", "", { type: "password", autocomplete: "off" }),
        field("Model", frag(
          h("input", { class: "input", id: "freellmModel", list: "freellmModels", maxlength: "160", spellcheck: "false",
            placeholder: "auto", value: gate.model || "auto", "aria-label": "FreeLLMApi model" }),
          h("datalist", { id: "freellmModels" }, h("option", { value: "auto" }))))),
      h("div", "row",
        btn("freellmSave", "check", gate.configured ? "Update connection" : "Save connection", "btn primary sm"),
        btn("freellmModelsBtn", "refresh", "List models", "btn sm"),
        btn("freellmTest", null, "Test connection", "btn sm"),
        gate.configured ? btn("freellmRemove", null, "Remove", "btn sm ghost") : null,
        h("span", { class: "muted small", id: "freellmMsg", "aria-live": "polite" },
          gate.configured ? "Key saved" + (gate.keychain ? " in " + gate.keychain : "") + "." : "Not connected yet.")),
      h("h4", null, "Custom endpoint"),
      h("p", "set-hint", "Any OpenAI-compatible API, on this computer or online (https). Self-hosted gateways that speak the OpenAI API work here too. Put its key, if it needs one, in AI providers under Custom."),
      h("div", "ai-custom",
        textField("Base URL", "custUrl", "https://example.com/v1", cat.custom?.url),
        textField("Model", "custModel", "model-id", cat.custom?.model),
        textField("Name", "custLabel", "My server", cat.custom?.label, { maxlength: "60", spellcheck: null })),
      h("div", "row", btn("custSave", "check", "Save endpoint"), btn("custClear", null, "Remove", "btn sm ghost"),
        h("button", { type: "button", class: "btn sm ghost", dataset: { check: "custom" } }, "Test")),
      h("h4", null, "Free cloud AI"),
      h("ul", "ai-free", free.map((p) => h("li", null, h("b", null, p.label), " ",
        p.ready ? h("span", "pill ok", "ready") : publicLinkNode(p.signup_url, "Get a free key"),
        h("span", "set-hint", p.notes || "")))));
    const fillList = (row, models) => { row.querySelector("datalist").replaceChildren(...models.map((m) => optionNode(m, ""))); };
    $$(".ai-job", box).forEach((row) => {
      const sel = row.querySelector("[data-prov]");
      const seed = () => fillList(row, byId[sel.value]?.models || []);
      seed(); sel.onchange = seed;
      row.querySelector("[data-list]").onclick = async (e) => {
        if (sel.value === "auto") { toast("Pick an AI first"); return; }
        e.currentTarget.disabled = true;
        try {
          const r = await api("/api/ai/models", { provider: sel.value, keys: tabKeys });
          if (!r.ok) toast(r.error || "That AI did not answer", "bad");
          else { fillList(row, r.models || []); toast(`${(r.models || []).length} models from ${byId[sel.value]?.label || sel.value}`); }
        } catch (err) { toast(err.message, "bad"); } finally { e.currentTarget.disabled = false; }
      };
    });
    $$("[data-check]", box).forEach((b) => { b.onclick = async () => {
      b.disabled = true;
      try { const r = await api("/api/ai/models", { provider: b.dataset.check, keys: tabKeys }); toast(r.ok ? `Working: ${(r.models || []).length} models` : (r.error || "Not answering"), r.ok ? "" : "bad"); }
      catch (err) { toast(err.message, "bad"); } finally { b.disabled = false; }
    }; });
    $("#jobsSave", box).onclick = async () => {
      const out = { clip_method: cat.clip_method || "auto" };
      $$(".ai-job", box).forEach((row) => { out[row.dataset.job] = { provider: row.querySelector("[data-prov]").value, model: row.querySelector("[data-model]").value.trim() }; });
      if (await saveSetting({ ai_tasks: out })) { toast("AI choices saved"); drawModels(tabKeys); }
    };
    $("#jobsAuto", box).onclick = async () => { if (await saveSetting({ ai_tasks: null })) { toast("Back to the defaults"); drawModels(tabKeys); } };
    const fa = $("#freeAiToggle", box);
    if (fa) fa.onchange = async () => {
      if (await answerFreeAI(fa.checked)) toast(fa.checked ? "Free public AI is on" : "Free public AI is off");
      else fa.checked = !fa.checked;
    };
    const ls = $("#localSave", box);
    if (ls) ls.onclick = async () => { if (await saveSetting({ ollama_url: $("#ollamaUrl", box).value.trim() || null, local_llm_url: $("#localUrl", box).value.trim() || null })) { toast("Addresses saved"); drawModels(tabKeys); } };
    $("#custSave", box).onclick = async () => {
      const url = $("#custUrl", box).value.trim();
      if (await saveSetting({ custom_llm: url ? { url, model: $("#custModel", box).value.trim(), label: $("#custLabel", box).value.trim() } : null })) { toast("Endpoint saved"); drawModels(tabKeys); }
    };
    $("#custClear", box).onclick = async () => { if (await saveSetting({ custom_llm: null })) { toast("Endpoint removed"); drawModels(tabKeys); } };
    const freellmMsg = (text, bad) => { const el = $("#freellmMsg", box); if (!el) return; el.textContent = text; el.className = "muted small" + (bad ? " bad" : ""); };
    const freellmBody = () => ({ url: $("#freellmUrl", box).value.trim(), model: $("#freellmModel", box).value.trim() || "auto", key: $("#freellmKey", box).value.trim() });
    const fillFreellmModels = (models) => {
      const list = $("#freellmModels", box); if (!list) return;
      const ids = ["auto", ...(models || []).filter((m) => m && m !== "auto")];
      list.replaceChildren(...ids.map((m) => optionNode(m, "")));
    };
    $("#freellmSave", box).onclick = async () => {
      const body = freellmBody();
      freellmMsg("Saving…");
      try {
        await api("/api/freellmapi", body, "PUT");
        toast("FreeLLMApi saved");
        $("#freellmKey", box).value = "";
        if (typeof ctx.refreshStatus === "function") ctx.refreshStatus().catch(() => {});
        drawModels(tabKeys);
      } catch (err) {
        if (/session only/.test(err.message) && body.key && await confirmDialog("No password store was found. Use this key for this session only?", { ok: "Use for this session", danger: false })) {
          try { await api("/api/freellmapi", { ...body, session_only: true }, "PUT"); toast("Key kept until Mewlith closes"); $("#freellmKey", box).value = ""; if (typeof ctx.refreshStatus === "function") ctx.refreshStatus().catch(() => {}); drawModels(tabKeys); }
          catch (err2) { freellmMsg(err2.message, true); }
        } else freellmMsg(err.message, true);
      }
    };
    $("#freellmModelsBtn", box).onclick = async () => {
      const b = $("#freellmModelsBtn", box); b.disabled = true; freellmMsg("Listing models…");
      try {
        const r = await api("/api/freellmapi/models", freellmBody());
        if (!r.ok) freellmMsg(r.error || "Could not list models", true);
        else { fillFreellmModels(r.models); freellmMsg(`${(r.models || []).length} models`); }
      } catch (err) { freellmMsg(err.message, true); }
      finally { b.disabled = false; }
    };
    $("#freellmTest", box).onclick = async () => {
      const b = $("#freellmTest", box); b.disabled = true; freellmMsg("Testing…");
      try {
        const r = await api("/api/freellmapi/test", freellmBody());
        if (r.models) fillFreellmModels(r.models);
        freellmMsg(r.message || (r.ok ? "Connected" : "Not answering"), !r.ok);
      } catch (err) { freellmMsg(err.message, true); }
      finally { b.disabled = false; }
    };
    const freellmRemove = $("#freellmRemove", box);
    if (freellmRemove) freellmRemove.onclick = async () => {
      try { await api("/api/freellmapi/remove", {}); toast("FreeLLMApi removed"); if (typeof ctx.refreshStatus === "function") ctx.refreshStatus().catch(() => {}); drawModels(tabKeys); }
      catch (err) { freellmMsg(err.message, true); }
    };
    const pg = $("#plannerGet", box);
    if (pg) pg.onclick = async () => {
      pg.disabled = true;
      try {
        const r = await api("/api/director/storyboard/planner/install", {}); toast(r.message);
        for (let i = 0; i < 900 && pg.isConnected; i++) {
          await new Promise((ok) => setTimeout(ok, 2000));
          const st = await api("/api/director/storyboard/planner"); const j = st.job || {};
          pg.lastChild.textContent = j.state === "downloading" ? `Downloading ${j.percent || 0}%` : "Download";
          if (j.state === "error") throw new Error(j.error || "The download failed");
          if (st.installed) { toast("The built-in planner is ready"); break; }
        }
      } catch (err) { toast(err.message, "bad"); }
      drawModels(tabKeys);
    };
  }


  // ---------------------------------------------------------------- Settings > AI providers > Video & media
  // Every stage of Make a video (plan, pictures, clips, voices, clone, music, sound effects, captions, render, brand
  // mark, AI label): what can do it with its licence, where it runs, which key it needs, and a Test button.
  // ---------------------------------------------------------------- Free AI (Mewlith router)
  const FREE_Q = "Automatically switch to your next AI provider when one runs out or fails?";
  async function answerFailover(yes) {
    try { await api("/api/free/settings", { auto_failover: !!yes }); state.settings = { ...(state.settings || {}), auto_failover: !!yes, auto_failover_asked: true }; return true; }
    catch (e) { toast(e.message, "bad"); return false; }
  }
  function askFailoverOnce() {
    if (HOSTED || !state.settings || state.settings.auto_failover_asked !== false || $("#foAsk")) return;
    if (document.querySelector(".mi-intro")) { setTimeout(askFailoverOnce, 1500); return; }
    if (!state.providers) { setTimeout(askFailoverOnce, 1500); return; }
    if (state.providers.filter((p) => p.configured).length < 2) return; // only matters once there is a next provider to switch to
    const c = document.createElement("div"); c.id = "foAsk"; c.className = "fo-ask"; c.setAttribute("role", "region"); c.setAttribute("aria-label", "Automatic switching");
    c.append(
      h("p", null, h("b", null, FREE_Q)),
      h("p", "set-hint", "Only providers and keys you added are used, and a free provider never switches into a paid one unless you allow it. You can change this any time in Settings > AI providers > Free AI."),
      h("div", "fo-btns",
        h("button", { class: "btn primary", dataset: { fo: "1" } }, "Yes, switch automatically"),
        h("button", { class: "btn", dataset: { fo: "0" } }, "No, ask me first")));
    c.addEventListener("click", async (e) => { const b = (/** @type {any} */ (e.target)).closest("[data-fo]"); if (!b) return; if (await answerFailover(b.dataset.fo === "1")) { c.remove(); toast(b.dataset.fo === "1" ? "Automatic switching is on" : "Mewlith will ask before switching"); } });
    const hero = document.querySelector(".hero"); // inline on the home screen only: it never covers a workspace
    if (!hero) return;
    hero.appendChild(c);
  }
  // ---------------------------------------------------------------- Free public AI: asked once, never assumed
  // Public services (Kilo, OVH, LLM7, AI Horde) may keep what is sent, so Mewlith uses them only after a yes.
  async function answerFreeAI(yes) {
    try {
      state.settings = await api("/api/settings", { free_public_ai: !!yes }, "PUT");
      try { await ctx.refreshStatus(); } catch { /* the status line catches up on the next refresh */ }
      return true;
    } catch (e) { toast(e.message, "bad"); return false; }
  }
  function askFreeAIOnce() {
    if (HOSTED || !state.settings || $("#freeAiAsk")) return;
    if (state.settings.free_public_ai === true || state.settings.free_public_ai === false) return;
    if (document.querySelector(".mi-intro")) { setTimeout(askFreeAIOnce, 1500); return; }
    if (!state.providers) { setTimeout(askFreeAIOnce, 1500); return; }
    if (state.offline || state.providers.some((p) => p.configured)) return; // they already have AI of their own
    const c = document.createElement("div"); c.id = "freeAiAsk"; c.className = "fo-ask"; c.setAttribute("role", "region"); c.setAttribute("aria-label", "Free AI");
    c.append(
      h("p", null, h("b", null, "Start for free, with no sign-up?")),
      h("p", "set-hint", "Mewlith can answer using free public AI services. They may keep what you send, so please don't share anything private with them. You can change this any time in Settings > AI providers."),
      h("div", "fo-btns",
        h("button", { class: "btn primary", type: "button", dataset: { free: "1" } }, "Use free AI"),
        h("button", { class: "btn", type: "button", dataset: { free: "0" } }, "I'll set up my own")));
    c.addEventListener("click", async (e) => {
      const b = (/** @type {any} */ (e.target)).closest("[data-free]"); if (!b) return;
      const yes = b.dataset.free === "1";
      if (!(await answerFreeAI(yes))) return;
      c.remove();
      if (yes) toast("Free AI is on. Ask away.");
      else { toast("No problem. Add your own AI in Settings."); location.hash = "#/settings"; }
    });
    const hero = document.querySelector(".hero"); // inline on the home screen only: it never covers a workspace
    if (!hero) return;
    hero.appendChild(c);
  }
  // Settings > AI providers: one short line per provider saying what it is, what it is for and why you would
  // pick it. Every fact here comes from the provider registry (mewlith/providers.py notes) or the free-provider
  // catalogue (mewlith/data/free_providers.json). No prices or speed claims beyond what those files say.
  const PROVIDER_ABOUT = Object.freeze({
    local: "Built-in AI that runs on this computer (or a llama.cpp / LM Studio server you point it at). No key and no internet needed, and your chats stay on this computer. Pick it first for private, offline answers.",
    ollama: "Ollama installed on this computer. Free and private, works offline, no key. Pick it if you already run models in Ollama.",
    keyless: "Free Keyless tries public anonymous providers in order: Kilo, OVH, LLM7, AI Horde, Free.ai, Pollinations, APIsFreeLLM, flm, BlockRun, then mlvoca. No sign-up and no API key. They may log prompts, so do not send private information.",
    kilo: "Kilo AI Gateway's anonymous free models (kilo-auto/free and models ending in :free). No sign-up and no API key; free allowance per internet address. A public service that may log prompts.",
    ovh: "OVHcloud AI Endpoints anonymous tier. No sign-up and no API key; about 2 requests a minute per model, so Mewlith moves to another OVH model when one is rate-limited. May log prompts.",
    llm7: "LLM7.io anonymous turbo models, used with a placeholder key. No sign-up; free allowance per internet address. A public service that may log prompts.",
    aihorde: "AI Horde anonymous text workers run by volunteers. No sign-up and no API key. Requests wait in a volunteer queue. May log prompts.",
    freeai: "Free.ai anonymous OpenAI-compatible router (auto, auto-coding, auto-reasoning). No sign-up and no API key; free daily allowance per internet address. May log prompts.",
    pollinations: "Pollinations Classic anonymous tier (openai-fast). No sign-up and no API key; per-IP rate limit applies. May log prompts.",
    apisfreellm: "APIsFreeLLM anonymous endpoint (free-ai). No sign-up and no API key; free daily allowance per internet address. May log prompts.",
    flm: "Community-run flm anonymous router (auto). No sign-up and no API key; free daily allowance per internet address. May log prompts.",
    blockrun: "BlockRun anonymous free-tier models (billing_mode=free). No sign-up and no API key; per-IP hourly limit applies. May log prompts.",
    mlvoca: "mlvoca public Ollama-generate endpoint (deepseek-r1:1.5b and tinyllama). No sign-up and no API key. May log prompts.",
    freellmapi: "A FreeLLMApi gateway on this computer (or another OpenAI-compatible address you set). Default http://localhost:3001/v1, model auto. The key stays in your password store. Pick it in the chat model menu to use it for answers and assistant steps.",
    custom: "Any server that speaks the OpenAI chat API: LM Studio, llama.cpp, vLLM, LiteLLM or your own router. Set its address and model in AI models. Pick it to use a model you host yourself; many local servers need no key.",
    gemini: "Google's Gemini cloud API, with a free tier through AI Studio. Needs your own key; reads images and can call tools. A good free cloud choice, but the terms restrict unpaid-tier use, so read them first.",
    groq: "Groq's cloud API, with a free tier. Needs your own key; reads images and can call tools. A free cloud option for chat and agent steps.",
    openrouter: "OpenRouter's free (:free) models, which are rate-limited; openrouter/free picks a free model for you. Needs your own key. Chat and images only: it cannot call tools, so agent steps use another provider.",
    sambanova: "SambaNova's cloud API. Free tier only while no payment method is linked, with a daily request limit. Needs your own key; text only. Its preview models are for evaluation, not production, and not for commercial use.",
    nim: "NVIDIA's NIM cloud API, with free developer credits. Needs your own key; reads images and can call tools. The only cloud provider Mewlith's agent has been run live with.",
    cerebras: "Cerebras' cloud API. A trial, not a permanent free tier: trial credits come after adding a payment method and expire after 30 days. Needs your own key; text only.",
    mistral: "Mistral's cloud API. Paid: its free mode includes no API usage. Needs your own key; reads images and can call tools.",
    openai: "OpenAI's cloud API. Paid, used only if you add a key and allow paid providers. Reads images and can call tools.",
    claude: "Anthropic's Claude cloud API. Paid, used only if you add a key and allow paid providers. Reads images and can call tools.",
    zai: "Z.ai's GLM cloud API. Needs a Z.ai key. Mewlith defaults to the free Flash models (text, tools and a vision Flash); paid GLM models only if you set them yourself.",
    kimi: "Moonshot's Kimi cloud API. Needs a valid key, and usage may be billed. Reads images and can call tools.",
  });
  const provAboutNode = (id) => PROVIDER_ABOUT[id] ? h("span", "prov-about", PROVIDER_ABOUT[id]) : null;
  const freeAbout = (id) => PROVIDER_ABOUT[id] ? h("p", "prov-about free-about", PROVIDER_ABOUT[id]) : null;

  async function drawFree() {
    const box = $("#freeBody"); if (!box) return;
    let F;
    try { F = await api("/api/free/catalog", {}); }
    catch (e) { box.removeAttribute("aria-busy"); box.className = ""; box.replaceChildren(h("p", "bad", `Free AI could not load: ${e.message}`)); return; }
    box.removeAttribute("aria-busy"); box.className = "";
    const n = (x) => Number(x).toLocaleString();
    const lim = (l) => {
      const bits = [["rpm", "a minute"], ["rpd", "a day"], ["tpm", "tokens a minute"], ["tpd", "tokens a day"]].filter(([k]) => l?.[k]).map(([k, w]) => `${n(l[k])} ${k.startsWith("r") ? "requests " : ""}${w}`);
      return (bits.length ? bits.join(", ") + ". " : l?.verified ? "" : "Limits: unverified. ") + (l?.note || "");
    };
    const warn = (p) => h("span", { class: "pill" + (p.commercial === "no" || p.commercial === "restricted" ? " bad" : ""),
      title: p.commercial_note || "" },
      p.commercial === "no" ? "Not for commercial use"
        : p.commercial === "restricted" ? "Restricted: read the terms" : "Commercial use: check terms");
    const use = (p) => { const u = p.usage || {}, l = p.limits || {}; return `${n(u.requests || 0)}${l.verified && l.rpd ? " / " + n(l.rpd) : ""} requests today${u.limited ? `, ${u.limited} limit hits` : ""}`; };
    const freeBtn = (dataset, label, cls = "btn sm") => h("button", { class: cls, dataset }, label);
    const rows = F.providers.filter((p) => p.routable).map((p) => h("div", { class: "free-row", dataset: { free: p.id } },
      h("div", "free-head", h("b", null, p.name), " ",
        h("span", "pill" + (p.tier === "free" ? " ok" : ""), p.tier === "trial" ? "Trial" : "Free tier"), " ",
        warn(p), p.added ? frag(" ", h("span", "pill ok", "Key saved")) : null),
      freeAbout(p.id),
      h("p", "set-hint", lim(p.limits) + " " + (p.commercial_note || "") + " ",
        publicLinkNode(p.tos_url, "Terms"), " · ", publicLinkNode(p.source, "Source")),
      p.added
        ? frag(h("p", "free-use", "Usage: " + use(p)),
            h("div", "free-act", freeBtn({ freeTest: "" }, "Test"),
              freeBtn({ freeRemove: "" }, "Remove key", "btn sm danger"),
              h("span", { class: "free-msg", "aria-live": "polite" })))
        : h("div", "free-act", publicLinkNode(p.signup_url, "1. Get a free key"),
            h("input", { type: "password", class: "free-key", autocomplete: "off", spellcheck: "false",
              placeholder: "2. Paste your key", "aria-label": `${p.name} key` }),
            freeBtn({ freeTest: "" }, "3. Test"),
            freeBtn({ freeAdd: "" }, "Save", "btn sm primary"),
            h("span", { class: "free-msg", "aria-live": "polite" }))));
    const others = F.providers.filter((p) => !p.routable).map((p) => h("li", null,
      h("b", null, p.name), ` (${p.tier}): ${p.wired_note || p.commercial_note || ""} `, publicLinkNode(p.source, "Source")));
    const paid = (F.paid_candidates || []).map((p) => h("label", "chk paid-opt",
      h("input", { type: "checkbox", dataset: { paid: p.id }, checked: F.paid_allowed.includes(p.id) }),
      h("span", null, p.label)));
    const ev = (F.events || []).map((e) => h("li", null, `${new Date(e.at * 1000).toLocaleTimeString()}: ${e.message}`));
    const radio = (value, label) => h("label", "chk",
      h("input", { type: "radio", name: "foAuto", value, checked: F.auto_failover === (value === "1") }),
      h("span", null, label));
    box.replaceChildren(
      h("div", { class: "free-consent", role: "radiogroup", "aria-label": FREE_Q },
        h("p", null, h("b", null, FREE_Q)),
        radio("1", "Yes: switch and carry on with the same task (default)"),
        radio("0", "No: stop and ask me first")),
      h("p", "set-hint",
        "Order: AI on this computer first, then the free providers below, then your other providers. Bring your own keys: Mewlith never shares, pools or rotates keys. Keys are kept in " +
        (F.keychain || "this session only (no password store was found)") +
        ` and never logged. Limits checked ${F.checked} on each provider's own page.`),
      ...rows,
      h("details", "media-hint", h("summary", null, "Allowed to use paid"),
        h("p", "set-hint", "A job that starts on a free or local provider never switches into a paid one unless you tick it here."),
        paid.length ? h("div", "paid-grid", paid) : h("p", "set-hint", "No paid providers known.")),
      h("details", "media-hint", h("summary", null, "Checked but not used (not free, trial-only or retired)"),
        h("ul", null, others)),
      h("details", "media-hint", h("summary", null, `Switch log (${(F.events || []).length})`),
        ev.length ? h("ul", null, ev) : h("p", "set-hint", "No switches yet.")),
      h("details", { class: "media-hint", id: "freeEndpoint" },
        h("summary", null, "Use the router from other apps on this computer"),
        h("p", "set-hint", "An OpenAI-compatible endpoint that only answers this computer and needs the token below."),
        h("div", { id: "freeEp" }, h("button", { class: "btn sm", id: "freeShowEp" }, "Show address and token"))));
    box.querySelectorAll('input[name="foAuto"]').forEach((r) => r.addEventListener("change", async () => { if (await answerFailover(r.value === "1")) toast("Saved"); }));
    box.querySelectorAll("[data-paid]").forEach((c) => c.addEventListener("change", async () => {
      const ids = [...box.querySelectorAll("[data-paid]:checked")].map((x) => x.dataset.paid);
      try { await api("/api/free/settings", { paid_allowed: ids }); toast("Saved"); } catch (e) { toast(e.message, "bad"); }
    }));
    $("#freeShowEp")?.addEventListener("click", async () => {
      try {
        const t = await api("/api/free/token", {});
        $("#freeEp").replaceChildren(
          h("p", "set-hint", "Base URL"), h("pre", null, t.base_url),
          h("p", "set-hint", "Token (keep it private)"), h("pre", null, t.token),
          h("p", "set-hint", "Try it"),
          h("pre", null, `curl ${t.base_url}/chat/completions -H "Authorization: Bearer ${t.token}" -H "Content-Type: application/json" -d '{"model":"mewlith-free","messages":[{"role":"user","content":"Hello"}]}'`));
        if (typeof installCopyButtons === "function") installCopyButtons($("#freeEp"));
      } catch (e) { toast(e.message, "bad"); }
    });
    box.querySelectorAll(".free-row").forEach((row) => {
      const id = row.dataset.free, msg = $(".free-msg", row), key = () => $(".free-key", row)?.value.trim() || "";
      $("[data-free-test]", row)?.addEventListener("click", async () => {
        msg.textContent = "Testing…";
        try { const t = await api("/api/free/test", { provider: id, key: key() }); msg.textContent = t.message; msg.className = "free-msg " + (t.ok ? "ok" : "bad"); }
        catch (e) { msg.textContent = e.message; msg.className = "free-msg bad"; }
      });
      $("[data-free-add]", row)?.addEventListener("click", async () => {
        if (!key()) { msg.textContent = "Paste a key first"; return; }
        try { await api("/api/free/key", { provider: id, key: key() }); toast("Key saved in your password store"); drawFree(); }
        catch (e) {
          if (/session only/.test(e.message) && await confirmDialog("No password store was found. Use this key for this session only?", { ok: "Use for this session", danger: false })) {
            try { await api("/api/free/key", { provider: id, key: key(), session_only: true }); toast("Key kept until Mewlith closes"); drawFree(); } catch (e2) { toast(e2.message, "bad"); }
          } else { msg.textContent = e.message; msg.className = "free-msg bad"; }
        }
      });
      $("[data-free-remove]", row)?.addEventListener("click", async () => {
        try { await api("/api/free/key/remove", { provider: id }); toast("Key removed"); drawFree(); } catch (e) { toast(e.message, "bad"); }
      });
    });
  }
  async function drawMedia(tabKeys) {
    const box = $("#mediaBody"); if (!box) return;
    let M, A;
    try { [M, A] = await Promise.all([api("/api/media/catalog", {}), api("/api/ai/catalog", { keys: tabKeys })]); }
    catch (e) { box.removeAttribute("aria-busy"); box.className = ""; box.replaceChildren(h("p", "bad", `Video & media could not load: ${e.message}`)); return; }
    box.removeAttribute("aria-busy"); box.className = "";
    const D = M.detect || {}, H = M.hints || {};
    const NAMES = { ollama: "Ollama", lmstudio: "LM Studio / llama.cpp", comfyui: "ComfyUI", ffmpeg: "FFmpeg" };
    const chips = Object.keys(NAMES).map((k) => h("span", "pill" + (D[k]?.running ? " ok" : ""),
      iconNode(D[k]?.running ? "check" : "x"),
      ` ${NAMES[k]}${D[k]?.running ? (D[k].models ? `: ${D[k].models} models` : ": found") : ": not found"}`));
    const hints = Object.keys(NAMES).filter((k) => !D[k]?.running && H[k]).map((k) =>
      h("details", "media-hint", h("summary", null, "Set up " + NAMES[k]),
        h("p", null, H[k].what + " ", publicLinkNode(H[k].get, "Get it")), h("pre", null, H[k].cmd)));
    const badge = (o) => !o ? null : h("span", {
      class: "pill" + (o.verdict === "INCLUDE" || o.verdict === "OK" ? " ok"
        : o.verdict === "EXCLUDE" || o.verdict === "NO-COMMERCIAL" ? " bad" : ""),
      title: o.licence_source || "" }, o.licence || "No licence needed");
    const detail = (st, id) => {
      const o = (st.options || []).find((x) => x.id === id);
      if (!o) return null;
      const where = o.run === "outside" ? "Made on their site, then imported" : "On this computer";
      return frag(badge(o), " ", h("span", "muted small", `${where} · ${o.key || "No key"}`,
        o.endpoint ? frag(" · ", publicLinkNode(o.endpoint, "site")
          || h("a", { href: o.endpoint, target: "_blank", rel: "noopener noreferrer" }, "site")) : null,
        o.note ? ` · ${o.note}` : ""));
    };
    const planProv = A.tasks?.video_script?.provider || "local";
    const planOpts = (A.providers || []).map((p) =>
      optionNode(p.id, p.label + (p.ready ? "" : " - not set up"), p.id === planProv ? { selected: true } : {}));
    const mediaName = (st) => h("div", "media-name", h("b", null, st.label),
      h("span", "set-hint", st.hint), h("span", "media-src", st.source));
    const testBtn = () => h("button", { type: "button", class: "btn sm ghost", dataset: { test: "" } },
      iconNode("activity"), " Test");
    const row = (st) => {
      if (st.id === "plan") return h("div", { class: "media-row", dataset: { stage: "plan" } },
        mediaName(st),
        h("select", { class: "input", dataset: { media: "" }, "aria-label": st.label },
          optionNode("auto", "Automatic (with failover)", planProv === "auto" ? { selected: true } : {}), planOpts),
        h("div", { class: "media-detail", dataset: { detail: "" } },
          h("span", "pill ok", "Apache-2.0"), " ",
          h("span", "muted small", `Built-in: ${A.planner?.label || "Qwen3 4B"}, ${A.planner?.installed ? "downloaded" : "download it in AI models"} · keys for cloud AI go in the list below · model per job in `,
            h("a", { href: "#", dataset: { gotoSet: "models" } }, "AI models"))),
        testBtn());
      if (st.id === "label") return null;
      const opts = (st.options || []).map((o) => optionNode(o.id, o.name + (o.choosable ? "" : " (not available)"),
        { ...(o.id === st.global ? { selected: true } : {}), ...(o.choosable ? {} : { disabled: true }), title: o.why || "" }));
      return h("div", { class: "media-row", dataset: { stage: st.id } },
        mediaName(st),
        h("select", { class: "input", dataset: { media: "" }, "aria-label": st.label, disabled: !st.choosable }, opts),
        h("div", { class: "media-detail", dataset: { detail: "" } }, detail(st, st.global)),
        testBtn());
    };
    const L = M.label || {};
    box.replaceChildren(
      h("div", "media-detect", chips.flatMap((c, i) => i ? [" ", c] : [c])),
      ...hints,
      h("div", "row",
        h("button", { type: "button", class: "btn sm primary", id: "mediaRec" }, iconNode("star"), " Use recommended free / local"),
        h("span", "muted small", "Built-in planner, FLUX.1-schnell, Wan 2.2 or slow zoom, open voices and Whisper captions: all on this computer, Apache-2.0 or MIT.")),
      h("div", "media-rows",
        (M.stages || []).map(row),
        h("div", { class: "media-row", dataset: { stage: "label" } },
          h("div", "media-name", h("b", null, "AI-generated label"),
            h("span", "set-hint", "Optional, on by default. A project can override it in Make a video."),
            h("span", "media-src", "scripts/ai_label.py")),
          h("label", "switch-row",
            h("input", { type: "checkbox", id: "mediaLabelOn", checked: L.mode !== "off" }),
            h("span", null, "Label videos as AI-generated")),
          h("select", { class: "input", id: "mediaLabelMode", "aria-label": "How the AI label shows", disabled: L.mode === "off" },
            [["start", "On screen for the first seconds"], ["always", "On screen all the time"], ["none", "AI note in the file only"]]
              .map(([v, label]) => optionNode(v, label, (L.mode === "off" ? "start" : L.mode) === v ? { selected: true } : {}))),
          h("span", "set-hint media-labelhint", L.hint || "")),
        h("div", { class: "media-row", dataset: { stage: "langs" } },
          h("div", "media-name", h("b", null, "Spoken languages"),
            h("span", "set-hint", 'Make a video starts with these. Say "in Bangla and English" in your idea and they are picked for you; each video can change them.'),
            h("span", "media-src", "scripts/_langs.py, data/voices.json")),
          h("div", { id: "mediaLangs", class: "media-langs" }, h("span", "muted small", "Loading languages…")))),
      h("div", "row",
        h("button", { type: "button", class: "btn sm primary", id: "mediaSave" }, iconNode("check"), " Save video & media"),
        h("span", "muted small", "Each video can still choose its own in Make a video.")));
    const stageOf = (id) => (M.stages || []).find((s) => s.id === id);
    $$(".media-row", box).forEach((r) => {
      const sel = r.querySelector("[data-media]"); const st = stageOf(r.dataset.stage);
      if (sel && st && st.id !== "plan") sel.onchange = () => { r.querySelector("[data-detail]").replaceChildren(detail(st, sel.value) || ""); };
      const t = r.querySelector("[data-test]");
      if (t) t.onclick = async () => {
        t.disabled = true;
        try { const res = await api("/api/media/test", { stage: r.dataset.stage, option: sel.value, keys: tabKeys }); toast(res.message || (res.ok ? "Ready" : "Not ready"), res.ok ? "" : "bad"); }
        catch (err) { toast(err.message, "bad"); } finally { t.disabled = false; }
      };
    });
    let langPick = null;
    api("/api/director/storyboard/languages").then((j) => {
      const host = $("#mediaLangs", box); if (!host) return;
      langPick = createLangPicker({ languages: j.languages || [], selected: state.settings?.media_langs || [], id: "mediaLangPick", label: "Spoken languages for new videos" });
      host.replaceChildren(langPick.root, Object.assign(document.createElement("small"), { className: "muted", textContent: "Leave empty to use English (UK). Voices run on this computer; a language with no local voice says so instead of faking one." }));
    }).catch(() => { const host = $("#mediaLangs", box); if (host) host.textContent = "Languages could not load."; });
    $("#mediaLabelOn", box).onchange = (e) => { $("#mediaLabelMode", box).disabled = !e.target.checked; };
    const collect = () => {
      const eng = {};
      $$(".media-row", box).forEach((r) => { const sel = r.querySelector("[data-media]"); const st = stageOf(r.dataset.stage); if (sel && st && st.choosable && st.id !== "plan" && sel.value !== st.default) eng[st.id] = sel.value; });
      return eng;
    };
    const saveAll = async (eng, plan) => {
      const tasks = { ...(state.settings?.ai_tasks || {}) };
      const prev = tasks.video_script || {};
      tasks.video_script = { provider: plan, model: prev.provider === plan ? (prev.model || "") : "" };
      const label = $("#mediaLabelOn", box).checked ? $("#mediaLabelMode", box).value : "off";
      if (await saveSetting({ media_engines: Object.keys(eng).length ? eng : null, media_label: label, ai_tasks: tasks, ...(langPick ? { media_langs: langPick.get() } : {}) })) { toast("Video & media saved"); drawMedia(tabKeys); }
    };
    $("#mediaSave", box).onclick = () => saveAll(collect(), $('.media-row[data-stage="plan"] [data-media]', box).value);
    $("#mediaRec", box).onclick = () => { $("#mediaLabelOn", box).checked = true; saveAll(M.recommended || {}, "local"); };
    let focus = null; try { focus = sessionStorage.getItem("mewlith_settings_focus"); sessionStorage.removeItem("mewlith_settings_focus"); } catch { /* */ }
    if (focus === "media") $("#mediaGroup")?.scrollIntoView({ block: "start" });
  }

  return { ACCENTS, drawModels, drawFree, drawMedia, askFailoverOnce, askFreeAIOnce, provAboutNode };
}
