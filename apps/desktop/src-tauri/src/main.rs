// Mewlith desktop app (Windows first; macOS and Linux build from the same code).
//
// The window opens on a small sign-in screen that ships inside the app (dist/). From there:
//   * Mewlith account: sign in to a Mewlith account server (hosted mode). Chats, files, memory and
//     usage time live on that server, so every device signed in to the account sees the same things.
//   * Local mode: no account; start (or open) the Mewlith engine installed on this computer.
// Either way the window then shows the normal Mewlith page. Those pages get no access to the app's
// native commands: only the bundled sign-in screen can call them (capabilities/default.json, and every
// command checks the caller again).
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod account;
mod chrome;
mod engine_guard;
mod local;
mod migrate;
mod native_launch_mode;
#[cfg(all(windows, debug_assertions, feature = "native-consent-shell"))]
mod native_shell;
mod settings;
mod update;

use std::process::Child;
use std::sync::Mutex;

use serde_json::{json, Value};
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::{AppHandle, Emitter, Manager, RunEvent, WebviewUrl, WebviewWindow, WebviewWindowBuilder};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons};
use tauri_plugin_opener::OpenerExt;
use url::Url;

/// Default account server baked in at build time (repository variable MEWLITH_DEFAULT_SERVER in CI).
const DEFAULT_SERVER: Option<&str> = match option_env!("MEWLITH_DEFAULT_SERVER") {
    Some(v) => Some(v),
    None => option_env!("AUTOMOTO_DEFAULT_SERVER"), // the CI variable's name before the rename
};
const CHANNEL: &str = "Release";

/// "Beta" for a pre-release version such as 5.6.2-beta.1 (it used to say "Release" there), else CHANNEL.
fn channel() -> &'static str {
    if env!("CARGO_PKG_VERSION").contains('-') { "Beta" } else { CHANNEL }
}

/// Show an in-app themed dialog (window.mewlithAbout / window.mewlithUpdates in the Mewlith page) instead of a
/// plain Windows message box. Pages without those functions (the start page, an older engine) ask for the
/// native box via `fallback`, so the user always sees an answer.
fn page_dialog(app: &AppHandle, func: &str, payload: &Value, fallback: &str) -> bool {
    let Some(window) = app.get_webview_window("main") else { return false };
    let fb = serde_json::to_string(fallback).unwrap_or_else(|_| "\"\"".into());
    let script = format!(
        "(function(){{var f=window.{func};var p={payload};if(typeof f==='function'){{f(p);}}else if(window.__TAURI_INTERNALS__){{window.__TAURI_INTERNALS__.invoke('chrome_action',{{action:{fb}}});}}}})();"
    );
    window.eval(script).is_ok()
}
const TITLE: &str = "Mewlith";
const GUIDE: &str = "https://ymmiah.github.io/AutoMotoAI/GUI-GUIDE.html";
const STORE: &str = "https://apps.microsoft.com/detail/9N9J7FLSSFG8";
const LINKS: &[(&str, &str)] = &[
    ("guide", GUIDE),
    ("app-guide", "https://ymmiah.github.io/AutoMotoAI/GUI-GUIDE.html#0-the-windows-app"),
    ("install", "https://ymmiah.github.io/AutoMotoAI/INSTALL.html#windows-app"),
    ("hosting", "https://ymmiah.github.io/AutoMotoAI/HOSTING.html"),
    ("store", STORE),
    ("releases", "https://github.com/ymmiah/AutoMotoAI/releases/latest"),
];

struct AppState {
    home: Mutex<Option<Url>>,        // the bundled sign-in screen
    server: Mutex<Option<Url>>,      // the account server the window may show
    local_child: Mutex<Option<Child>>,
    launch_token: String,            // for the local engine this app starts
}

fn random_token() -> String {
    let mut buf = [0u8; 32];
    getrandom::getrandom(&mut buf).expect("no OS random source");
    buf.iter().map(|b| format!("{b:02x}")).collect()
}

fn is_app_page(u: &Url) -> bool {
    u.scheme() == "tauri" || matches!(u.host_str(), Some("tauri.localhost"))
}

fn same_origin(a: &Url, b: &Url) -> bool {
    a.origin() == b.origin()
}


/// Validate that a URL is safe to hand to the OS default browser (only http, https, or mailto).
fn validate_external_url(raw: &str) -> Result<Url, String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Err("Empty URL.".into());
    }
    let parsed = Url::parse(trimmed).map_err(|e| format!("Invalid URL: {e}"))?;
    match parsed.scheme() {
        "https" | "http" | "mailto" => Ok(parsed),
        other => Err(format!("Blocked unsupported URL scheme: {other}")),
    }
}

/// Pass exactly one validated URL to the native opener. If the OS cannot open
/// it, fail closed; never reinterpret a URL through a command shell.
fn open_validated_url<E>(
    raw: &str,
    opener: impl FnOnce(&str) -> Result<(), E>,
) -> Result<(), String> {
    let parsed = validate_external_url(raw)?;
    opener(parsed.as_str()).map_err(|_| "Could not open the URL in the system default browser.".into())
}

/// The locked Tauri opener enables its Windows ShellExecute implementation.
/// No custom cmd.exe, shell or process-launch fallback is allowed.
fn open_url_in_default_browser(app: &AppHandle, raw: &str) -> Result<(), String> {
    open_validated_url(raw, |url| app.opener().open_url(url, None::<&str>))
}
/// Spawn opening an external URL off the WebView2 COM callback thread so Windows never blocks or silently drops it.
fn spawn_open_url(app: &AppHandle, url: String) {
    let handle = app.clone();
    tauri::async_runtime::spawn_blocking(move || {
        if let Err(err) = open_url_in_default_browser(&handle, &url) {
            let _ = err; // Do not log URLs, query parameters or OS error details.
            eprintln!("mewlith: failed to open external URL");
        }
    });
}

/// Where the window may go. Everything else opens in the normal web browser.
fn navigation_allowed(app: &AppHandle, u: &Url) -> bool {
    if u.scheme() == "mewlith" && u.host_str() == Some("switch-mode") {
        let handle = app.clone();
        tauri::async_runtime::spawn(async move { go_home(&handle, ""); });
        return false;
    }
    if is_app_page(u) || u.as_str() == "about:blank" {
        return true;
    }
    let st = app.state::<AppState>();
    if let Some(s) = st.server.lock().unwrap().as_ref() {
        if same_origin(s, u) {
            return true;
        }
    }
    let local = local::base_url();
    if same_origin(&local, u) || (u.scheme() == "http" && u.host_str() == Some("localhost") && u.port() == Some(local::PORT)) {
        return true;
    }
    if matches!(u.scheme(), "https" | "http" | "mailto") {
        spawn_open_url(app, u.as_str().to_string());
    }
    false
}

fn main_window(app: &AppHandle) -> Result<WebviewWindow, String> {
    app.get_webview_window("main").ok_or_else(|| "no window".to_string())
}

/// Native commands are for the bundled sign-in screen only, never for a server's pages.
fn check_caller(w: &tauri::Webview) -> Result<(), String> {
    match w.url() {
        Ok(u) if is_app_page(&u) => Ok(()),
        _ => Err("not allowed from this page".into()),
    }
}

fn go_home(app: &AppHandle, note: &str) {
    let st = app.state::<AppState>();
    let home = st.home.lock().unwrap().clone();
    if let (Some(mut h), Ok(w)) = (home, main_window(app)) {
        h.set_query(Some(&format!("home=1{}", if note.is_empty() { String::new() } else { format!("&note={note}") })));
        let _ = w.navigate(h);
    }
}

fn device_default_name() -> String {
    let host = std::env::var("COMPUTERNAME").or_else(|_| std::env::var("HOSTNAME")).unwrap_or_else(|_| "This PC".into());
    let os = if cfg!(windows) { "Windows" } else if cfg!(target_os = "macos") { "Mac" } else { "Linux" };
    format!("{host} ({os} app)")
}

// -- commands for the sign-in screen -------------------------------------------------------------
#[tauri::command]
async fn app_info(app: AppHandle, webview: tauri::Webview) -> Result<Value, String> {
    check_caller(&webview)?;
    let s = settings::load(&app);
    let server = if s.server.is_empty() { DEFAULT_SERVER.unwrap_or("").to_string() } else { s.server.clone() };
    let signed_in = account::server_origin(&server).ok().and_then(|o| account::load_token(&o)).is_some();
    let engine = local::find_engine();
    let wanted = engine_version(env!("CARGO_PKG_VERSION"));
    // Who is already on the engine port? An engine from before the rename still shows the old AutoMoto AI window.
    let running = if local::port_busy() { local::probe_running().await } else { None };
    Ok(json!({
        "version": env!("CARGO_PKG_VERSION"),
        "channel": channel(),
        "default_server": DEFAULT_SERVER.unwrap_or(""),
        "server": server,
        "username": s.username,
        "device_name": if s.device_name.is_empty() { device_default_name() } else { s.device_name },
        "mode": s.mode,
        "signed_in": signed_in,
        "engine": engine.as_ref().map(|(p, how)| {
            // An engine installed by an older app (e.g. from the Store) doesn't update itself when the app does,
            // and so lacks newer features such as Offline AI: offer to update it. A custom MEWLITH_PYTHON (or AUTOMOTO_PYTHON) is left alone.
            let version = local::installed_version(p);
            let custom = matches!(*how, "MEWLITH_PYTHON" | "AUTOMOTO_PYTHON");
            // an engine from before the rename is offered the same one-click update (it installs as Mewlith)
            let outdated = !custom && (*how == local::LEGACY_HOW || version.as_deref().is_some_and(|v| v != wanted));
            let legacy = local::installed_is_stale(p, how, &wanted);
            json!({"path": p.display().to_string(), "how": how, "version": version, "wanted": wanted, "outdated": outdated, "legacy": legacy})
        }),
        "engine_running": local::port_busy(),
        "running": running.as_ref().map(|r| json!({"brand": r.brand, "version": r.version, "legacy": engine_guard::running_is_stale(r, &wanted)})),
        "windows": cfg!(windows),
        "mac": cfg!(target_os = "macos"),
        "install": update::dialog_install(update::runtime_kind(store_package()), update::Channel::of(env!("CARGO_PKG_VERSION"))),
    }))
}

#[tauri::command]
async fn sign_in(app: AppHandle, webview: tauri::Webview, server: String, username: String, password: String,
                 device_name: String) -> Result<Value, String> {
    check_caller(&webview)?;
    let origin = account::server_origin(&server)?;
    let user = username.trim().to_lowercase();
    if user.is_empty() || password.is_empty() {
        return Err("Type your username and password".into());
    }
    let name = if device_name.trim().is_empty() { device_default_name() } else { device_name.trim().to_string() };
    let got = account::device_login(&origin, &user, &password, &name).await?;
    drop(password);
    account::save_token(&origin, &got.token)?;
    let mut s = settings::load(&app);
    s.server = account::origin_key(&origin);
    s.username = user;
    s.device_name = name;
    s.mode = "account".into();
    settings::save(&app, &s)?;
    Ok(json!({"ok": true, "user": got.user}))
}

#[tauri::command]
async fn open_account(app: AppHandle, webview: tauri::Webview) -> Result<Value, String> {
    check_caller(&webview)?;
    let mut s = settings::load(&app);
    let origin = account::server_origin(&s.server)?;
    let Some(token) = account::load_token(&origin) else {
        return Ok(json!({"signed_out": true, "message": "Sign in to continue"}));
    };
    match account::launch_url(&origin, &token).await? {
        account::Launch::SignedOut(msg) => {
            account::forget_token(&origin);
            Ok(json!({"signed_out": true, "message": msg}))
        }
        account::Launch::Url(link) => {
            *app.state::<AppState>().server.lock().unwrap() = Some(origin);
            s.mode = "account".into();
            let _ = settings::save(&app, &s);
            main_window(&app)?.navigate(link).map_err(|e| e.to_string())?;
            Ok(json!({"ok": true}))
        }
    }
}

#[tauri::command]
async fn sign_out(app: AppHandle, webview: tauri::Webview) -> Result<Value, String> {
    check_caller(&webview)?;
    let revoked = sign_out_inner(&app).await;
    Ok(json!({"ok": true, "revoked": revoked}))
}

async fn sign_out_inner(app: &AppHandle) -> bool {
    let mut s = settings::load(app);
    let mut revoked = true;
    if let Ok(origin) = account::server_origin(&s.server) {
        if let Some(tok) = account::load_token(&origin) {
            revoked = account::device_logout(&origin, &tok).await;
        }
        account::forget_token(&origin);
    }
    *app.state::<AppState>().server.lock().unwrap() = None;
    s.mode.clear();
    let _ = settings::save(app, &s);
    revoked
}

#[tauri::command]
async fn start_local(app: AppHandle, webview: tauri::Webview, replace_old: Option<bool>) -> Result<Value, String> {
    check_caller(&webview)?;
    let link = start_local_inner(&app, replace_old.unwrap_or(false)).await?;
    match link {
        None => Ok(json!({"missing": true})),
        Some(url) => {
            let mut s = settings::load(&app);
            s.mode = "local".into();
            let _ = settings::save(&app, &s);
            main_window(&app)?.navigate(url).map_err(|e| e.to_string())?;
            Ok(json!({"ok": true}))
        }
    }
}

/// Error prefixes the launcher screen (dist/app.js) recognises; the text after `|` is shown to the user.
const OLD_ENGINE_RUNNING: &str = "OLD_ENGINE_RUNNING|";
const OLD_ENGINE_INSTALLED: &str = "OLD_ENGINE_INSTALLED|";

async fn start_local_inner(app: &AppHandle, replace_old: bool) -> Result<Option<Url>, String> {
    let st = app.state::<AppState>();
    let ours = st.local_child.lock().unwrap().is_some();
    if local::port_busy() && !ours {
        // Never attach to an engine from before the rename without saying so: it opens the old AutoMoto AI window.
        if let Some(r) = local::probe_running().await.filter(|r| engine_guard::running_is_stale(r, &engine_version(env!("CARGO_PKG_VERSION")))) {
            if !replace_old {
                return Err(format!(
                    "{OLD_ENGINE_RUNNING}An old engine ({} {}) is still running on this PC, so the window would show the old look without the new features. Close it and start the new Mewlith engine?",
                    if r.brand.is_empty() { "AutoMoto AI" } else { r.brand.as_str() },
                    r.version
                ));
            }
            local::stop_listener().await?;
        } else {
            return local::launch_running().await.map(Some);
        }
    }
    if !ours {
        let Some((python, how)) = local::find_engine() else { return Ok(None) };
        if local::installed_is_stale(&python, how, &engine_version(env!("CARGO_PKG_VERSION"))) {
            return Err(format!(
                "{OLD_ENGINE_INSTALLED}The engine installed on this PC ({}) is older than this app. Click \"Update the local engine\" to upgrade it automatically inside Mewlith.",
                local::installed_version(&python).unwrap_or_else(|| "old".into())
            ));
        }
        let log = app.path().app_log_dir().ok().map(|d| {
            let _ = std::fs::create_dir_all(&d);
            d.join("local-engine.log")
        });
        let package = if store_package() { Some("msix") } else { None };
        let child = local::start(&python, &st.launch_token, log, package)?;
        *st.local_child.lock().unwrap() = Some(child);
    }
    let mut child = st.local_child.lock().unwrap().take();
    let res = local::wait_healthy(&mut child, 90).await;
    *st.local_child.lock().unwrap() = child;
    res?;
    let mut url = local::base_url();
    url.set_query(Some(&format!("launch={}&app=1", st.launch_token)));
    Ok(Some(url))
}

/// Parse structured headless installer output lines ("MEWLITH_STEP|<pct>|<message>").
fn parse_install_step(line: &str) -> Option<(u8, String)> {
    let rest = line.trim().strip_prefix("MEWLITH_STEP|")?;
    let (pct_s, msg) = rest.split_once('|')?;
    let pct = pct_s.trim().parse::<u8>().ok()?.min(100);
    let text = msg.trim();
    if text.is_empty() { return None; }
    Some((pct, text.to_string()))
}

#[tauri::command]
async fn install_engine(app: AppHandle, webview: tauri::Webview) -> Result<Value, String> {
    check_caller(&webview)?;
    // Stop any running local engine first so files are not locked during an in-place upgrade.
    if local::port_busy() {
        let _ = local::stop_listener().await;
    }
    let engine_ver = engine_version(env!("CARGO_PKG_VERSION"));
    let log_path = app.path().app_log_dir().ok().map(|d| {
        let _ = std::fs::create_dir_all(&d);
        d.join("engine-install.log")
    });

    #[cfg(windows)]
    let mut command = {
        use std::os::windows::process::CommandExt;
        let script = app
            .path()
            .resolve("resources/install.ps1", tauri::path::BaseDirectory::Resource)
            .map_err(|e| e.to_string())?;
        let mut cmd = std::process::Command::new("powershell.exe");
        cmd.args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-File"])
            .arg(script)
            .args(["-Version", &engine_ver, "-Yes", "-Headless"]);
        let wheel = app.path()
            .resolve(format!("resources/mewlith-{engine_ver}-py3-none-any.whl"), tauri::path::BaseDirectory::Resource)
            .map_err(|e| e.to_string())?;
        if store_package() || wheel.is_file() {
            if !wheel.is_file() {
                return Err("The bundled engine is missing. Repair or reinstall Mewlith from the Microsoft Store.".into());
            }
            let checksum = std::fs::read_to_string(wheel.with_extension("whl.sha256"))
                .map_err(|e| format!("Couldn't read the bundled engine checksum: {e}"))?;
            let checksum = checksum.trim();
            if checksum.len() != 64 || !checksum.chars().all(|c| c.is_ascii_hexdigit()) {
                return Err("The bundled engine checksum is invalid. Repair the app from the Microsoft Store.".into());
            }
            cmd.arg("-Wheel").arg(wheel).arg("-Sha256").arg(checksum);
        }
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW - never show a console window
        cmd
    };

    #[cfg(not(windows))]
    let mut command = {
        let script = app
            .path()
            .resolve("resources/install.sh", tauri::path::BaseDirectory::Resource)
            .map_err(|e| e.to_string())?;
        let mut cmd = std::process::Command::new("bash");
        cmd.arg(script).args(["--version", &engine_ver, "--yes", "--headless"]);
        cmd
    };

    let _ = app.emit("engine-install-progress", json!({"percent": 5, "message": "Preparing Mewlith engine update…"}));
    let app_clone = app.clone();
    let result = tauri::async_runtime::spawn_blocking(move || -> Result<(), String> {
        use std::io::{BufRead, BufReader, Write};
        use std::process::Stdio;
        command.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
        let mut child = command.spawn().map_err(|e| format!("Could not start the engine updater: {e}"))?;
        let mut log_file = log_path.as_ref().and_then(|p| std::fs::File::create(p).ok());
        let stdout = child.stdout.take();
        let stderr = child.stderr.take();
        let err_handle = std::thread::spawn(move || -> Vec<String> {
            let mut lines = Vec::new();
            if let Some(s) = stderr {
                for l in BufReader::new(s).lines().map_while(Result::ok) {
                    lines.push(l);
                }
            }
            lines
        });
        let mut pct: u8 = 10;
        if let Some(s) = stdout {
            for line in BufReader::new(s).lines().map_while(Result::ok) {
                if let Some(f) = log_file.as_mut() {
                    let _ = writeln!(f, "{line}");
                }
                if let Some((p, msg)) = parse_install_step(&line) {
                    pct = p;
                    let _ = app_clone.emit("engine-install-progress", json!({"percent": pct, "message": msg}));
                } else if let Some(msg) = line.trim().strip_prefix("MEWLITH_LOG|") {
                    pct = (pct + 8).min(92);
                    let _ = app_clone.emit("engine-install-progress", json!({"percent": pct, "message": msg.trim()}));
                }
            }
        }
        let err_lines = err_handle.join().unwrap_or_default();
        if let Some(f) = log_file.as_mut() {
            for l in &err_lines {
                let _ = writeln!(f, "[stderr] {l}");
            }
        }
        let status = child.wait().map_err(|e| format!("Engine updater interrupted: {e}"))?;
        if status.success() {
            let _ = app_clone.emit("engine-install-progress", json!({"percent": 100, "message": "Mewlith engine is ready."}));
            let _ = app_clone.emit("engine-install-done", json!({"ok": true}));
            Ok(())
        } else {
            let tail = err_lines.last().cloned().unwrap_or_else(|| format!("exit code {:?}", status.code()));
            let _ = app_clone.emit("engine-install-error", json!({"error": tail}));
            Err(format!("Engine update did not finish ({tail})."))
        }
    })
    .await
    .map_err(|e| format!("Engine updater task failed: {e}"))?;

    result?;
    Ok(json!({"started": true, "installed": true}))
}

/// The engine release that matches this app: "5.6.0-beta.1" -> "5.6.0b1" (PEP 440), "5.6.0" -> "5.6.0".
fn engine_version(app_version: &str) -> String {
    match app_version.split_once("-beta.") {
        Some((base, n)) => format!("{base}b{n}"),
        None => app_version.to_string(),
    }
}

/// Menu actions from the custom caption. The same ids as the native menu.
/// Allowed on the sign-in page and on the page the window is showing (see capabilities/chrome.json).
#[tauri::command]
fn chrome_action(app: AppHandle, action: String) -> Result<(), String> {
    match action.as_str() {
        "home" | "reload" | "updates" | "signout" | "quit" | "guide" | "store" | "releases" | "log" | "about"
        | "about-native" | "updates-native" | "install-update" | "cancel-update" => {
            on_menu(&app, &action);
            Ok(())
        }
        _ => Err("unknown window action".into()),
    }
}

#[tauri::command]
fn open_link(app: AppHandle, webview: tauri::Webview, which: String) -> Result<(), String> {
    check_caller(&webview)?;
    let url = LINKS.iter().find(|(k, _)| *k == which).map(|(_, u)| *u).ok_or("unknown link")?;
    open_url_in_default_browser(&app, url)
}

/// Open an external http/https/mailto URL in the system default browser (called after user permission prompt).
#[tauri::command]
async fn open_external_url(app: AppHandle, url: String) -> Result<(), String> {
    let parsed = validate_external_url(&url)?;
    let target = parsed.as_str().to_string();
    tauri::async_runtime::spawn_blocking(move || open_url_in_default_browser(&app, &target))
        .await
        .map_err(|e| format!("Browser launcher task failed: {e}"))?
}

// -- updates (signed; verified by the updater plugin with the public key in tauri.conf.json) ---------------
/// True when this copy runs from an MSIX package (the Microsoft Store build). The Store updates those itself,
/// so the app's own updater stays off (its NSIS installer would install a second, separate copy).
#[cfg(windows)]
fn store_package() -> bool {
    #[link(name = "kernel32")]
    extern "system" {
        fn GetCurrentPackageFullName(len: *mut u32, name: *mut u16) -> i32;
    }
    const APPMODEL_ERROR_NO_PACKAGE: i32 = 15700;
    let mut len: u32 = 0;
    // SAFETY: asking for the length only (null buffer, len = 0) is the documented way to call it
    unsafe { GetCurrentPackageFullName(&mut len, std::ptr::null_mut()) != APPMODEL_ERROR_NO_PACKAGE }
}

#[cfg(not(windows))]
fn store_package() -> bool {
    false
}

#[cfg(desktop)]
fn update_payload(state: &str, extra: serde_json::Value) -> Value {
    let current = env!("CARGO_PKG_VERSION");
    let kind = update::runtime_kind(store_package());
    let mut body = json!({
        "state": state,
        "current": current,
        "channel": channel(),
        "notes_url": "https://github.com/ymmiah/AutoMotoAI/releases",
        "install": update::dialog_install(kind, update::Channel::of(current)),
    });
    if let Some(map) = body.as_object_mut() {
        if let Some(extra) = extra.as_object() {
            for (k, v) in extra {
                map.insert(k.clone(), v.clone());
            }
        }
    }
    body
}

#[cfg(desktop)]
async fn check_updates(app: AppHandle, interactive: bool, native: bool) {
    let current = env!("CARGO_PKG_VERSION");
    let themed = interactive && !native;
    let kind = update::runtime_kind(store_package());
    if store_package() || kind == update::Kind::Msix {
        if themed {
            page_dialog(&app, "mewlithUpdates", &update_payload("store", json!({})), "updates-native");
        } else if interactive {
            app.dialog()
                .message(format!("This copy of Mewlith ({current}) comes from the Microsoft Store, which installs updates for it automatically."))
                .title("Updates")
                .show(|_| {});
        }
        return;
    }
    if themed {
        page_dialog(&app, "mewlithUpdates", &update_payload("checking", json!({})), "updates-native");
    }
    let res = check_signed_feed(&app).await.map(|o| o.map(|u| u.version));
    match res {
        Ok(Some(version)) => {
            if themed || !interactive {
                // "Update now" is shown only when can_self_update; winget sees the version plus the winget command.
                page_dialog(&app, "mewlithUpdates",
                            &update_payload("available", json!({"version": version})),
                            "updates-native");
                return;
            }
            if !kind.can_self_update() {
                app.dialog()
                    .message(format!("Mewlith {version} is available (you have {current}). This copy was installed with winget:\n\n{}\n", update::winget_command(update::Channel::of(current))))
                    .title("Update available")
                    .show(|_| {});
                return;
            }
            let app2 = app.clone();
            app.dialog()
                .message(format!("Mewlith app {version} ({}) is available (you have {current}).\n\nInstall it now? The app restarts when it's done.", channel()))
                .title("Update available")
                .buttons(MessageDialogButtons::OkCancelCustom("Update now".into(), "Later".into()))
                .show(move |yes| {
                    if yes {
                        tauri::async_runtime::spawn(install_update(app2));
                    }
                });
        }
        Ok(None) => {
            if themed {
                page_dialog(&app, "mewlithUpdates", &update_payload("latest", json!({"version": current})), "updates-native");
            } else if interactive {
                app.dialog().message(format!("You have the latest version ({current}).")).title("Updates").show(|_| {});
            }
        }
        Err(e) => {
            if themed {
                page_dialog(&app, "mewlithUpdates", &update_payload("error", json!({"error": e})), "updates-native");
            } else if interactive {
                app.dialog().message(format!("Couldn't check for updates: {e}")).title("Updates").show(|_| {});
            }
        }
    }
}

#[cfg(desktop)]
async fn check_signed_feed(app: &AppHandle) -> Result<Option<tauri_plugin_updater::Update>, String> {
    use tauri_plugin_updater::UpdaterExt;
    let ch = update::Channel::of(env!("CARGO_PKG_VERSION"));
    let mut urls = vec![update::stable_feed_url().to_string()];
    if ch == update::Channel::Beta {
        if let Ok(tag) = latest_tag(ch).await {
            urls.insert(0, update::feed_url_for_tag(&tag));
        }
    }
    for u in urls {
        let Ok(parsed) = Url::parse(&u) else { continue };
        let built = match app.updater_builder().endpoints(vec![parsed]) {
            Ok(b) => b,
            Err(_) => continue,
        };
        let Ok(updater) = built.build() else { continue };
        match updater.check().await {
            Ok(Some(update)) => return Ok(Some(update)),
            Ok(None) => return Ok(None),
            // try the next feed (stable after a missing beta latest.json)
            Err(_) => {}
        }
    }
    match app.updater() {
        Ok(u) => u.check().await.map_err(|e| e.to_string()),
        Err(e) => Err(e.to_string()),
    }
}

#[cfg(desktop)]
async fn latest_tag(channel: update::Channel) -> Result<String, String> {
    let client = reqwest::Client::builder()
        .user_agent("Mewlith-Updater")
        .build()
        .map_err(|e| e.to_string())?;
    let rels: Vec<serde_json::Value> = client
        .get(format!("https://api.github.com/repos/{}/releases?per_page=20", update::REPO))
        .send()
        .await
        .map_err(|e| e.to_string())?
        .error_for_status()
        .map_err(|e| e.to_string())?
        .json()
        .await
        .map_err(|e| e.to_string())?;
    update::pick_release_tag(&rels, channel).ok_or_else(|| format!("no {} release found", channel.as_str()))
}

/// The last update state, so the update window can catch up when it opens after the first report.
static LAST_UPDATE: Mutex<Option<Value>> = Mutex::new(None);

/// Report progress (0-100) to the branded update window when it is open, else to the themed dialog in the page.
#[cfg(desktop)]
fn report(app: &AppHandle, state: &str, extra: Value) {
    let payload = update_payload(state, extra);
    if let Ok(mut last) = LAST_UPDATE.lock() {
        *last = Some(payload.clone());
    }
    if let Some(w) = app.get_webview_window("updater") {
        if w.eval(format!("window.mewlithUpdater&&window.mewlithUpdater({payload});")).is_ok() {
            return;
        }
    }
    page_dialog(app, "mewlithUpdates", &payload, "updates-native");
}

/// The small frameless window with the Mewlith logo and a progress ring (apps/desktop/dist/updater.html).
/// It may only call update_action (capabilities/updater.json).
#[cfg(desktop)]
fn open_updater_window(app: &AppHandle) {
    if let Some(w) = app.get_webview_window("updater") {
        let _ = w.show();
        let _ = w.set_focus();
        return;
    }
    let built = WebviewWindowBuilder::new(app, "updater", WebviewUrl::App("updater.html".into()))
        .title("Mewlith update")
        .inner_size(380.0, 430.0)
        .resizable(false)
        .maximizable(false)
        .decorations(false)
        .shadow(true)
        .center()
        .focused(true)
        .build();
    if let Err(e) = built {
        eprintln!("could not open the update window: {e}");
    }
}

#[cfg(desktop)]
fn close_updater_window(app: &AppHandle) {
    if let Some(w) = app.get_webview_window("updater") {
        let _ = w.close();
    }
}

/// Buttons in the update window: ready (send the current state), install/retry, cancel, close/later.
#[tauri::command]
fn update_action(app: AppHandle, webview: tauri::Webview, action: String) -> Result<Value, String> {
    if webview.label() != "updater" {
        return Err("only the update window may do that".into());
    }
    match action.as_str() {
        "ready" => Ok(LAST_UPDATE.lock().ok().and_then(|l| l.clone()).unwrap_or(Value::Null)),
        "install" | "retry" => {
            #[cfg(desktop)]
            tauri::async_runtime::spawn(install_update(app.clone()));
            Ok(Value::Null)
        }
        "cancel" => {
            update::request_cancel();
            Ok(Value::Null)
        }
        "close" | "later" => {
            #[cfg(desktop)]
            close_updater_window(&app);
            Ok(Value::Null)
        }
        _ => Err("unknown update action".into()),
    }
}

/// Check bytes against the release's SHA256SUMS.txt. A mismatch, or a sums file without this installer, stops
/// the update. (The signed Tauri updater has already checked its own minisign signature on top of this.)
#[cfg(desktop)]
async fn verify_against_sums(client: &reqwest::Client, tag: &str, name: &str, bytes: &[u8]) -> Result<(), String> {
    use sha2::{Digest, Sha256};
    let text = client
        .get(update::asset_url(tag, "SHA256SUMS.txt"))
        .send().await.map_err(|e| format!("Could not read SHA256SUMS.txt: {e}"))?
        .error_for_status().map_err(|e| format!("Could not read SHA256SUMS.txt: {e}"))?
        .text().await.map_err(|e| e.to_string())?;
    let sums = update::parse_sha256sums(&text);
    let want = update::expected_digest(&sums, name)
        .ok_or_else(|| format!("SHA256SUMS.txt on {tag} has no checksum for {name}"))?;
    let got = format!("{:x}", Sha256::digest(bytes));
    if got != want {
        return Err(format!("SHA-256 mismatch for {name}. Expected {want}, got {got}."));
    }
    Ok(())
}

/// Check again (the signed feed decides) and install. Called by the themed dialog's "Update now" button.
/// Never runs for a Microsoft Store or winget copy. Order: the signed Tauri updater (download, SHA256SUMS check,
/// then install); if that is not possible, a SHA-256-checked installer from GitHub Releases. Cancel is honoured
/// before anything is installed.
#[cfg(desktop)]
async fn install_update(app: AppHandle) {
    let kind = update::runtime_kind(store_package());
    if store_package() || kind == update::Kind::Msix {
        report(&app, "store", json!({}));
        return;
    }
    if !kind.can_self_update() {
        report(&app, "latest", json!({"version": env!("CARGO_PKG_VERSION")}));
        return;
    }
    update::reset_cancel();
    open_updater_window(&app);
    report(&app, "checking", json!({}));
    report(&app, "downloading", json!({"percent": 0}));
    let signed = check_signed_feed(&app).await.ok().flatten();
    let outcome = match signed {
        Some(found) => install_signed(&app, found).await,
        None => install_from_github(&app, kind).await,
    };
    match outcome {
        Ok(()) => {}
        Err(_) if update::is_cancelled() => {
            report(&app, "latest", json!({"version": env!("CARGO_PKG_VERSION")}));
            close_updater_window(&app);
        }
        Err(e) => report(&app, "error", json!({"error": e})),
    }
}

#[cfg(desktop)]
async fn install_signed(app: &AppHandle, found: tauri_plugin_updater::Update) -> Result<(), String> {
    let mut received: u64 = 0;
    let handle = app.clone();
    let bytes = found
        .download(
            move |chunk, total| {
                received += chunk as u64;
                if let Some(total) = total.filter(|t| *t > 0) {
                    let pct = ((received as f64 / total as f64) * 100.0).round() as u32;
                    report(&handle, "downloading", json!({"percent": pct.min(100), "received": received, "total": total}));
                }
            },
            || {},
        )
        .await
        .map_err(|e| format!("The download failed: {e}"))?;
    if update::is_cancelled() {
        return Err("The update was cancelled.".into());
    }
    let client = reqwest::Client::builder().user_agent("Mewlith-Updater").build().map_err(|e| e.to_string())?;
    let kind = update::runtime_kind(false);
    let name = update::updater_asset_name(&found.version, kind, std::env::consts::ARCH);
    verify_against_sums(&client, &format!("v{}", found.version), &name, &bytes).await?;
    if update::is_cancelled() {
        return Err("The update was cancelled.".into());
    }
    report(app, "installing", json!({"detail": "Checksum matched. Installing."}));
    found.install(&bytes).map_err(|e| format!("The install failed: {e}"))?;
    report(app, "restarting", json!({"version": found.version}));
    std::thread::sleep(std::time::Duration::from_millis(1200)); // let the window show the last state
    app.restart()
}

#[cfg(all(desktop, target_os = "macos"))]
async fn install_from_github(_app: &AppHandle, _kind: update::Kind) -> Result<(), String> {
    Err("No signed Mac update was found for this version. Download the new .dmg from the GitHub release and replace Mewlith in Applications (right-click, then Open, the first time).".into())
}

#[cfg(all(desktop, target_os = "linux"))]
async fn install_from_github(_app: &AppHandle, kind: update::Kind) -> Result<(), String> {
    Err(match kind {
        update::Kind::AppImage => "No signed AppImage update was found for this version. Download the new .AppImage from the GitHub release.".to_string(),
        other => update::manual_update_hint(other).to_string(),
    })
}

#[cfg(all(desktop, windows))]
async fn install_from_github(app: &AppHandle, kind: update::Kind) -> Result<(), String> {
    let ch = update::Channel::of(env!("CARGO_PKG_VERSION"));
    let tag = latest_tag(ch).await?;
    let ver = tag.trim_start_matches('v').to_string();
    let msi = kind == update::Kind::Msi;
    let name = update::installer_filename(&ver, msi);
    let client = reqwest::Client::builder().user_agent("Mewlith-Updater").build().map_err(|e| e.to_string())?;
    report(app, "downloading", json!({"percent": 2, "detail": format!("Downloading {name}")}));
    let mut resp = client.get(update::asset_url(&tag, &name)).send().await.map_err(|e| e.to_string())?
        .error_for_status().map_err(|e| e.to_string())?;
    let total = resp.content_length().unwrap_or(0);
    let mut bytes: Vec<u8> = Vec::with_capacity(total as usize);
    while let Some(chunk) = resp.chunk().await.map_err(|e| e.to_string())? {
        if update::is_cancelled() {
            return Err("The update was cancelled.".into());
        }
        bytes.extend_from_slice(&chunk);
        if total > 0 {
            let pct = ((bytes.len() as f64 / total as f64) * 100.0).round() as u32;
            report(app, "downloading", json!({"percent": pct.min(100), "detail": format!("Downloading {name}")}));
        }
    }
    verify_against_sums(&client, &tag, &name, &bytes).await?;
    if update::is_cancelled() {
        return Err("The update was cancelled.".into());
    }
    let dir = std::env::temp_dir().join(format!("mewlith-update-{}", std::process::id()));
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let dest = dir.join(&name);
    std::fs::write(&dest, &bytes).map_err(|e| e.to_string())?;
    report(app, "installing", json!({"detail": "Checksum matched. Starting the installer."}));
    let status = if msi {
        std::process::Command::new("msiexec.exe").args(["/i", &dest.to_string_lossy(), "/passive", "/norestart"]).status()
    } else {
        std::process::Command::new(&dest).arg("/S").status()
    }
    .map_err(|e| e.to_string());
    let _ = std::fs::remove_dir_all(&dir);
    let status = status?;
    if !status.success() && status.code() != Some(3010) {
        return Err(format!("The installer exited with {}.", status.code().unwrap_or(-1)));
    }
    app.restart()
}

fn build_menu(app: &AppHandle) -> tauri::Result<Menu<tauri::Wry>> {
    let file = Submenu::with_items(app, "Mewlith", true, &[
        &MenuItem::with_id(app, "home", "Switch Local / Cloud / Server", true, Some("CmdOrCtrl+Shift+H"))?,
        &MenuItem::with_id(app, "reload", "Reload", true, Some("CmdOrCtrl+R"))?,
        &PredefinedMenuItem::separator(app)?,
        &MenuItem::with_id(app, "updates", "Check for updates…", true, None::<&str>)?,
        &MenuItem::with_id(app, "signout", "Sign out of this device", true, None::<&str>)?,
        &PredefinedMenuItem::separator(app)?,
        &MenuItem::with_id(app, "quit", "Quit Mewlith", true, Some("CmdOrCtrl+Q"))?,
    ])?;
    let edit = Submenu::with_items(app, "Edit", true, &[
        &PredefinedMenuItem::undo(app, None)?,
        &PredefinedMenuItem::redo(app, None)?,
        &PredefinedMenuItem::separator(app)?,
        &PredefinedMenuItem::cut(app, None)?,
        &PredefinedMenuItem::copy(app, None)?,
        &PredefinedMenuItem::paste(app, None)?,
        &PredefinedMenuItem::select_all(app, None)?,
    ])?;
    let help = Submenu::with_items(app, "Help", true, &[
        &MenuItem::with_id(app, "guide", "Step-by-step guide", true, Some("F1"))?,
        &MenuItem::with_id(app, "store", "Get it from Microsoft", true, None::<&str>)?,
        &MenuItem::with_id(app, "releases", "Advanced: GitHub installers", true, None::<&str>)?,
        &MenuItem::with_id(app, "log", "Open the local engine log", true, None::<&str>)?,
        &MenuItem::with_id(app, "about", "About Mewlith", true, None::<&str>)?,
    ])?;
    Menu::with_items(app, &[&file, &edit, &help])
}

fn on_menu(app: &AppHandle, id: &str) {
    match id {
        "home" => go_home(app, ""),
        "quit" => app.exit(0),
        "reload" => {
            if let Ok(w) = main_window(app) {
                let _ = w.reload();
            }
        }
        "updates" => {
            #[cfg(desktop)]
            tauri::async_runtime::spawn(check_updates(app.clone(), true, false));
        }
        "updates-native" => {
            #[cfg(desktop)]
            tauri::async_runtime::spawn(check_updates(app.clone(), true, true));
        }
        "install-update" => {
            #[cfg(desktop)]
            tauri::async_runtime::spawn(install_update(app.clone()));
        }
        "cancel-update" => {
            update::request_cancel();
        }
        "signout" => {
            let app = app.clone();
            tauri::async_runtime::spawn(async move {
                let revoked = sign_out_inner(&app).await;
                go_home(&app, if revoked { "signed-out" } else { "revocation-unconfirmed" });
            });
        }
        "guide" => {
            if let Some(window) = app.get_webview_window("main") {
                let script = format!(
                    "if (document.getElementById('view')) {{ location.hash = '#/help'; }} else {{ location.assign({}); }}",
                    serde_json::to_string(GUIDE).unwrap_or_else(|_| "\"about:blank\"".into())
                );
                let _ = window.eval(script);
            }
        }
        "log" => {
            if let Ok(d) = app.path().app_log_dir() {
                let _ = std::fs::create_dir_all(&d);
                let _ = app.opener().open_path(d.display().to_string(), None::<&str>);
            }
        }
        "store" | "releases" => {
            if let Some((_, url)) = LINKS.iter().find(|(k, _)| *k == id) {
                spawn_open_url(app, (*url).to_string());
            }
        }
        "about" => {
            page_dialog(app, "mewlithAbout", &json!({"app_version": env!("CARGO_PKG_VERSION"), "channel": channel()}), "about-native");
        }
        "about-native" => {
            app.dialog()
                .message(format!("Mewlith app {} - {}\n\nAutoMoto, the AI agent by Mewlith.\n\n\
                                  Yasin Mohammed Miah, Student of BCU, BSc Computing Top-Up (Hons)\nAGPL-3.0-only, with a commercial licence available\ngithub.com/ymmiah/AutoMotoAI",
                                 env!("CARGO_PKG_VERSION"), channel()))
                .title("About Mewlith")
                .show(|_| {});
        }
        _ => {}
    }
}

fn main() {
    use native_launch_mode::Mode;
    let mode = native_launch_mode::classify(&std::env::args().skip(1).collect::<Vec<_>>(),
        cfg!(all(windows, debug_assertions, feature = "native-consent-shell")));
    match mode {
        Mode::Normal => {},
        Mode::Reject => { eprintln!("Native lab mode unavailable or invalid; no app started."); std::process::exit(2); }
        Mode::Shell | Mode::Worker => {
            #[cfg(all(windows, debug_assertions, feature = "native-consent-shell"))]
            {
                let result = if mode == Mode::Shell { native_shell::run() } else { native_shell::worker() };
                if let Err(reason) = result { eprintln!("Native lab stopped: {reason}"); std::process::exit(2); }
                return;
            }
            #[cfg(not(all(windows, debug_assertions, feature = "native-consent-shell")))]
            { std::process::exit(2); }
        }
    }

    let local_flag = std::env::args().any(|a| a == "--local");
    let mut builder = tauri::Builder::default();
    #[cfg(desktop)]
    {
        builder = builder.plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Ok(w) = main_window(app) {
                let _ = w.unminimize();
                let _ = w.set_focus();
            }
        }));
    }
    let app = builder
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .manage(AppState {
            home: Mutex::new(None),
            server: Mutex::new(None),
            local_child: Mutex::new(None),
            launch_token: random_token(),
        })
        .invoke_handler(tauri::generate_handler![app_info, sign_in, open_account, sign_out, start_local, install_engine, open_link, open_external_url, chrome_action, update_action])
        .setup(move |app| {
            // AutoMoto-era folders (com.ymmiah.automoto) -> com.ymmiah.mewlith, before any window/WebView exists
            migrate::migrate_app_dirs(app.handle());
            #[cfg(desktop)]
            app.handle().plugin(tauri_plugin_updater::Builder::new().build())?;
            let handle = app.handle().clone();
            let nav = handle.clone();
            let newwin = handle.clone();
            let start = if local_flag { "index.html?auto=local" } else { "index.html" };
            let menu = build_menu(&handle)?;
            // Windows drops the system caption (decorations: false) and draws Mewlith's own bar
            // in the page. macOS and Linux keep the native frame (traffic lights stay native); the page
            // shows the same three-pane layout with its in-page menu bar and no window controls there.
            let window = WebviewWindowBuilder::new(app, "main", WebviewUrl::App(start.into()))
                .title(TITLE)
                .inner_size(1200.0, 820.0)
                .min_inner_size(720.0, 600.0)
                .menu(menu)
                // The page handles drag and drop itself (Make a video: Your media to the timeline, and files
                // from the computer). With Tauri's own handler on, WebView2 on Windows never delivers HTML5
                // dragover/drop events to the page, so every drop there silently did nothing.
                .disable_drag_drop_handler()
                .on_navigation(move |u| navigation_allowed(&nav, u))
                .on_new_window(move |u, _features| {
                    // links with target=_blank (guide, chat links) open in the normal browser
                    if matches!(u.scheme(), "https" | "http" | "mailto") {
                        spawn_open_url(&newwin, u.as_str().to_string());
                    }
                    tauri::webview::NewWindowResponse::Deny
                });
            #[cfg(windows)]
            let window = window
                .decorations(false)
                .shadow(true)
                .background_color(tauri::window::Color(12, 16, 23, 255))
                .initialization_script(concat!(
                    "window.__MEWLITH_FORCE_CHROME__=true;\n",
                    include_str!("chrome.js")
                ));
            let w = window.build()?;
            #[cfg(windows)]
            chrome::attach(&w);
            if let Ok(mut u) = w.url() {
                u.set_query(None);
                u.set_fragment(None);
                *handle.state::<AppState>().home.lock().unwrap() = Some(u);
            }
            handle.on_menu_event(|app, ev| on_menu(app, ev.id().as_ref()));
            // automatic update check a few seconds after start; MEWLITH_NO_UPDATE_CHECK=1 turns it off
            // (the menu's "Check for updates" still works). Never in the Microsoft Store build: the Store updates it.
            // Offline mode turns it off too: an offline app must not phone home (B-2 / M-9).
            #[cfg(all(desktop, not(debug_assertions)))]
            if !store_package()
                && !local::offline_mode()
                && std::env::var_os("MEWLITH_NO_UPDATE_CHECK")
                    .or_else(|| std::env::var_os("AUTOMOTO_NO_UPDATE_CHECK"))
                    .is_none_or(|v| v.is_empty() || v == "0")
            {
                let h = handle.clone();
                tauri::async_runtime::spawn(async move {
                    std::thread::sleep(std::time::Duration::from_secs(4));
                    check_updates(h, false, false).await;
                });
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("failed to build the Mewlith app");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(c) = handle.state::<AppState>().local_child.lock().unwrap().take() {
                local::stop(c); // stop the local engine this app started
            }
        }
    });
}

#[cfg(test)]
mod tests {
    #[test]
    fn parses_headless_install_progress_lines() {
        use super::parse_install_step;
        assert_eq!(parse_install_step("MEWLITH_STEP|35|Preparing Python environment..."), Some((35, "Preparing Python environment...".into())));
        assert_eq!(parse_install_step("MEWLITH_STEP|120|Done"), Some((100, "Done".into())));
        assert_eq!(parse_install_step("ordinary log line"), None);
    }
    #[test]
    fn validates_external_urls() {
        use super::validate_external_url;
        assert!(validate_external_url("https://console.groq.com/keys").is_ok());
        assert!(validate_external_url("http://example.com").is_ok());
        assert!(validate_external_url("mailto:hi@example.com").is_ok());
        assert!(validate_external_url("javascript:alert(1)").is_err());
        assert!(validate_external_url("file:///C:/Windows/win.ini").is_err());
        assert!(validate_external_url("data:text/html,hi").is_err());
        assert!(validate_external_url("").is_err());
    }
    #[test]
    fn native_url_opener_receives_one_inert_argument_and_failure_is_closed() {
        use super::open_validated_url;
        let mut seen = Vec::new();
        let target = "https://example.invalid/search?q=one%20two&sort=asc#reference";
        assert_eq!(open_validated_url(target, |value| {
            seen.push(value.to_owned());
            Err::<(), _>("fixture opener unavailable")
        }), Err("Could not open the URL in the system default browser.".to_owned()));
        assert_eq!(seen, vec![target.to_owned()]);
        assert!(open_validated_url("javascript:invalid", |_| {
            panic!("unsupported URL must not reach the opener");
            #[allow(unreachable_code)]
            Ok::<(), ()>(())
        }).is_err());
        assert!(open_validated_url("mailto:test@example.invalid", |value| {
            assert_eq!(value, "mailto:test@example.invalid");
            Ok::<(), ()>(())
        }).is_ok());
    }
    #[test]
    fn engine_version_follows_the_app() {
        assert_eq!(super::engine_version("5.6.0-beta.1"), "5.6.0b1");
        assert_eq!(super::engine_version("5.6.0"), "5.6.0");
    }
}
