// Local mode: Mewlith on this computer only, no account. The app does not bundle Python; it starts the
// Mewlith engine that the official installer (scripts/install.ps1 / install.sh) put on this computer,
// or signs in to one that is already running. See apps/desktop/README.md for why.
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

use serde_json::Value;
use url::Url;

use crate::engine_guard::{self, Running};

pub const PORT: u16 = 8765;
pub const ADDR: &str = "127.0.0.1:8765";

pub fn base_url() -> Url {
    Url::parse(&format!("http://127.0.0.1:{PORT}/")).expect("static url")
}

/// The Python that runs Mewlith, in the order we look for it. An engine installed before the rename
/// (AutoMoto-era folder `automoto-ai`, env AUTOMOTO_PYTHON) is still found and used until it's updated.
pub const LEGACY_HOW: &str = "installed before the Mewlith rename";

pub fn find_engine() -> Option<(PathBuf, &'static str)> {
    for (var, how) in [("MEWLITH_PYTHON", "MEWLITH_PYTHON"), ("AUTOMOTO_PYTHON", "AUTOMOTO_PYTHON")] {
        if let Ok(p) = std::env::var(var) {
            let p = PathBuf::from(p);
            if p.is_file() {
                return Some((p, how));
            }
        }
    }
    #[cfg(windows)]
    {
        if let Ok(la) = std::env::var("LOCALAPPDATA") {
            for (dir, how) in [("mewlith", "installed by install.ps1"), ("automoto-ai", LEGACY_HOW)] {
                let p = PathBuf::from(&la).join(dir).join("venv").join("Scripts").join("python.exe");
                if p.is_file() {
                    return Some((p, how));
                }
            }
        }
    }
    #[cfg(not(windows))]
    {
        let data = std::env::var("XDG_DATA_HOME")
            .map(PathBuf::from)
            .unwrap_or_else(|_| PathBuf::from(std::env::var("HOME").unwrap_or_default()).join(".local/share"));
        for (dir, how) in [("mewlith", "installed by install.sh"), ("automoto-ai", LEGACY_HOW)] {
            let p = data.join(dir).join("venv/bin/python");
            if p.is_file() {
                return Some((p, how));
            }
        }
    }
    None
}

/// The Mewlith version installed next to `python` (its `mewlith-<version>.dist-info` folder, or the
/// AutoMoto-era `automoto_ai-<version>.dist-info`), e.g. "5.6.0b3". Reads folder names only: no process is
/// started. None if it can't tell.
pub fn installed_version(python: &Path) -> Option<String> {
    installed(python).map(|(v, _)| v)
}

/// The Python module that starts the engine next to `python`: "mewlith", or "automoto" for an engine
/// installed before the rename (it has no `mewlith` module yet).
pub fn engine_module(python: &Path) -> &'static str {
    match installed(python) {
        Some((_, true)) => "automoto",
        _ => "mewlith",
    }
}

/// (version, is_legacy) from the venv's dist-info folders; the renamed package wins if both are there.
fn installed(python: &Path) -> Option<(String, bool)> {
    let venv = python.parent()?.parent()?; // Scripts\python.exe or bin/python -> the venv
    let mut dirs = vec![venv.join("Lib").join("site-packages")];
    if let Ok(entries) = std::fs::read_dir(venv.join("lib")) {
        dirs.extend(entries.flatten().map(|e| e.path().join("site-packages")));
    }
    let mut legacy = None;
    for dir in dirs {
        let Ok(entries) = std::fs::read_dir(&dir) else { continue };
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().into_owned();
            if let Some(v) = name.strip_prefix("mewlith-").and_then(|r| r.strip_suffix(".dist-info")) {
                return Some((v.to_string(), false));
            }
            if let Some(v) = name.strip_prefix("automoto_ai-").and_then(|r| r.strip_suffix(".dist-info")) {
                legacy = Some((v.to_string(), true));
            }
        }
    }
    legacy
}

pub fn port_busy() -> bool {
    TcpStream::connect_timeout(&ADDR.parse().expect("static addr"), Duration::from_millis(400)).is_ok()
}

/// Ask whatever is on the engine port who it is (GET /api/health). None if nothing answers like Mewlith.
pub async fn probe_running() -> Option<Running> {
    let url = base_url().join("api/health").ok()?;
    let http = reqwest::Client::builder().timeout(Duration::from_millis(1500)).build().ok()?;
    let reply = http.get(url).send().await.ok()?;
    let v: Value = reply.json().await.ok()?;
    Some(engine_guard::running_from_health(&v))
}

/// True when the app must not start the engine installed next to `python`: it is from before the rename (it would
/// open the old "AutoMoto AI" window), or, on Windows where the app carries the matching engine and updates it in
/// one click, older than `wanted`. A custom MEWLITH_PYTHON / AUTOMOTO_PYTHON is the user's choice and is left alone.
pub fn installed_is_stale(python: &Path, how: &str, wanted: &str) -> bool {
    if matches!(how, "MEWLITH_PYTHON" | "AUTOMOTO_PYTHON") {
        return false;
    }
    if engine_module(python) == "automoto" || installed_version(python).is_some_and(|v| engine_guard::version_predates_rename(&v)) {
        return true;
    }
    cfg!(windows) && installed_version(python).is_some_and(|v| engine_guard::version_older_than(&v, wanted))
}

/// Stop the old engine that is listening on the engine port, and wait until the port is free.
/// Only called after the caller has seen /api/health say it is an engine from before the rename.
pub async fn stop_listener() -> Result<(), String> {
    let pids = listener_pids();
    if pids.is_empty() {
        return Err("Couldn't find the old engine's process. Quit it yourself (Task Manager > python.exe on Windows, or the terminal it runs in), or restart the PC, then try again.".into());
    }
    for pid in pids {
        if pid == std::process::id() {
            continue;
        }
        kill_pid(pid);
    }
    for _ in 0..20 {
        if !port_busy() {
            return Ok(());
        }
        tokio_sleep(250).await;
    }
    Err("The old engine is still running. Quit it yourself (Task Manager > python.exe on Windows, or the terminal it runs in), or restart the PC, then try again.".into())
}

#[cfg(windows)]
fn listener_pids() -> Vec<u32> {
    use std::os::windows::process::CommandExt;
    let out = Command::new("netstat")
        .args(["-ano", "-p", "tcp"])
        .creation_flags(0x0800_0000)
        .stderr(Stdio::null())
        .output()
        .map(|o| String::from_utf8_lossy(&o.stdout).into_owned())
        .unwrap_or_default();
    engine_guard::listener_pid_from_netstat(&out, PORT).into_iter().collect()
}

#[cfg(not(windows))]
fn listener_pids() -> Vec<u32> {
    let out = Command::new("lsof")
        .args(["-ti", &format!("tcp:{PORT}"), "-sTCP:LISTEN"])
        .stderr(Stdio::null())
        .output()
        .map(|o| String::from_utf8_lossy(&o.stdout).into_owned())
        .unwrap_or_default();
    engine_guard::pids_from_lsof(&out)
}

#[cfg(windows)]
fn kill_pid(pid: u32) {
    use std::os::windows::process::CommandExt;
    let _ = Command::new("taskkill")
        .args(["/PID", &pid.to_string(), "/T", "/F"])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .creation_flags(0x0800_0000)
        .status();
}

#[cfg(not(windows))]
fn kill_pid(pid: u32) {
    let _ = Command::new("kill").arg(pid.to_string()).stdout(Stdio::null()).stderr(Stdio::null()).status();
}

pub fn start(python: &PathBuf, token: &str, log: Option<PathBuf>, package: Option<&str>) -> Result<Child, String> {
    let mut cmd = Command::new(python);
    cmd.args(["-m", engine_module(python), "serve", "--no-browser", "--port", &PORT.to_string()])
        .env("MEWLITH_LAUNCH_TOKEN", token)
        .env("AUTOMOTO_LAUNCH_TOKEN", token) // an engine installed before the rename reads the old name
        .stdin(Stdio::null());
    if let Some(name) = package {
        if !name.is_empty() {
            // The Microsoft Store build cannot host the iPhone tools. The engine says so in plain words.
            cmd.env("MEWLITH_DESKTOP_PACKAGE", name);
            cmd.env("AUTOMOTO_DESKTOP_PACKAGE", name);
        }
    }
    if let Some(dir) = dirs_home() {
        cmd.current_dir(dir);
    }
    match log.and_then(|p| std::fs::File::create(p).ok()) {
        Some(f) => {
            let f2 = f.try_clone().map_err(|e| e.to_string())?;
            cmd.stdout(Stdio::from(f)).stderr(Stdio::from(f2));
        }
        None => {
            cmd.stdout(Stdio::null()).stderr(Stdio::null());
        }
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    cmd.spawn().map_err(|e| format!("Couldn't start the Mewlith engine ({}): {e}", python.display()))
}

/// Stop the engine and everything it started. On Windows the venv's python.exe is a small launcher that
/// runs the real interpreter as a child process, so the whole tree has to go.
pub fn stop(mut child: Child) {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let _ = Command::new("taskkill")
            .args(["/PID", &child.id().to_string(), "/T", "/F"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(0x0800_0000)
            .status();
    }
    let _ = child.kill();
    let _ = child.wait();
}

fn dirs_home() -> Option<PathBuf> {
    std::env::var_os(if cfg!(windows) { "USERPROFILE" } else { "HOME" }).map(PathBuf::from)
}

pub async fn wait_healthy(child: &mut Option<Child>, secs: u64) -> Result<(), String> {
    let url = base_url().join("api/health").expect("static url");
    let http = reqwest::Client::builder().timeout(Duration::from_secs(3)).build().map_err(|e| e.to_string())?;
    let until = Instant::now() + Duration::from_secs(secs);
    while Instant::now() < until {
        if let Ok(r) = http.get(url.clone()).send().await {
            if r.status().is_success() {
                return Ok(());
            }
        }
        if let Some(c) = child.as_mut() {
            if let Ok(Some(status)) = c.try_wait() {
                return Err(format!("The Mewlith engine stopped ({status}). See the log: Help > Open the local engine log."));
            }
        }
        tokio_sleep(500).await;
    }
    Err("The Mewlith engine did not start within a minute and a half".into())
}

async fn tokio_sleep(ms: u64) {
    tauri::async_runtime::spawn_blocking(move || std::thread::sleep(Duration::from_millis(ms))).await.ok();
}

/// The running engine's session.json: MEWLITH_DATA_DIR / AUTOMOTO_DATA_DIR if set, else ~/.mewlith or, for an
/// engine from before the rename, ~/.automoto. When several exist the newest one belongs to the running engine.
pub fn session_file() -> Option<PathBuf> {
    session_file_in(
        ["MEWLITH_DATA_DIR", "AUTOMOTO_DATA_DIR"].iter().filter_map(|v| std::env::var(v).ok()).map(PathBuf::from).collect(),
        dirs_home(),
    )
}

pub fn session_file_in(explicit: Vec<PathBuf>, home: Option<PathBuf>) -> Option<PathBuf> {
    data_dirs(explicit, home)
        .into_iter()
        .map(|d| d.join("session.json"))
        .filter_map(|p| std::fs::metadata(&p).and_then(|m| m.modified()).ok().map(|t| (t, p)))
        .max_by_key(|(t, _)| *t)
        .map(|(_, p)| p)
}

/// Candidate engine data folders, in priority order: the explicit ones first, then ~/.mewlith,
/// then ~/.automoto (an engine from before the rename).
fn data_dirs(mut dirs: Vec<PathBuf>, home: Option<PathBuf>) -> Vec<PathBuf> {
    if let Some(h) = home {
        dirs.push(h.join(".mewlith"));
        dirs.push(h.join(".automoto"));
    }
    dirs
}

/// Offline mode as the engine sees it (mewlith/local_llm.py `offline()`): the MEWLITH_OFFLINE env
/// var (AUTOMOTO_OFFLINE as the legacy alias, only when the new name is absent), else the `offline`
/// switch in the engine's settings.json in the first data folder that has one. A missing file, bad
/// JSON or a non-boolean value means "not offline" - same as the engine's default. When no
/// settings.json exists anywhere, that is a first install, and a first install starts offline.
// Only the release build calls this (the automatic update check is release-only), so debug and
// test builds would flag it as dead code.
#[cfg_attr(debug_assertions, allow(dead_code))]
pub fn offline_mode() -> bool {
    if let Some(b) = std::env::var("MEWLITH_OFFLINE")
        .ok()
        .and_then(|v| offline_env_value(&v))
    {
        return b;
    }
    if std::env::var_os("MEWLITH_OFFLINE").is_none() {
        if let Some(b) = std::env::var("AUTOMOTO_OFFLINE")
            .ok()
            .and_then(|v| offline_env_value(&v))
        {
            return b;
        }
    }
    offline_from_settings(&data_dirs(
        ["MEWLITH_DATA_DIR", "AUTOMOTO_DATA_DIR"]
            .iter()
            .filter_map(|v| std::env::var(v).ok())
            .map(PathBuf::from)
            .collect(),
        dirs_home(),
    ))
}

/// "1"/"true"/"yes"/"on" -> Some(true); "0"/"false"/"no"/"off" -> Some(false); anything else -> None
/// (an unrecognised value falls through to the settings file, as on the Python side).
// Only the release build calls this (the automatic update check is release-only), so debug and
// test builds would flag it as dead code.
#[cfg_attr(debug_assertions, allow(dead_code))]
fn offline_env_value(v: &str) -> Option<bool> {
    match v.trim().to_ascii_lowercase().as_str() {
        "1" | "true" | "yes" | "on" => Some(true),
        "0" | "false" | "no" | "off" => Some(false),
        _ => None,
    }
}

/// The `offline` switch in the first `settings.json` found in `dirs` (in order). Only the first
/// file that exists counts: if it has no `offline` key the answer is false, it does not fall
/// through to an older folder's file. When no folder has a settings file at all, that is a first
/// install, which starts offline, so the answer is true.
// Only the release build calls this (the automatic update check is release-only), so debug and
// test builds would flag it as dead code.
#[cfg_attr(debug_assertions, allow(dead_code))]
fn offline_from_settings(dirs: &[PathBuf]) -> bool {
    for d in dirs {
        let p = d.join("settings.json");
        if p.is_file() {
            return std::fs::read_to_string(&p)
                .ok()
                .and_then(|text| serde_json::from_str::<Value>(&text).ok())
                .and_then(|v| v.get("offline").and_then(Value::as_bool))
                .unwrap_or(false);
        }
    }
    true
}

/// A server is already running (started from a terminal or at login): ask it for a one-time link using
/// the token it wrote for local apps in <data dir>/session.json (readable by this user only).
pub async fn launch_running() -> Result<Url, String> {
    let raw = session_file()
        .and_then(|p| std::fs::read_to_string(p).ok())
        .ok_or_else(|| "Port 8765 is in use, but not by a Mewlith engine this app can open. Close the other program, or run `mewlith open`.".to_string())?;
    let v: Value = serde_json::from_str(&raw).map_err(|e| e.to_string())?;
    let token = v.get("token").and_then(|t| t.as_str()).unwrap_or("");
    if token.len() < 20 {
        return Err("session.json has no token - restart Mewlith".into());
    }
    let http = reqwest::Client::builder()
        .timeout(Duration::from_secs(10))
        .redirect(reqwest::redirect::Policy::none())
        .build()
        .map_err(|e| e.to_string())?;
    let r = http
        .post(base_url().join("api/session/launch").expect("static url"))
        .header("X-Mewlith-Token", token)
        .header("X-AutoMoto-Token", token) // an engine from before the rename only knows the old header
        .json(&serde_json::json!({}))
        .send()
        .await
        .map_err(|e| e.to_string())?;
    if !r.status().is_success() {
        return Err(format!("The running Mewlith engine refused to open ({}) - restart it", r.status()));
    }
    let v: Value = r.json().await.map_err(|e| e.to_string())?;
    let mut link = Url::parse(v.get("url").and_then(|u| u.as_str()).unwrap_or("")).map_err(|e| e.to_string())?;
    // the token must never leave this computer: only accept a loopback link
    if link.scheme() != "http" || link.host_str() != Some("127.0.0.1") && link.host_str() != Some("localhost") {
        return Err("unexpected launch link".into());
    }
    link.query_pairs_mut().append_pair("app", "1");
    Ok(link)
}

#[cfg(test)]
mod tests {
    #[test]
    fn installed_version_reads_the_dist_info_folder() {
        let root = std::env::temp_dir().join(format!("mewlith-venv-test-{}", std::process::id()));
        let win = root.join("win");
        std::fs::create_dir_all(win.join("Scripts")).unwrap();
        std::fs::create_dir_all(win.join("Lib/site-packages/mewlith-5.6.0b3.dist-info")).unwrap();
        assert_eq!(super::installed_version(&win.join("Scripts/python.exe")).as_deref(), Some("5.6.0b3"));
        let unix = root.join("unix");
        std::fs::create_dir_all(unix.join("bin")).unwrap();
        std::fs::create_dir_all(unix.join("lib/python3.12/site-packages/mewlith-5.6.0b4.dist-info")).unwrap();
        assert_eq!(super::installed_version(&unix.join("bin/python")).as_deref(), Some("5.6.0b4"));
        assert_eq!(super::installed_version(&root.join("none/bin/python")), None);
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn an_engine_from_before_the_rename_is_still_found_and_started_with_its_old_module() {
        let root = std::env::temp_dir().join(format!("mewlith-legacy-venv-test-{}", std::process::id()));
        let old = root.join("old");
        std::fs::create_dir_all(old.join("bin")).unwrap();
        std::fs::create_dir_all(old.join("lib/python3.12/site-packages/automoto_ai-5.6.0.dist-info")).unwrap();
        let py = old.join("bin/python");
        assert_eq!(super::installed_version(&py).as_deref(), Some("5.6.0"));
        assert_eq!(super::engine_module(&py), "automoto");
        // once the renamed package is installed next to it, that one wins
        std::fs::create_dir_all(old.join("lib/python3.12/site-packages/mewlith-5.6.1.dist-info")).unwrap();
        assert_eq!(super::engine_module(&py), "mewlith");
        assert_eq!(super::installed_version(&py).as_deref(), Some("5.6.1"));
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn an_installed_engine_from_before_the_rename_is_stale_but_a_custom_one_is_not() {
        let root = std::env::temp_dir().join(format!("mewlith-legacy-flag-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        let old = root.join("old");
        std::fs::create_dir_all(old.join("bin")).unwrap();
        std::fs::create_dir_all(old.join("lib/python3.12/site-packages/automoto_ai-5.6.0b3.dist-info")).unwrap();
        let py = old.join("bin/python");
        assert!(super::installed_is_stale(&py, super::LEGACY_HOW, "5.6.2b1"));
        assert!(!super::installed_is_stale(&py, "MEWLITH_PYTHON", "5.6.2b1"), "the user's own interpreter is left alone");
        let new = root.join("new");
        std::fs::create_dir_all(new.join("bin")).unwrap();
        std::fs::create_dir_all(new.join("lib/python3.12/site-packages/mewlith-5.6.2b1.dist-info")).unwrap();
        assert!(!super::installed_is_stale(&new.join("bin/python"), "installed by install.sh", "5.6.2b1"));
        // an engine newer than the rename but older than the app: blocked only where the app updates it in one click
        let mid = root.join("mid");
        std::fs::create_dir_all(mid.join("bin")).unwrap();
        std::fs::create_dir_all(mid.join("lib/python3.12/site-packages/mewlith-5.6.1.dist-info")).unwrap();
        assert_eq!(super::installed_is_stale(&mid.join("bin/python"), "installed by install.sh", "5.6.2b1"), cfg!(windows));
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn session_file_prefers_the_newest_of_mewlith_and_automoto() {
        let home = std::env::temp_dir().join(format!("mewlith-session-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&home);
        assert_eq!(super::session_file_in(vec![], Some(home.clone())), None);
        std::fs::create_dir_all(home.join(".automoto")).unwrap();
        std::fs::write(home.join(".automoto/session.json"), "{}").unwrap();
        assert_eq!(super::session_file_in(vec![], Some(home.clone())), Some(home.join(".automoto/session.json")));
        std::thread::sleep(std::time::Duration::from_millis(1100));
        std::fs::create_dir_all(home.join(".mewlith")).unwrap();
        std::fs::write(home.join(".mewlith/session.json"), "{}").unwrap();
        assert_eq!(super::session_file_in(vec![], Some(home.clone())), Some(home.join(".mewlith/session.json")));
        let _ = std::fs::remove_dir_all(home);
    }

    #[test]
    fn offline_env_values_match_the_python_side() {
        for v in ["1", "true", "yes", "on", "TRUE", " On "] {
            assert_eq!(super::offline_env_value(v), Some(true), "{v}");
        }
        for v in ["0", "false", "no", "off", "FALSE"] {
            assert_eq!(super::offline_env_value(v), Some(false), "{v}");
        }
        for v in ["", "maybe", "2"] {
            assert_eq!(super::offline_env_value(v), None, "{v}");
        }
    }

    #[test]
    fn offline_from_settings_reads_the_first_settings_file() {
        let root = std::env::temp_dir().join(format!("mewlith-offline-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        let first = root.join("first");
        let second = root.join("second");
        std::fs::create_dir_all(&second).unwrap();
        // No file anywhere: a first install, which starts offline.
        assert!(super::offline_from_settings(&[first.clone(), second.clone()]));
        // Second dir's file counts while the first has none.
        std::fs::write(second.join("settings.json"), r#"{"offline": true}"#).unwrap();
        assert!(super::offline_from_settings(&[first.clone(), second.clone()]));
        // Once the first dir has a file, it wins - even when it says false.
        std::fs::create_dir_all(&first).unwrap();
        std::fs::write(first.join("settings.json"), r#"{"offline": false}"#).unwrap();
        assert!(!super::offline_from_settings(&[first.clone(), second.clone()]));
        // Missing key, bad JSON and a non-boolean value all mean "not offline".
        std::fs::write(first.join("settings.json"), r#"{"theme": "midnight"}"#).unwrap();
        assert!(!super::offline_from_settings(&[first.clone(), second.clone()]));
        std::fs::write(first.join("settings.json"), "not json").unwrap();
        assert!(!super::offline_from_settings(&[first.clone(), second.clone()]));
        std::fs::write(first.join("settings.json"), r#"{"offline": "yes"}"#).unwrap();
        assert!(!super::offline_from_settings(&[first.clone(), second.clone()]));
        let _ = std::fs::remove_dir_all(root);
    }
}
