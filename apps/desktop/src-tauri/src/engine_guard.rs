// Pure helpers that decide whether an engine (the Python server the app opens) still has the old
// "AutoMoto AI" name and UI. No Tauri, no I/O, so they are unit-tested on every OS.
//
// Why this exists: the desktop app does not bundle the engine. It opens whatever engine is installed
// on this PC, or whatever is already listening on port 8765. After an upgrade from AutoMoto AI an old
// engine can still be there (installed under %LOCALAPPDATA%\automoto-ai, or still running from a
// log-on task) and it serves the old AutoMoto AI window. The app must not open that silently.
use serde_json::Value;

/// The first engine release that is called Mewlith. Anything older still says "AutoMoto AI".
pub const FIRST_MEWLITH_ENGINE: &str = "5.6.1";

/// What a server on the engine port says about itself (GET /api/health).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Running {
    pub brand: String,
    pub version: String,
}

/// Reads `/api/health`. Engines before the rename report `"app": "AutoMoto AI"`; newer ones also send `"brand"`.
pub fn running_from_health(v: &Value) -> Running {
    let text = |k: &str| v.get(k).and_then(Value::as_str).unwrap_or("").trim().to_string();
    let brand = if text("brand").is_empty() { text("app") } else { text("brand") };
    Running { brand, version: text("version") }
}

/// (major, minor, patch, pre-release rank, pre-release number) from "5.6.2", "5.6.2b1", "5.6.2rc3" or
/// "5.6.2-beta.1". A final release ranks above every pre-release of the same number. None if unreadable.
pub fn parse_version(s: &str) -> Option<(u32, u32, u32, u8, u32)> {
    let s = s.trim().trim_start_matches('v');
    let mut nums = [0u32; 3];
    let mut rest = s;
    for (i, slot) in nums.iter_mut().enumerate() {
        let end = rest.find(|c: char| !c.is_ascii_digit()).unwrap_or(rest.len());
        if end == 0 {
            return None;
        }
        *slot = rest[..end].parse().ok()?;
        rest = &rest[end..];
        if i < 2 {
            rest = rest.strip_prefix('.')?;
        }
    }
    let tail = rest.trim_start_matches(['-', '.']).to_ascii_lowercase();
    if tail.is_empty() {
        return Some((nums[0], nums[1], nums[2], 3, 0));
    }
    let (rank, after) = [("beta", 1u8), ("rc", 2), ("b", 1), ("a", 0)]
        .iter()
        .find_map(|(prefix, rank)| tail.strip_prefix(prefix).map(|after| (*rank, after)))?;
    let n = after.trim_start_matches('.').parse().unwrap_or(0);
    Some((nums[0], nums[1], nums[2], rank, n))
}

/// True when `version` is older than the first Mewlith-named engine. An unreadable version is not old.
pub fn version_predates_rename(version: &str) -> bool {
    match (parse_version(version), parse_version(FIRST_MEWLITH_ENGINE)) {
        (Some(v), Some(first)) => v < first,
        _ => false,
    }
}

/// True when `version` is older than `wanted` (the engine release this app was built with, e.g. "5.6.2b1").
/// Unreadable on either side means "not older": a development build is never blocked.
pub fn version_older_than(version: &str, wanted: &str) -> bool {
    match (parse_version(version), parse_version(wanted)) {
        (Some(v), Some(w)) => v < w,
        _ => false,
    }
}

/// True when the server on the port must not be opened by this app: an engine from before the rename, or one older
/// than the release this app was built with (it would show the old window and lack the new features).
pub fn running_is_stale(r: &Running, wanted: &str) -> bool {
    running_is_legacy(r) || (!r.version.is_empty() && version_older_than(&r.version, wanted))
}

/// True when the server on the port is an engine from before the rename: it says "AutoMoto AI" or is older
/// than the first Mewlith engine. A custom brand name (MEWLITH_BRAND_NAME) on a new engine does not count.
pub fn running_is_legacy(r: &Running) -> bool {
    let brand = r.brand.to_ascii_lowercase();
    version_predates_rename(&r.version) || (brand.contains("automoto") && r.version.is_empty())
}

/// The PID listening on 127.0.0.1:`port` (or 0.0.0.0 / [::]) in `netstat -ano -p tcp` output. Windows only
/// at run time, but parsed here so it is tested everywhere.
#[cfg_attr(not(windows), allow(dead_code))]
pub fn listener_pid_from_netstat(out: &str, port: u16) -> Option<u32> {
    let want = format!(":{port}");
    for line in out.lines() {
        let cols: Vec<&str> = line.split_whitespace().collect();
        if cols.len() >= 5 && cols[0].eq_ignore_ascii_case("TCP") && cols[3].eq_ignore_ascii_case("LISTENING") {
            let local = cols[1];
            let loopback_or_any = local.starts_with("127.0.0.1:") || local.starts_with("0.0.0.0:") || local.starts_with("[::]:") || local.starts_with("[::1]:");
            if loopback_or_any && local.ends_with(&want) {
                if let Ok(pid) = cols[4].parse::<u32>() {
                    if pid > 4 {
                        return Some(pid);
                    }
                }
            }
        }
    }
    None
}

/// PIDs from `lsof -ti` output (one per line).
#[cfg_attr(windows, allow(dead_code))]
pub fn pids_from_lsof(out: &str) -> Vec<u32> {
    out.lines().filter_map(|l| l.trim().parse::<u32>().ok()).filter(|p| *p > 1).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn reads_old_and_new_health_replies() {
        let old = running_from_health(&json!({"ok": true, "app": "AutoMoto AI", "version": "5.6.0b3"}));
        assert_eq!(old, Running { brand: "AutoMoto AI".into(), version: "5.6.0b3".into() });
        assert!(running_is_legacy(&old));
        let new = running_from_health(&json!({"ok": true, "app": "Mewlith", "brand": "Mewlith", "version": "5.6.2b1"}));
        assert!(!running_is_legacy(&new));
        assert!(!running_is_legacy(&running_from_health(&json!({}))));
    }

    #[test]
    fn versions_compare_the_way_pep440_does() {
        assert!(parse_version("5.6.0b3") < parse_version("5.6.0"));
        assert!(parse_version("5.6.0") < parse_version("5.6.1"));
        assert!(parse_version("5.6.2b1") > parse_version("5.6.1"));
        assert_eq!(parse_version("5.6.2-beta.1"), parse_version("5.6.2b1"));
        assert!(parse_version("5.6.2rc1") > parse_version("5.6.2b9"));
        assert_eq!(parse_version("nonsense"), None);
        assert_eq!(parse_version("5.6"), None);
    }

    #[test]
    fn only_engines_older_than_the_rename_are_legacy() {
        for v in ["5.5.0", "5.6.0", "5.6.0b1", "5.6.0b3"] {
            assert!(version_predates_rename(v), "{v}");
        }
        for v in ["5.6.1", "5.6.2b1", "5.6.2", "6.0.0", "dev", ""] {
            assert!(!version_predates_rename(v), "{v}");
        }
        // a new engine with a custom brand is not legacy
        assert!(!running_is_legacy(&Running { brand: "AutoMoto AI".into(), version: "5.6.2".into() }));
    }

    #[test]
    fn an_engine_older_than_the_app_is_stale_but_a_newer_or_unreadable_one_is_not() {
        let r = |v: &str| Running { brand: "Mewlith".into(), version: v.into() };
        assert!(running_is_stale(&r("5.6.1"), "5.6.2b1"));
        assert!(running_is_stale(&r("5.6.2b1"), "5.6.2"));
        assert!(!running_is_stale(&r("5.6.2b1"), "5.6.2b1"));
        assert!(!running_is_stale(&r("5.7.0"), "5.6.2b1"));
        assert!(!running_is_stale(&r("dev"), "5.6.2b1"));
        assert!(running_is_stale(&r("5.6.0"), "dev"), "before the rename is stale whatever the app says");
    }

    #[test]
    fn finds_the_listener_in_netstat_output() {
        let out = "\
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1032
  TCP    127.0.0.1:8765         0.0.0.0:0              LISTENING       18244
  TCP    127.0.0.1:8765         127.0.0.1:50711        ESTABLISHED     18244
  TCP    127.0.0.1:18765        0.0.0.0:0              LISTENING       999
";
        assert_eq!(listener_pid_from_netstat(out, 8765), Some(18244));
        assert_eq!(listener_pid_from_netstat(out, 9999), None);
        assert_eq!(listener_pid_from_netstat("TCP 127.0.0.1:8765 0.0.0.0:0 LISTENING 4", 8765), None, "never a system PID");
    }

    #[test]
    fn reads_lsof_pids() {
        assert_eq!(pids_from_lsof("4242\n 77 \nnot-a-pid\n1\n"), vec![4242, 77]);
    }
}
