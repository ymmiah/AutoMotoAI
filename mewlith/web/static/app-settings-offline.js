// @ts-check
// Settings > Offline AI (MEW-02): built-in engine, GGUF models, downloads
// and the offline-only switch. Turning offline off resets the preferred
// provider to "auto" on the server.
import { $, $$, h, frag, iconNode, optionNode } from "./app-dom.js";
import { mwCopyBtn } from "./ui-kit.js";
import { state, TOKEN, CSRF } from "./app-state.js";

/** @param {any} ctx late-bound helpers (api, toast, saveSetting, confirmDialog, refreshStatus, engineProgress, sleep, publicLinkNode) @returns {any} */

export function createSettingsOffline(ctx) {
  const api = (...a) => ctx.api(...a);
  const toast = (...a) => ctx.toast(...a);
  const saveSetting = (...a) => ctx.saveSetting(...a);
  const confirmDialog = (...a) => ctx.confirmDialog(...a);
  const refreshStatus = (...a) => ctx.refreshStatus(...a);
  const engineProgress = (...a) => ctx.engineProgress(...a);
  const sleep = (...a) => ctx.sleep(...a);
  const publicLinkNode = (...a) => ctx.publicLinkNode(...a);
    let offlineSetupBusy = false;

  /** Offline reply speed: backend, GPU offload, draft model and hints (flat ui-kit styling). */
  function speedNote(speed) {
    if (!speed || (!speed.backend && !(speed.hints || []).length)) return null;
    const bits = [];
    if (speed.backend) bits.push(`Engine backend: ${speed.backend}`);
    if (speed.running) bits.push(speed.gpu_layers ? `GPU offload: ${speed.gpu_layers} layers` : "GPU offload: off (CPU)");
    if (speed.draft_model) bits.push(`Draft model ${speed.draft_model}: ${speed.draft_active ? "active" : speed.draft_available ? "downloaded, off" : "not downloaded"}`);
    return h("div", { class: "offline-speed small", dataset: { backend: speed.backend || "" } },
      bits.length ? h("div", "muted small", bits.join(" · ")) : null,
      ...(speed.hints || []).map((hint) => h("div", "small", hint)),
      speed.command ? h("div", "row", h("code", null, speed.command),
        mwCopyBtn({ text: speed.command, label: "command", labelText: "Copy", small: true })) : null);
  }
  // Leaving offline mode resets the preferred provider to Auto on the server.
  const resetPreferred = async () => {
    state.preferredProvider = "auto";
    await saveSetting({ preferred_provider: "auto" });
  };
  const drawOffline = async function() {
  const box = $("#offlineBody");
    if (!box) return;
    let d;
    try { d = await api("/api/local"); }
    catch (err) { if (box.isConnected) box.textContent = `Could not check local AI: ${err.message}`; return; }
    if (!box.isConnected) return;
    const g = d.gguf || { models: [], custom: [], runtime: {}, jobs: {}, why: "" };
    const runtime = g.runtime || {};
    const jobs = g.jobs || {};
    const modelSource = (m) => /^[\w.-]+\/[\w.-]+$/.test(m.repo || "") ? publicLinkNode("https://huggingface.co/" + m.repo, "Model page") : null;
    const downloadLine = (job) => job.total_bytes ? `${job.percent || 0}% · ${(job.bytes / 1048576 || 0).toFixed(1)} of ${(job.total_bytes / 1048576).toFixed(1)} MB`
      : job.bytes ? `${(job.bytes / 1048576).toFixed(1)} MB received` : "Connecting to the download server…";
    const where = /^(127\.0\.0\.1|localhost|\[::1\])$/.test(location.hostname) ? "this computer" : "this server";
    const forHost = (t) => String(t || "").replace(/\bThis computer\b/g, where === "this server" ? "This server" : "This computer").replace(/\bthis computer\b/g, where).replace(/\bthis PC\b/g, where === "this server" ? "this server" : "this PC");
    const stateName = runtime.running ? "running" : runtime.installed ? "installed" : "missing";
    const stateLabel = runtime.running ? forHost("Running on this computer") : runtime.installed ? "Installed" : "Not installed";
    const families = [];
    for (const model of g.models || []) {
      if (!families.includes(model.family)) families.push(model.family);
    }
    const ggufBtn = (dataset, label, disabled = false, cls = "btn sm") =>
      h("button", { type: "button", class: cls, dataset, disabled }, label);
    const bestPill = (m) => g.best === m.id
      ? h("span", "pill best", iconNode("star"), ` Best for ${where}`) : null;
    const inUsePill = h("span", "pill in-use", iconNode("check"), " In use");
    const row = (m) => {
      const job = jobs[m.id];
      const pulling = job?.state === "downloading";
      const error = job?.state === "error" ? job.error : "";
      const active = g.selected === m.id;
      let action;
      if (!m.installed && !m.can_download) {
        action = h("span", "muted small", m.downloadable ? forHost("Too big for this computer") : "Not downloaded here");
      } else if (m.installed) {
        // The model in use is marked on its row ("In use" badge + accent border). "Use" is a plain button on the
        // others: it used to be the bright primary button, which looked like the selected model (5.6.2-beta.1 report).
        action = frag(
          active ? null : ggufBtn({ ggufUse: m.id }, "Use", !m.can_run),
          ggufBtn({ ggufTest: m.id }, "Test", !m.can_run),
          ggufBtn({ ggufDel: m.id }, "Delete"));
      } else if (pulling) {
        action = h("span", { class: "muted", "aria-live": "polite" }, downloadLine(job));
      } else {
        action = ggufBtn({ ggufPull: m.id }, `Download and use (${m.download_gb || "?"} GB)`, !m.can_download);
      }
      const needs = m.min_ram_gb ? `${m.download_gb || "?"} GB disk · about ${m.min_ram_gb} GB memory` : `${m.download_gb || "?"} GB disk`;
      return h("div", { class: "model-row" + (active ? " in-use" : ""), ...(active ? { "aria-current": "true" } : {}) },
        h("div", null,
          h("b", null, m.label), " ", active ? inUsePill.cloneNode(true) : null, " ",
          bestPill(m), " ", !m.can_run ? h("span", "pill bad", "Won't fit") : null,
          m.fit_note ? h("div", "fit" + (g.best === m.id ? " best" : ""), forHost(m.fit_note)) : null,
          h("div", "muted small", `${m.family} · ${needs}${m.params ? ` · ${m.params}` : ""}`),
          h("div", "muted small", forHost(m.reason || m.note || "")),
          m.license ? h("div", "muted small", "Licence: " + m.license) : null,
          error ? h("div", "bad small", error) : null,
          h("div", "small", modelSource(m))),
        h("div", "model-actions", action));
    };
    const models = g.models || [];
    const fits = (m) => m.can_run && (m.can_download || m.installed);
    const recIds = [...models.filter((m) => m.id === g.best && fits(m)), ...models.filter((m) => m.id !== g.best && fits(m) && m.tools).sort((x, y) => (x.download_gb || 0) - (y.download_gb || 0))].slice(0, 3).map((m) => m.id);
    const recRow = (m) => {
      const job = jobs[m.id]; const pulling = job?.state === "downloading"; const active = g.selected === m.id;
      const act = active ? inUsePill.cloneNode(true)
        : m.installed ? ggufBtn({ ggufUse: m.id }, "Use", false, "btn sm primary")
        : pulling ? h("span", { class: "muted", "aria-live": "polite" }, downloadLine(job))
        : ggufBtn({ ggufPull: m.id }, `Download and use (${m.download_gb || "?"} GB)`, false, "btn sm primary");
      return h("div", "model-row rec-model" + (active ? " in-use" : ""),
        h("div", null,
          h("b", null, m.label), " ", bestPill(m), " ", h("span", "pill ok", "Estimated fit"),
          h("div", "muted small", `${m.download_gb || "?"} GB download · fits in about ${m.min_ram_gb || "?"} GB of memory`),
          h("div", "small", modelSource(m))),
        h("div", "model-actions", act));
    };
    const recCard = recIds.length ? h("div", "rec-card offline-rec",
      h("h4", null, iconNode("star"), ` Recommended for ${where}`),
      h("p", { class: "small", style: "margin:0 0 6px" },
        "These models are estimated to fit. Download and use checks that the model can answer before switching. Initial setup needs internet."),
      recIds.map((id) => recRow(models.find((m) => m.id === id)))) : null;
    const rest = models.filter((m) => !recIds.includes(m.id));
    const SIZES = [["Small and fastest (under 3 GB)", (m) => (m.download_gb || 0) < 3], ["Medium (3 to 8 GB)", (m) => (m.download_gb || 0) >= 3 && (m.download_gb || 0) <= 8], ["Large and slower (over 8 GB)", (m) => (m.download_gb || 0) > 8]];
    const fitting = rest.filter((m) => m.can_run || m.installed), tooBig = rest.filter((m) => !(m.can_run || m.installed));
    const grouped = frag(
      ...SIZES.flatMap(([name, test]) => {
        const xs = fitting.filter(test).sort((a, b) => (a.download_gb || 0) - (b.download_gb || 0));
        return xs.length ? [h("h4", "model-family", name), ...xs.map(row)] : [];
      }),
      tooBig.length ? h("details", { class: "too-big", id: "tooBig" },
        h("summary", null, `Show models too big for this PC (${tooBig.length})`), tooBig.map(row)) : null);
    const custom = (g.custom || []).map(row);
    const o = d.ollama || { models: [], running: false, installed: false };
    box.classList.remove("muted");
    box.replaceChildren(
      h("div", { class: "ai-status", dataset: { state: stateName } },
        h("span", { class: "ai-dot", "aria-hidden": "true" }),
        h("div", null,
          h("b", null, `${runtime.engine_name || "Built-in engine"}: ${stateLabel}`),
          h("div", "muted small", forHost(g.why || "") + (g.free_gb != null ? ` About ${g.free_gb} GB free.` : "")),
          g.tune ? h("div", "muted small",
            `Tuned for ${where}: ${g.tune.threads} threads, context ${g.tune.context}, batch ${g.tune.batch}, memory mapping on` +
            `${g.tune.flash_attn ? ", flash attention" : ""}, KV cache ${g.tune.kv_type}, ` +
            `${runtime.backend || (g.tune.gpu_layers ? "GPU offload after the GPU engine downloads" : "CPU only")}.`) : null,
          runtime.load?.state === "loading" ? frag(
            h("div", "small", `Starting ${runtime.engine_name || "the engine"}: ${runtime.load.attempt || "loading the model"} · ${runtime.load.percent || 0}%`),
            h("div", { class: "load-bar", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": "100",
              "aria-valuenow": String(runtime.load.percent || 0) },
              h("span", { style: `width:${Number(runtime.load.percent) || 0}%` }))) : null,
          runtime.load?.note ? h("div", "small warn-text", runtime.load.note) : null,
          speedNote(runtime.speed)),
        h("div", "ai-status-act", h("button", { type: "button", class: "btn sm", id: "offlineCheck" }, "Refresh"))),
      runtime.message ? h("p", "small", runtime.message) : null,
      h("div", "rec-card proc-card",
        h("h4", null, iconNode("cpu"), " Processor"),
        h("p", { class: "small muted", style: "margin:0 0 8px" },
          "Automatic picks the fastest engine build for this computer's graphics card (NVIDIA, AMD, Intel, Apple or Qualcomm) and falls back to the CPU if a build will not start." +
          (runtime.plan?.length ? ` Order here: ${runtime.plan.join(" → ")}.` : "") +
          (runtime.last_good ? ` Worked last time: ${runtime.last_good}.` : "")),
        h("div", { class: "seg", role: "radiogroup", "aria-label": "Processor" },
          ["auto", "gpu", "cpu"].map((proc) => h("label", "seg-opt",
            h("input", { type: "radio", name: "offProc", value: proc, checked: (runtime.processor || "auto") === proc }),
            h("span", null, { auto: "Automatic", gpu: "GPU", cpu: "CPU" }[proc])))),
        h("details", "adv-backend", h("summary", null, "Advanced: engine build"),
          h("label", "small", "Build ",
            h("select", { id: "offBackend", class: "input" },
              Object.entries(runtime.backends || { auto: "Automatic" }).map(([k, v]) =>
                optionNode(k, v, (runtime.backend_choice || "auto") === k ? { selected: true } : {})))),
          h("p", "muted small", "SYCL and OpenVINO (Intel) and ROCm (AMD) are optional. A build that is not published for this computer is skipped."))),
      g.legacy_duplicates?.files?.length ? h("div", "rec-card",
        h("h4", null, iconNode("disk"), ` Free about ${g.legacy_duplicates.gb} GB`),
        h("p", { class: "small", style: "margin:0 0 8px" },
          `The old AutoMoto folder still has a second copy of ${g.legacy_duplicates.files.join(", ")}. Mewlith uses the copy in its own folder. Each old copy is checked byte for byte (SHA-256) against Mewlith's copy before it is deleted; anything that differs is kept.`),
        h("div", "row", h("button", { type: "button", class: "btn sm", id: "ggufLegacy" },
          iconNode("trash"), " Delete the old copies"))) : null,
      h("p", "muted small", "Offline AI Doctor only checks files already on this computer. Downloading or installing the engine needs internet once; local replies do not need an API key."),
      h("p", "small", publicLinkNode("https://huggingface.co/models?library=gguf", "Browse GGUF models"),
        " · Already have a .gguf file? Import it below. A model from outside the recommended list may not work with this engine."),
      recCard,
      h("div", "rec-card",
        h("h4", null, "Offline AI Doctor"),
        h("div", "row",
          h("button", { type: "button", class: "btn sm primary", id: "offlineDoctor" }, "Run offline check"),
          h("button", { type: "button", class: "btn sm", id: "offlineInstall", hidden: true }, "Install offline engine")),
        h("p", { class: "muted small", id: "offlineTestOut", role: "status" },
          "Checks the selected model and asks it for a short reply. No downloads, cloud calls or message retries.")),
      grouped.childNodes.length ? grouped : h("p", "muted small", "No models to show."),
      custom.length ? frag(h("h4", "model-family", "Imported"), custom) : null,
      h("form", { id: "ggufImport", class: "row" },
        h("input", { class: "input", name: "path", "aria-label": "Path to a GGUF file on this computer",
          placeholder: "Path to a .gguf file already on this computer" }),
        h("button", { class: "btn sm", type: "submit" }, "Import")),
      h("label", "btn sm file-pick", "Upload a GGUF",
        h("input", { id: "ggufFile", type: "file", accept: ".gguf,application/octet-stream", hidden: true })),
      h("label", { class: "switch-row", dataset: { help: "offline-only" }, title: "Cloud models and web search stay off." },
        h("span", null, h("b", null, "Offline only"),
          h("span", "set-hint", "Cloud models and web tools stay off. Chat keeps working with the model on this PC.")),
        h("input", { type: "checkbox", id: "offlineSw", checked: !!d.offline, disabled: !!d.offline_from_env })),
      h("div", "row", h("button", { type: "button", class: "btn sm", id: "localCloud", disabled: !!d.offline_from_env },
        "Use cloud providers")),
      d.offline_from_env
        ? h("p", "muted small", "MEWLITH_OFFLINE in .env controls offline mode. Change that setting to use cloud models again.") : null,
      h("details", "adv-ollama", h("summary", null, "Already using Ollama? Optional."),
        h("p", "muted small",
          (o.running ? "Ollama is running." : o.installed ? "Ollama is installed but not running."
            : "Ollama is not installed, and it does not need to be.") +
          " " + (d.model && d.ollama_enabled ? "In use: " + d.model : "")),
        h("div", "row",
          o.installed && !o.running ? h("button", { type: "button", class: "btn sm", id: "localStart" }, "Start Ollama") : null,
          d.ollama_enabled ? h("button", { type: "button", class: "btn sm", id: "offlineOff" }, "Stop using the Ollama model") : null)));
    $("#ggufLegacy")?.addEventListener("click", async () => {
      if (!(await confirmDialog(`Delete the old AutoMoto copies (${g.legacy_duplicates.gb} GB)? Your models in the Mewlith folder stay.`, { ok: "Delete old copies" }))) return;
      try { const r = await api("/api/local/gguf/cleanup-legacy", { confirm: true }); toast(`Freed ${r.freed_gb} GB`); drawOffline(); }
      catch (err) { toast(err.message, "bad"); }
    });
    const check = $("#offlineDoctor");
    const install = $("#offlineInstall");
    const result = $("#offlineTestOut");
    async function runDoctor() {
      check.disabled = true; install.hidden = true;
      result.textContent = "Checking… a cold model can take a while to load."; result.className = "muted small";
      try {
        const d = await api("/api/local/doctor", {});
        result.textContent = d.ok
          ? `${d.message} Load: ${d.load_seconds ?? "?"} s. Reply: ${d.reply_seconds ?? "?"} s${d.backend ? ` (${d.backend})` : ""}.`
          : `${d.message} ${d.next_step} [${d.code}]`;
        result.className = d.ok ? "small ok" : "small bad";
        install.hidden = !(d.code === "engine_missing" && g.selected);
      } catch (err) { result.textContent = err.message; result.className = "small bad"; }
      finally { check.disabled = false; }
    }
    check.onclick = runDoctor;
    install.onclick = async () => {
      if (!(await confirmDialog("Download the offline engine for your computer and test the selected model? This needs an internet connection and does not send your chat anywhere.", { ok: "Download and test" }))) return;
      install.disabled = true; check.disabled = true;
      result.textContent = "Installing and testing the local engine…";
      try {
        await api("/api/local/test", { model: g.selected, engine: "gguf" });
        await runDoctor();
      } catch (err) { result.textContent = err.message; result.className = "small bad"; }
      finally { install.disabled = false; check.disabled = false; }
    };
    $$('input[name="offProc"]', box).forEach((r) => r.onchange = async () => { if (await saveSetting({ offline_processor: r.value })) { toast("Processor saved. It applies the next time the model loads."); drawOffline(); } });
    const ob = $("#offBackend"); if (ob) ob.onchange = async () => { if (await saveSetting({ offline_backend: ob.value })) { toast("Engine build saved. It applies the next time the model loads."); drawOffline(); } };
    $("#offlineCheck").onclick = async () => { try { await api("/api/local?fresh=1"); } catch { /* drawOffline shows the error */ } drawOffline(); };
    const setGguF = async (id) => {
      try {
        await api("/api/local/gguf/use", { id });
        toast(`Using ${id}`);
        await refreshStatus();
        await drawOffline();
        return true;
      } catch (err) { toast(err.message, "bad"); return false; }
    };
    $$("[data-gguf-use]", box).forEach((b) => b.onclick = () => setGguF(b.dataset.ggufUse));
    $$("[data-gguf-test]", box).forEach((b) => b.onclick = async () => {
      b.disabled = true; const label = b.textContent; b.textContent = "Testing…";
      try {
        const test = await api("/api/local/test", { model: b.dataset.ggufTest, engine: "gguf" });
        toast(test.ok ? `${test.model} answered in ${test.seconds ?? "?"} s${test.backend ? ` (${test.backend})` : ""}` : "The model did not answer", test.ok ? "" : "bad");
        if (test.note) toast(test.note, "warn", { copy: true });
      } catch (err) { toast(err.message, "bad"); }
      finally { b.disabled = false; b.textContent = label; }
    });
    $$("[data-gguf-del]", box).forEach((b) => b.onclick = async () => {
      if (!(await confirmDialog("Delete this model from this computer?", { ok: "Delete" }))) return;
      try { await api("/api/local/gguf/delete", { id: b.dataset.ggufDel }); toast("Model deleted"); await drawOffline(); }
      catch (err) { toast(err.message, "bad"); }
    });
    const beginPull = async (id) => {
      if (offlineSetupBusy) return;
      offlineSetupBusy = true;
      const pullBtn = $(`[data-gguf-pull="${id}"]`, box);
      if (pullBtn) pullBtn.disabled = true;
      const label = (g.models || []).find((m) => m.id === id)?.label || id;
      let testing = false;
      let cancelled = false;
      const onDlAction = (action) => {
        if (action === "pause") {
          api("/api/local/gguf/pull/pause", { id }).catch(() => {});
          return true;
        }
        if (action === "resume") {
          api("/api/local/gguf/pull/resume", { id }).catch(() => {});
          return true;
        }
        if (action === "cancel") {
          cancelled = true;
          api("/api/local/gguf/pull/cancel", { id }).catch(() => {});
          return true;
        }
        return false;
      };
      try {
        engineProgress({ state: "waiting", title: "Downloading " + label, line: "Connecting to the download server…",
          buttons: ["minimise", "cancel"], onAction: onDlAction });
        let job = await api("/api/local/gguf/pull", { id });
        const deadline = Date.now() + 3_600_000;
        let runtimeInstalled = Boolean(g.runtime?.installed);
        while (job?.state !== "done") {
          if (cancelled || job?.state === "cancelled") {
            engineProgress({ state: "latest", title: "Download cancelled", line: label + " download was cancelled.",
              buttons: ["close"] }, 3000);
            return;
          }
          if (job?.state === "error") throw new Error(job.error || "Download failed.");
          if (Date.now() >= deadline) throw new Error("Still waiting for the download. Retry to check its progress.");
          if (job?.state === "paused") {
            engineProgress({ state: "paused", title: label + " (paused)", percent: job.percent,
              received: job.bytes, total: job.total_bytes, detail: job.message || "Paused.",
              buttons: ["resume", "minimise", "cancel"], onAction: onDlAction });
          } else if (job?.total_bytes) {
            engineProgress({ state: "downloading", title: "Downloading " + label, percent: job.percent,
              received: job.bytes, total: job.total_bytes, speedBps: job.speed_bps, etaSec: job.eta_s,
              detail: job.message || "", buttons: ["minimise", "pause", "cancel"], onAction: onDlAction });
          } else {
            engineProgress({ state: "waiting", title: "Downloading " + label, line: downloadLine(job || {}),
              buttons: ["minimise", "cancel"], onAction: onDlAction });
          }
          await sleep(1000);
          const next = await api("/api/local/gguf/jobs");
          runtimeInstalled = Boolean(next.runtime?.installed);
          job = next.jobs?.[id];
          if (!job && (next.installed || []).includes(id)) job = { state: "done" };
          if (!job) throw new Error("Lost download status. Refresh Offline AI and retry.");
        }
        if (!runtimeInstalled) {
          engineProgress({ state: "waiting", title: "Preparing offline engine",
            line: "Downloading the built-in llama.cpp engine for this computer (one-time setup)…",
            buttons: ["minimise"] });
          await api("/api/local/gguf/runtime/ensure", {});
        }
        testing = true;
        engineProgress({ state: "waiting", title: "Testing " + label,
          line: "Loading the model and checking for a fast local reply…", buttons: ["minimise"] });
        const check = await api("/api/local/test", { model: id, engine: "gguf" });
        if (!check.ok) throw new Error(check.note || "This model did not return a reply.");
        if (!box.isConnected || box.closest("[hidden]")) {
          engineProgress({ state: "latest", title: label + " passed its test", line: "Open Offline AI to choose Use." }, 5000);
          return;
        }
        if (!(await setGguF(id))) throw new Error("Model answered, but could not be selected. Use it from Offline AI.");
        engineProgress({ state: "latest", title: label + " is ready",
          line: `It answered locally${check.seconds != null ? " in " + check.seconds + " s" : ""} and is now selected.` }, 5000);
      } catch (err) {
        if (!cancelled) {
          engineProgress({ state: "error", title: testing ? "Model is not ready" : "Download could not finish",
            error: err.message, detail: testing ? "The model is downloaded. Retry or try a smaller model." : "Progress is saved — press Retry to resume from where it stopped.",
            onRetry: () => beginPull(id) });
        }
      } finally {
        offlineSetupBusy = false;
        if (box.isConnected) await drawOffline();
      }
    };
    $$("[data-gguf-pull]", box).forEach((b) => b.onclick = () => beginPull(b.dataset.ggufPull));
    $("#ggufImport").onsubmit = async (e) => {
      e.preventDefault();
      const path = String(new FormData(e.currentTarget).get("path") || "").trim();
      if (!path) return;
      try {
        const saved = await api("/api/local/gguf/import", { path });
        toast(`Imported ${saved.label || saved.id}`);
        await setGguF(saved.id);
      } catch (err) { toast(err.message, "bad"); }
    };
    $("#ggufFile").onchange = async (e) => {
      const file = e.target.files?.[0];
      e.target.value = "";
      if (!file) return;
      const body = new FormData();
      body.append("file", file);
      try {
        const headers = { ...(TOKEN ? { "X-Mewlith-Token": TOKEN } : {}), ...(CSRF ? { "X-CSRF-Token": CSRF } : {}) };
        const response = await fetch("/api/local/gguf/upload", { method: "POST", body, credentials: "same-origin", headers });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Upload failed");
        toast(`Imported ${data.label || file.name}`);
        await setGguF(data.id);
      } catch (err) { toast(err.message, "bad"); }
    };
    if ($("#localStart")) $("#localStart").onclick = async (e) => {
      const button = e.currentTarget;
      button.disabled = true; button.textContent = "Starting…";
      try {
        const r = await api("/api/local/start", {});
        toast(r.started ? "Ollama is running" : (r.message || "Ollama did not start"), r.started ? "" : "bad");
      } catch (err) { toast(err.message, "bad"); }
      await drawOffline();
    };
    $("#offlineSw").onchange = async (e) => {
      const checked = e.target.checked;
      if (await saveSetting({ offline: checked })) {
        await resetPreferred();
        await refreshStatus(); await drawOffline();
        toast(checked ? "Offline only: cloud AI and web tools disabled" : "Cloud AI enabled");
      } else e.target.checked = !checked;
    };
    $("#localCloud").onclick = async () => {
      if (await saveSetting({ offline: false })) {
        await resetPreferred();
        await refreshStatus(); await drawOffline();
        toast("Cloud providers are available again.");
      }
    };
    if ($("#offlineOff")) $("#offlineOff").onclick = async () => {
      if (await saveSetting({ offline: false, local_model: null })) {
        await resetPreferred();
        await refreshStatus(); await drawOffline();
        toast("Ollama model turned off. A built-in model stays selected if you chose one.");
      }
    };
  };

  return { drawOffline };
}
