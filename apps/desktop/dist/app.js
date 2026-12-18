// The app's own sign-in screen. It talks only to the app (Tauri commands), never to the network:
// the Rust side does the HTTPS calls, keeps the device key in the OS credential store and opens the
// Mewlith page in this window.
const invoke = (cmd, args) => window.__TAURI__.core.invoke(cmd, args);
const $ = (s) => document.querySelector(s);
const params = new URLSearchParams(location.search);

function busy(text) {
  $("#busy").hidden = !text;
  $("#busyText").textContent = text || "";
  document.querySelectorAll("button:not([data-chrome])").forEach((b) => { b.disabled = !!text; });
}
function note(text, ok = false) {
  const n = $("#note");
  n.hidden = !text;
  n.textContent = text || "";
  n.className = "note" + (ok ? " ok" : "");
}
function errText(e) { return typeof e === "string" ? e : (e && e.message) || String(e); }

let info = null;
let refreshing = false;
let installing = false;

// Recheck after the external installer finishes without overwriting a sign-in draft.
async function refreshInfo() {
  if (refreshing || !$("#busy").hidden) return;
  refreshing = true;
  $("#refreshBtn").disabled = true;
  try { info = await invoke("app_info"); draw(false); }
  catch (e) { note(errText(e)); }
  finally { refreshing = false; $("#refreshBtn").disabled = false; }
}

function draw(fillForm = true) {
  const platform = info.windows ? "Windows" : info.mac ? "macOS" : "Linux";
  $("#ver").textContent = `${platform} app ${info.version} ${info.channel || ""}`.trim();
  $("#chan").hidden = !info.channel;
  if (fillForm) {
    $("#server").value = info.server || "";
    $("#username").value = info.username || "";
    $("#device").value = info.device_name || "";
  }
  const signed = info.signed_in && info.server;
  $("#signedIn").hidden = !signed;
  $("#signForm").hidden = !!signed;
  if (signed) { $("#siUser").textContent = info.username || "you"; $("#siServer").textContent = info.server; }
  const e = info.engine;
  $("#engineState").className = "small " + (e || info.engine_running ? "ok-dot" : "no-dot");
  const old = !!(e && e.outdated);
  $("#engineState").textContent = old
    ? `Engine ${e.version} found, but this app uses ${e.wanted}. Update it to get Offline AI and the latest fixes.`
    : info.engine_running ? "A Mewlith engine is already running on this PC."
    : e ? `Engine found (${e.how}${e.version ? ", " + e.version : ""}).` : "The local engine is not installed yet.";
  // An engine from before the rename (still running, or installed) shows the old AutoMoto AI window: say so.
  const run = info.running && info.running.legacy ? info.running : null;
  if (run) {
    $("#engineState").className = "small no-dot";
    $("#engineState").textContent = `An old engine (${run.brand || "AutoMoto AI"} ${run.version}) is still running on this PC. It is older than this app, so it shows the old look without the new features. Close it to start Mewlith.`;
  } else if (e && e.legacy) {
    $("#engineState").className = "small no-dot";
    $("#engineState").textContent = `The installed engine (${e.version || "old"}) is older than this app (or from before the rename to Mewlith), so it would open the old look without the new features. Update it.`;
  }
  $("#replaceBtn").hidden = !run;
  const missing = !e && !info.engine_running;
  $("#installBtn").hidden = !(missing || old);
  $("#installBtn").textContent = old ? "Update the local engine" : "Install the local engine";
  $("#installHelp").hidden = !(missing || old);
  if (!info.windows) {
    $("#cmd").textContent = "bash scripts/install.sh";
    $("#cmdHint").textContent = "Run the installer in a terminal (from the folder you cloned the repo into):";
    $("#store").textContent = info.mac ? "the macOS Keychain" : "your login keyring";
  }
}

async function openAccount() {
  busy("Opening your Mewlith account…");
  try {
    const r = await invoke("open_account");
    if (r && r.signed_out) { busy(""); info.signed_in = false; draw(); note(r.message || "This device was signed out - sign in again."); $("#password").focus(); }
  } catch (e) { busy(""); note(errText(e)); }
}

async function startLocal(replaceOld = false) {
  busy("Starting Mewlith on this PC… (the first start can take a minute)");
  try {
    const r = await invoke("start_local", { replaceOld: replaceOld === true });
    if (r && r.missing) { busy(""); info.engine = null; info.engine_running = false; draw(false); note("Install the local engine first (see Work on this computer)."); }
  } catch (e) {
    busy("");
    const text = errText(e);
    // the app refuses to open an engine from before the rename without saying so
    if (text.startsWith("OLD_ENGINE_RUNNING|")) { await refreshInfo(); $("#replaceBtn").hidden = false; note(text.slice(text.indexOf("|") + 1)); }
    else if (text.startsWith("OLD_ENGINE_INSTALLED|")) { await refreshInfo(); $("#installBtn").hidden = false; $("#installBtn").textContent = "Update the local engine"; $("#installHelp").hidden = true; note(text.slice(text.indexOf("|") + 1)); }
    else note(text);
  }
}

async function signIn(ev) {
  ev.preventDefault();
  note("");
  busy("Signing in…");
  try {
    await invoke("sign_in", { server: $("#server").value, username: $("#username").value, password: $("#password").value, deviceName: $("#device").value });
    $("#password").value = "";
    $("#password").type = "password";
    $("#showPassword").textContent = "Show";
    $("#showPassword").setAttribute("aria-pressed", "false");
    $("#showPassword").setAttribute("aria-label", "Show password");
    // Keep the launcher consistent if opening the account fails after a successful login.
    info = await invoke("app_info"); draw();
    await openAccount();
  } catch (e) { busy(""); note(errText(e)); $("#password").select(); }
}

async function main() {
  try { info = await invoke("app_info"); } catch (e) { note(errText(e)); return; }
  draw();
  $("#signIn").addEventListener("submit", signIn);
  $("#openBtn").addEventListener("click", openAccount);
  $("#outBtn").addEventListener("click", async () => {
    busy("Signing out…");
    try {
      const result = await invoke("sign_out");
      busy(""); info.signed_in = false; draw();
      note(result.revoked
        ? "Signed out. The device token was cancelled on the server."
        : "Signed out locally, but the server could not confirm revocation. Open Account → My devices once connected to revoke this device.", result.revoked);
    } catch (e) { busy(""); note(errText(e)); }
  });
  $("#localBtn").addEventListener("click", () => startLocal());
  $("#replaceBtn").addEventListener("click", () => startLocal(true));
  $("#refreshBtn").addEventListener("click", refreshInfo);
  window.addEventListener("focus", () => { if (installing) refreshInfo(); });
  $("#showPassword").addEventListener("click", () => {
    const show = $("#password").type === "password";
    $("#password").type = show ? "text" : "password";
    $("#showPassword").textContent = show ? "Hide" : "Show";
    $("#showPassword").setAttribute("aria-label", show ? "Hide password" : "Show password");
    $("#showPassword").setAttribute("aria-pressed", String(show));
  });
  const showEngineProgress = (pct, msg) => {
    const box = $("#engineProgress");
    if (!box) return;
    box.hidden = false;
    $("#epPct").textContent = Math.max(0, Math.min(100, Math.round(pct || 0))) + "%";
    $("#epMsg").textContent = msg || "Updating Mewlith engine…";
    $("#epBar").style.width = Math.max(0, Math.min(100, Math.round(pct || 0))) + "%";
  };
  if (window.__TAURI__?.event?.listen) {
    window.__TAURI__.event.listen("engine-install-progress", (ev) => {
      const p = ev && ev.payload ? ev.payload : {};
      showEngineProgress(p.percent, p.message);
    });
  }
  $("#installBtn").addEventListener("click", async () => {
    note("");
    installing = true;
    showEngineProgress(5, info.engine && info.engine.outdated ? "Updating Mewlith engine…" : "Installing Mewlith engine…");
    busy(info.engine && info.engine.outdated ? "Updating Mewlith engine…" : "Installing Mewlith engine…");
    try {
      await invoke("install_engine");
      showEngineProgress(100, "Mewlith engine is ready. Starting local mode…");
      busy("");
      await refreshInfo();
      await startLocal();
    } catch (e) {
      busy("");
      note(errText(e));
    } finally {
      installing = false;
      const box = $("#engineProgress"); if (box) box.hidden = true;
    }
  });
  document.querySelectorAll("[data-link]").forEach((a) => a.addEventListener("click", (ev) => { ev.preventDefault(); invoke("open_link", { which: a.dataset.link }).catch((e) => note(errText(e))); }));
  if (params.get("note") === "signed-out") note("Signed out of this device.", true);
  if (params.get("note") === "revocation-unconfirmed") note("Signed out locally. Server revocation could not be confirmed; revoke this device in Account → My devices when connected.");
  // open what was used last time, unless the user came back here on purpose
  if (params.get("auto") === "local") return startLocal();
  if (params.get("home") === "1") return;
  if (info.mode === "account" && info.signed_in) return openAccount();
  // an outdated engine stays on this screen once, so the Update button is seen
  const oldRunning = !!(info.running && info.running.legacy);
  if (info.mode === "local" && (info.engine || info.engine_running) && !(info.engine && info.engine.outdated) && !oldRunning) return startLocal();
  (info.server ? $("#username") : $("#server")).focus();
}

main();
