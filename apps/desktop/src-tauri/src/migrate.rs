// One-time upgrade from the AutoMoto-era app identity (com.ymmiah.automoto) to com.ymmiah.mewlith.
//
// Tauri keeps the app's folders under its identifier (config: settings.json, data, local data: the WebView's
// storage on Windows, logs). The first time the renamed app starts, each of those folders is copied from the
// old identifier's folder IF the new one is missing or empty. Copy, never move: an older install keeps
// working, and nothing is lost if the copy is interrupted (it simply runs again next start). Saved sign-ins in
// the OS credential store are migrated separately (account.rs, read-old-then-write-new).
use std::path::{Path, PathBuf};

use tauri::{AppHandle, Manager};

pub const OLD_IDENTIFIER: &str = "com.ymmiah.automoto";

/// The old identifier's twin of `new_dir`: same parent, last component swapped. None if `new_dir` isn't an
/// identifier folder (e.g. a platform that nests it differently).
pub fn legacy_twin(new_dir: &Path, new_identifier: &str) -> Option<PathBuf> {
    let last = new_dir.file_name()?.to_str()?;
    if last != new_identifier {
        return None;
    }
    Some(new_dir.with_file_name(OLD_IDENTIFIER))
}

fn is_empty_dir(p: &Path) -> bool {
    match std::fs::read_dir(p) {
        Ok(mut it) => it.next().is_none(),
        Err(_) => true, // missing counts as empty
    }
}

/// Browser caches inside a WebView profile. They are never carried over: a copied HTTP or script cache from the
/// AutoMoto-era app would keep serving old pages and scripts after the upgrade. Settings, cookies and local
/// storage are kept.
const CACHE_DIRS: [&str; 7] = ["Cache", "Code Cache", "GPUCache", "DawnCache", "ShaderCache", "GrShaderCache", "Service Worker"];

fn is_cache_dir(name: &std::ffi::OsStr) -> bool {
    CACHE_DIRS.iter().any(|c| name.eq_ignore_ascii_case(c))
}

/// Copy `from` into `to` (recursively). Symlinks are skipped, never followed. Cache folders are skipped.
pub fn copy_tree(from: &Path, to: &Path) -> std::io::Result<()> {
    std::fs::create_dir_all(to)?;
    for entry in std::fs::read_dir(from)? {
        let entry = entry?;
        let kind = entry.file_type()?;
        let dest = to.join(entry.file_name());
        if kind.is_symlink() {
            continue;
        } else if kind.is_dir() {
            if is_cache_dir(&entry.file_name()) {
                continue;
            }
            copy_tree(&entry.path(), &dest)?;
        } else if kind.is_file() {
            std::fs::copy(entry.path(), &dest)?;
        }
    }
    Ok(())
}

/// Copy `old` to `new` if `new` is missing/empty and `old` has something in it. Returns true if it copied.
/// The copy goes to a temporary sibling first and is renamed into place, so a half copy is never used.
pub fn migrate_dir(old: &Path, new: &Path) -> bool {
    if !old.is_dir() || is_empty_dir(old) || !is_empty_dir(new) {
        return false;
    }
    let tmp = new.with_file_name(format!(
        "{}.migrating-{}",
        new.file_name().and_then(|n| n.to_str()).unwrap_or("app"),
        std::process::id()
    ));
    let _ = std::fs::remove_dir_all(&tmp);
    if copy_tree(old, &tmp).is_err() {
        let _ = std::fs::remove_dir_all(&tmp);
        return false;
    }
    if new.exists() {
        let _ = std::fs::remove_dir(new); // empty by the check above
    }
    if std::fs::rename(&tmp, new).is_err() {
        let _ = std::fs::remove_dir_all(&tmp);
        return false;
    }
    true
}

/// Run once at start-up, before any window (and so any WebView storage) exists.
pub fn migrate_app_dirs(app: &AppHandle) {
    let id = app.config().identifier.clone();
    let p = app.path();
    let dirs = [p.app_config_dir(), p.app_data_dir(), p.app_local_data_dir(), p.app_log_dir()];
    let mut seen: Vec<PathBuf> = Vec::new();
    for new in dirs.into_iter().flatten() {
        if seen.contains(&new) {
            continue;
        }
        seen.push(new.clone());
        if let Some(old) = legacy_twin(&new, &id) {
            migrate_dir(&old, &new);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> tempfile::TempDir {
        // Exclusive random folder; no fixed PID-derived path or preemptive
        // recursive deletion. Keep it alive for the entire test and report
        // the actual runner error if its temporary directory is unusable.
        tempfile::Builder::new()
            .prefix(&format!("mewlith-migrate-{name}-"))
            .tempdir()
            .unwrap_or_else(|e| panic!("Cannot create migration fixture in {:?}: {e}", std::env::temp_dir()))
    }

    #[test]
    fn twin_swaps_only_the_identifier_folder() {
        let new = Path::new("/home/u/.config/com.ymmiah.mewlith");
        assert_eq!(legacy_twin(new, "com.ymmiah.mewlith").unwrap(), Path::new("/home/u/.config/com.ymmiah.automoto"));
        assert!(legacy_twin(Path::new("/home/u/.config/other"), "com.ymmiah.mewlith").is_none());
    }

    #[test]
    fn copies_old_settings_when_new_is_missing_and_keeps_the_old_copy() {
        let fixture = tmp("copy");
        let root = fixture.path();
        let old = root.join("com.ymmiah.automoto");
        std::fs::create_dir_all(old.join("EBWebView")).unwrap_or_else(|e| panic!("Cannot create {:?}: {e}", old.join("EBWebView")));
        std::fs::write(old.join("settings.json"), r#"{"mode":"local"}"#).unwrap();
        std::fs::write(old.join("EBWebView").join("Local State"), "x").unwrap();
        let new = root.join("com.ymmiah.mewlith");
        assert!(migrate_dir(&old, &new));
        assert_eq!(std::fs::read_to_string(new.join("settings.json")).unwrap(), r#"{"mode":"local"}"#);
        assert!(new.join("EBWebView").join("Local State").is_file());
        assert!(old.join("settings.json").is_file(), "the old folder is copied, not moved");
    }

    #[test]
    fn stale_web_caches_are_not_carried_over() {
        let fixture = tmp("cache");
        let root = fixture.path();
        let old = root.join("com.ymmiah.automoto");
        for d in ["Cache", "Code Cache", "GPUCache", "Service Worker"] {
            let cache_dir = old.join("EBWebView").join("Default").join(d);
            std::fs::create_dir_all(&cache_dir).unwrap_or_else(|e| panic!("Cannot create {cache_dir:?}: {e}"));
            std::fs::write(old.join("EBWebView").join("Default").join(d).join("old.js"), "stale").unwrap();
        }
        std::fs::create_dir_all(old.join("EBWebView").join("Default").join("Local Storage")).unwrap();
        std::fs::write(old.join("EBWebView").join("Default").join("Local Storage").join("leveldb"), "prefs").unwrap();
        let new = root.join("com.ymmiah.mewlith");
        assert!(migrate_dir(&old, &new));
        for d in ["Cache", "Code Cache", "GPUCache", "Service Worker"] {
            assert!(!new.join("EBWebView").join("Default").join(d).exists(), "{d} must not be copied");
        }
        assert!(new.join("EBWebView").join("Default").join("Local Storage").join("leveldb").is_file(), "preferences are kept");
        assert!(old.join("EBWebView").join("Default").join("Cache").join("old.js").is_file(), "the old folder is untouched");
    }

    #[test]
    fn never_overwrites_a_new_folder_that_has_data() {
        let fixture = tmp("keep");
        let root = fixture.path();
        let old = root.join("com.ymmiah.automoto");
        let new = root.join("com.ymmiah.mewlith");
        std::fs::create_dir_all(&old).unwrap();
        std::fs::create_dir_all(&new).unwrap();
        std::fs::write(old.join("settings.json"), "old").unwrap();
        std::fs::write(new.join("settings.json"), "new").unwrap();
        assert!(!migrate_dir(&old, &new));
        assert_eq!(std::fs::read_to_string(new.join("settings.json")).unwrap(), "new");
    }
}
