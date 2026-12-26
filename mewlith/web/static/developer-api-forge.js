/* Mewlith API Forge: turn a browser .har capture into typed Python / TypeScript API clients
   and a reusable Mewlith Skill. Parsing, secret scrubbing and generation happen on the local
   Mewlith server; credentials are removed before anything is shown here. */

const MAX_FILE_BYTES = 60 * 1024 * 1024;

function h(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

export function mountDeveloperApiForge({ api, host }) {
  const root = host.querySelector("#dsApiForgeRoot");
  if (!root) return null;
  root.innerHTML =
    '<section class="ds-data-panel forge-panel" aria-label="Mewlith API Forge">' +
    '<div class="ds-data-head"><h3>Mewlith API Forge</h3>' +
    '<span class="ds-readonly">SECRETS REMOVED BEFORE ANYTHING IS SHOWN</span></div>' +
    '<div class="ds-data-body forge-body">' +
      '<p class="ds-footnote">Turn a website\'s network capture into a typed API client. Save a .har file from your browser\'s DevTools (Network tab, Export HAR), or paste its contents, then inspect it. Static files and analytics are filtered out, and tokens, cookies and keys are replaced with environment-variable placeholders.</p>' +
      '<div class="ds-data-controls">' +
        '<label for="forgeFile">HAR capture (.har)</label>' +
        '<input id="forgeFile" class="input" type="file" accept=".har,application/json">' +
        '<button id="forgeInspect" class="btn sm primary" type="button">Inspect</button>' +
        '<button id="forgeClear" class="btn sm" type="button">Clear</button></div>' +
      '<label for="forgePaste">Or paste HAR JSON</label>' +
      '<textarea id="forgePaste" class="input forge-paste" rows="4" spellcheck="false" placeholder="{\"log\": {\"entries\": [...]}}"></textarea>' +
      '<details class="forge-help" id="forgeHelp"><summary>How to save a .har file, and optional live capture</summary>' +
        '<ol id="forgeSteps" class="forge-steps"></ol>' +
        '<p class="ds-footnote" id="forgeLive"></p>' +
        '<pre id="forgeInstall" class="ds-data-output" tabindex="0" hidden></pre></details>' +
      '<p id="forgeStatus" class="ds-footnote" role="status" aria-live="polite">Choose a .har file or paste one to begin.</p>' +
      '<div id="forgeSummary" class="forge-summary" hidden>' +
        '<p id="forgeCounts" class="ds-footnote"></p>' +
        '<div class="forge-table-wrap"><table class="forge-table" aria-label="Discovered API endpoints">' +
          '<thead><tr><th>Method</th><th>Endpoint</th><th>Name</th><th>Query</th><th>Calls</th></tr></thead>' +
          '<tbody id="forgeRows"></tbody></table></div>' +
        '<p id="forgeRedaction" class="ds-footnote"></p>' +
        '<div class="ds-data-controls forge-options">' +
          '<label><input type="checkbox" id="forgePy" checked> Python</label>' +
          '<label><input type="checkbox" id="forgeTs" checked> TypeScript</label>' +
          '<label><input type="checkbox" id="forgeSkill" checked> Mewlith Skill</label>' +
          '<label title="Asks your configured AI to suggest clearer method names and docstrings. Only the scrubbed endpoint summary is sent.">' +
            '<input type="checkbox" id="forgeRefine"> Improve names with AI</label>' +
          '<label for="forgeName">Client name</label>' +
          '<input id="forgeName" class="input" maxlength="60" placeholder="Optional, e.g. Shop">' +
          '<button id="forgeGenerate" class="btn sm primary" type="button">Generate client</button></div>' +
      '</div>' +
      '<div id="forgeOutput" class="forge-output"></div>' +
    '</div></section>';

  const el = (id) => root.querySelector("#" + id);
  let harText = "";
  let summary = null;
  let busy = false;

  function show(message, bad = false) {
    const n = el("forgeStatus");
    n.textContent = message;
    n.classList.toggle("ds-error", bad);
  }

  async function loadStatus() {
    try {
      const s = await api("/api/forge/status");
      const steps = el("forgeSteps");
      steps.replaceChildren(...(s.manual_steps || []).map((t) => h("li", "", t)));
      el("forgeLive").textContent = s.message || "";
      const pre = el("forgeInstall");
      if (s.install_command) { pre.textContent = s.install_command; pre.hidden = false; }
      else pre.hidden = true;
    } catch (err) {
      el("forgeLive").textContent = "Could not check live capture: " + (err?.message || "unknown error");
    }
  }

  el("forgeFile").addEventListener("change", async () => {
    const file = el("forgeFile").files && el("forgeFile").files[0];
    if (!file) return;
    if (file.size > MAX_FILE_BYTES) { show("This capture is too large (over 60 MB).", true); return; }
    try {
      harText = await file.text();
      el("forgePaste").value = "";
      show(`Loaded ${file.name} (${Math.max(1, Math.round(file.size / 1024))} KB). Press Inspect.`);
    } catch {
      show("Could not read that file.", true);
    }
  });

  function currentHar() {
    const pasted = el("forgePaste").value.trim();
    return pasted || harText;
  }

  function drawSummary(s) {
    summary = s;
    const f = s.filtered || {};
    el("forgeCounts").textContent = `${s.entries_total} requests read: ${f.api || 0} API calls kept, ` +
      `${f.static || 0} static files, ${f.tracker || 0} analytics/tracking and ${f.other || 0} other requests filtered out. ` +
      `${(s.endpoints || []).length} endpoints found.`;
    const rows = el("forgeRows");
    rows.replaceChildren();
    for (const ep of s.endpoints || []) {
      const tr = h("tr");
      tr.append(h("td", "forge-method", ep.method));
      const path = h("td", "forge-path", ep.path + (ep.kind === "graphql" && ep.graphql
        ? ` (${ep.graphql.operation}${ep.graphql.operation_name ? " " + ep.graphql.operation_name : ""})` : ""));
      tr.append(path, h("td", "", ep.name || ""));
      tr.append(h("td", "", (ep.query || []).map((q) => q.name + (q.sensitive ? " (from env)" : "")).join(", ")));
      tr.append(h("td", "", String(ep.calls || 0)));
      rows.append(tr);
    }
    const r = s.redaction || {};
    const removed = Object.entries(r.removed || {}).map(([k, v]) => `${k} x${v}`).join(", ");
    el("forgeRedaction").textContent = r.total
      ? `Removed ${r.total} credential values (${removed}). Generated clients read them from: ${(r.env_vars || []).join(", ")}.`
      : "No credentials were found in this capture.";
    el("forgeSummary").hidden = false;
  }

  el("forgeInspect").addEventListener("click", async () => {
    const har = currentHar();
    if (!har) { show("Choose a .har file or paste HAR JSON first.", true); return; }
    if (busy) return;
    busy = true; show("Inspecting capture...");
    el("forgeOutput").replaceChildren();
    try {
      const s = await api("/api/forge/inspect", { har });
      drawSummary(s);
      show(s.endpoints.length ? "Inspection complete. Review the endpoints, then generate a client."
        : "No JSON, REST or GraphQL API calls were found. Record the page while its data loads.", !s.endpoints.length);
    } catch (err) {
      el("forgeSummary").hidden = true;
      show("Inspect failed: " + (err?.message || "unknown error"), true);
    } finally { busy = false; }
  });

  function codeBlock(title, text, fileName) {
    const wrap = h("div", "forge-block");
    const head = h("div", "forge-block-head");
    head.append(h("h4", "", title));
    const dl = h("button", "btn sm", "Download");
    dl.type = "button";
    dl.addEventListener("click", () => {
      const url = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
      const a = document.createElement("a");
      a.href = url; a.download = fileName; document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    head.append(dl);
    const pre = h("pre", "ds-data-output forge-code");
    pre.tabIndex = 0;
    pre.setAttribute("role", "region");
    pre.setAttribute("aria-label", title);
    pre.textContent = text; // the shared copy button is added to every <pre> automatically
    wrap.append(head, pre);
    return wrap;
  }

  el("forgeGenerate").addEventListener("click", async () => {
    if (!summary || busy) return;
    const languages = [];
    if (el("forgePy").checked) languages.push("python");
    if (el("forgeTs").checked) languages.push("typescript");
    if (!languages.length) { show("Tick Python, TypeScript or both.", true); return; }
    busy = true; show("Generating...");
    try {
      const body = { summary, languages, skill: el("forgeSkill").checked, refine: el("forgeRefine").checked };
      const name = el("forgeName").value.trim();
      if (name) body.client_name = name;
      const g = await api("/api/forge/generate", body);
      const out = el("forgeOutput");
      out.replaceChildren();
      if (g.refinement && el("forgeRefine").checked) {
        out.append(h("p", "ds-footnote", g.refinement.refined ? "AI suggested clearer method names and docstrings."
          : (g.refinement.reason || "AI refinement was not available; built-in names were used.")));
      }
      if (g.env_vars && g.env_vars.length) {
        out.append(codeBlock("Set these environment variables before running the client", g.env_vars.map((v) => `${v}=`).join("\n"), "api-forge-env.txt"));
      }
      const files = g.files || {};
      if (files["client.py"]) out.append(codeBlock("Python client (client.py)", files["client.py"], "client.py"));
      if (g.examples && g.examples.python) out.append(codeBlock("Python example", g.examples.python, "example.py"));
      if (files["client.ts"]) out.append(codeBlock("TypeScript client (client.ts)", files["client.ts"], "client.ts"));
      if (g.examples && g.examples.typescript) out.append(codeBlock("TypeScript example", g.examples.typescript, "example.ts"));
      if (g.skill) out.append(codeBlock("Mewlith Skill (SKILL.md)", g.skill, "SKILL.md"));
      show("Client generated. Use the copy button on each block, or Download.");
    } catch (err) {
      show("Generate failed: " + (err?.message || "unknown error"), true);
    } finally { busy = false; }
  });

  el("forgeClear").addEventListener("click", () => {
    harText = ""; summary = null;
    el("forgeFile").value = ""; el("forgePaste").value = "";
    el("forgeSummary").hidden = true; el("forgeOutput").replaceChildren();
    show("Choose a .har file or paste one to begin.");
  });

  void loadStatus();
  return { refresh: loadStatus };
}
