//! Detect how this copy of the app was installed, and the GitHub
//! release / SHA256SUMS / terminal-command details the Updates dialog shows.
//!
//! The Microsoft Store (MSIX) build must never self-update. winget users are
//! pointed at `winget upgrade`. NSIS / MSI / portable copies use the signed
//! Tauri updater first, then a SHA-256-checked installer from GitHub.
//! Linux AppImage and the macOS .app update through the signed Tauri updater only
//! (latest.json has linux-*/darwin-* entries). .deb and .rpm copies are owned by the
//! package manager, so they are told to install the new package instead.

#![cfg_attr(not(windows), allow(dead_code))]

use serde::Serialize;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};

pub const REPO: &str = "ymmiah/AutoMotoAI";
pub const STORE_URL: &str = "https://apps.microsoft.com/detail/9N9J7FLSSFG8";
pub const WINGET_STABLE: &str = "ymmiah.Mewlith";
pub const WINGET_BETA: &str = "ymmiah.AutoMotoAI.Beta";
pub const RAW_INSTALL_PS1: &str = "https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/install.ps1";
pub const RAW_INSTALL_SH: &str = "https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/install.sh";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Channel {
    Stable,
    Beta,
}

impl Channel {
    pub fn of(version: &str) -> Self {
        let v = version.trim().trim_start_matches('v');
        if v.contains('-') || looks_like_pep_beta(v) {
            Channel::Beta
        } else {
            Channel::Stable
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Channel::Stable => "stable",
            Channel::Beta => "beta",
        }
    }
}

fn looks_like_pep_beta(v: &str) -> bool {
    // 5.6.2b1 as written by some wheel names
    let last = v.rsplit('.').next().unwrap_or(v);
    last.contains('b') && last.chars().any(|c| c.is_ascii_digit())
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Kind {
    Msix,
    Winget,
    Nsis,
    Msi,
    Portable,
    MacApp,
    Deb,
    Rpm,
    AppImage,
    Unknown,
}

impl Kind {
    pub fn as_str(self) -> &'static str {
        match self {
            Kind::Msix => "msix",
            Kind::Winget => "winget",
            Kind::Nsis => "nsis",
            Kind::Msi => "msi",
            Kind::Portable => "portable",
            Kind::MacApp => "macapp",
            Kind::Deb => "deb",
            Kind::Rpm => "rpm",
            Kind::AppImage => "appimage",
            Kind::Unknown => "unknown",
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Kind::Msix => "Microsoft Store",
            Kind::Winget => "winget",
            Kind::Nsis => "Windows installer (GitHub, current user)",
            Kind::Msi => "Windows MSI (GitHub)",
            Kind::Portable => "Portable app (no installer record)",
            Kind::MacApp => "macOS app",
            Kind::Deb => "Linux .deb package",
            Kind::Rpm => "Linux .rpm package",
            Kind::AppImage => "Linux AppImage",
            Kind::Unknown => "This computer",
        }
    }

    /// The Store and winget copies must not silently run the GitHub installer, and .deb/.rpm copies belong to
    /// the package manager. The AppImage and the macOS .app replace themselves with the signed updater payload.
    pub fn can_self_update(self) -> bool {
        matches!(self, Kind::Nsis | Kind::Msi | Kind::Portable | Kind::AppImage | Kind::MacApp)
    }
}

pub struct DetectOpts<'a> {
    pub is_msix: bool,
    pub winget_present: bool,
    pub exe_path: Option<&'a Path>,
    pub localappdata: Option<&'a Path>,
    pub program_files: &'a [PathBuf],
}

pub fn detect_kind(opts: DetectOpts<'_>) -> Kind {
    if opts.is_msix {
        return Kind::Msix;
    }
    if opts.winget_present {
        return Kind::Winget;
    }
    let exe = opts.exe_path.map(normalize);
    if let (Some(exe), Some(la)) = (exe.as_ref(), opts.localappdata) {
        if is_under(exe, &la.join("Mewlith")) {
            return Kind::Nsis;
        }
    }
    if let Some(exe) = exe.as_ref() {
        for pf in opts.program_files {
            if is_under(exe, &pf.join("Mewlith")) {
                return Kind::Msi;
            }
        }
        return Kind::Portable;
    }
    Kind::Unknown
}

fn normalize(p: &Path) -> PathBuf {
    PathBuf::from(p.to_string_lossy().replace('\\', "/").to_lowercase())
}

fn is_under(exe: &Path, root: &Path) -> bool {
    let root = normalize(root);
    let exe = if exe.is_absolute() || exe.to_string_lossy().contains('/') {
        exe.to_path_buf()
    } else {
        normalize(exe)
    };
    exe.starts_with(&root)
}

pub fn winget_id(channel: Channel) -> &'static str {
    match channel {
        Channel::Beta => WINGET_BETA,
        Channel::Stable => WINGET_STABLE,
    }
}

pub fn winget_command(channel: Channel) -> String {
    format!("winget upgrade --id {}", winget_id(channel))
}

pub fn installer_filename(version: &str, msi: bool) -> String {
    let ver = version.trim().trim_start_matches('v');
    if msi {
        format!("Mewlith-{ver}-Windows-x64.msi")
    } else {
        format!("Mewlith-Setup-{ver}-Windows-x64.exe")
    }
}

/// The release asset the signed updater downloads for this kind of copy; its SHA-256 must be in SHA256SUMS.txt.
/// The names match scripts/ci/release_notes.py names() and scripts/ci/updater_manifest.py.
pub fn updater_asset_name(version: &str, kind: Kind, arch: &str) -> String {
    let ver = version.trim().trim_start_matches('v');
    let linux_arch = if arch == "aarch64" { "aarch64" } else { "x86_64" };
    let mac_arch = if arch == "aarch64" { "arm64" } else { "x64" };
    match kind {
        Kind::AppImage => format!("Mewlith-{ver}-Linux-{linux_arch}.AppImage"),
        Kind::MacApp => format!("Mewlith-{ver}-macOS-{mac_arch}.app.tar.gz"),
        Kind::Msi => installer_filename(ver, true),
        _ => installer_filename(ver, false),
    }
}

/// What a copy that cannot update itself should do, in plain words (shown in the update window).
/// Used by the macOS and Linux installers; Windows has its own winget/MSI/Store paths.
#[cfg_attr(target_os = "windows", allow(dead_code))]
pub fn manual_update_hint(kind: Kind) -> &'static str {
    match kind {
        Kind::Deb => "This copy was installed from a .deb package. Download the new .deb from the release and open it, or run: sudo apt install ./Mewlith-*.deb",
        Kind::Rpm => "This copy was installed from an .rpm package. Download the new .rpm from the release and run: sudo dnf install ./Mewlith-*.rpm",
        Kind::Winget => "This copy was installed with winget. Run the winget command shown in the Updates dialog.",
        Kind::Msix => "The Microsoft Store installs updates for this copy.",
        _ => "Download the new version from the GitHub release.",
    }
}

pub fn parse_sha256sums(text: &str) -> Vec<(String, String)> {
    let mut out = Vec::new();
    for raw in text.lines() {
        let line = raw.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let bytes = line.as_bytes();
        if bytes.len() < 67 {
            continue;
        }
        let hash = &line[..64];
        if !hash.chars().all(|c| c.is_ascii_hexdigit()) {
            continue;
        }
        let rest = line[64..].trim_start();
        let name = rest.trim_start_matches('*').trim();
        if !name.is_empty() {
            out.push((name.to_string(), hash.to_ascii_lowercase()));
        }
    }
    out
}

pub fn expected_digest<'a>(sums: &'a [(String, String)], filename: &str) -> Option<&'a str> {
    sums.iter().find(|(n, _)| n == filename || n == &format!("./{filename}")).map(|(_, h)| h.as_str())
}

pub fn asset_url(tag: &str, name: &str) -> String {
    let t = if tag.starts_with('v') { tag.to_string() } else { format!("v{tag}") };
    format!("https://github.com/{REPO}/releases/download/{t}/{name}")
}

pub fn pick_release_tag(releases: &[serde_json::Value], channel: Channel) -> Option<String> {
    for r in releases {
        let tag = r.get("tag_name").and_then(|v| v.as_str()).unwrap_or("");
        let ver = tag.trim_start_matches('v');
        let pre = r.get("prerelease").and_then(|v| v.as_bool()).unwrap_or(false) || ver.contains('-');
        let draft = r.get("draft").and_then(|v| v.as_bool()).unwrap_or(false);
        if draft {
            continue;
        }
        match channel {
            Channel::Beta if pre => return Some(tag.to_string()),
            Channel::Stable if !pre => return Some(tag.to_string()),
            _ => {}
        }
    }
    None
}

pub fn powershell_update_command(channel: Channel) -> String {
    let ch = if matches!(channel, Channel::Beta) { " -Channel beta" } else { "" };
    format!(
        "$d = Join-Path $env:TEMP 'mewlith-install.ps1'; Invoke-WebRequest -UseBasicParsing -Uri '{RAW_INSTALL_PS1}' -OutFile $d; powershell -NoProfile -ExecutionPolicy Bypass -File $d -UpdateDesktop -Yes{ch}"
    )
}

pub fn bash_update_command() -> String {
    format!("curl -fsSL {RAW_INSTALL_SH} -o /tmp/mewlith-install.sh && bash /tmp/mewlith-install.sh")
}

pub fn stable_feed_url() -> &'static str {
    "https://github.com/ymmiah/AutoMotoAI/releases/latest/download/latest.json"
}

pub fn feed_url_for_tag(tag: &str) -> String {
    asset_url(tag, "latest.json")
}

/// Facts the themed Updates dialog needs, including the copyable commands.
pub fn dialog_install(kind: Kind, channel: Channel) -> serde_json::Value {
    serde_json::json!({
        "kind": kind.as_str(),
        "os": if cfg!(windows) { "windows" } else if cfg!(target_os = "macos") { "macos" } else { "linux" },
        "label": kind.label(),
        "can_self_update": kind.can_self_update(),
        "store_url": STORE_URL,
        "winget_id": winget_id(channel),
        "winget_command": winget_command(channel),
        "powershell": powershell_update_command(channel),
        "bash": bash_update_command(),
    })
}


static CANCEL: AtomicBool = AtomicBool::new(false);

pub fn request_cancel() {
    CANCEL.store(true, Ordering::SeqCst);
}

pub fn reset_cancel() {
    CANCEL.store(false, Ordering::SeqCst);
}

pub fn is_cancelled() -> bool {
    CANCEL.load(Ordering::SeqCst)
}

/// macOS: the .app updates itself from the signed .app.tar.gz in latest.json (the .dmg is for first installs).
/// Linux: the AppImage updates itself; .deb and .rpm copies are updated with the new package.
pub fn detect_unix_kind(exe: Option<&Path>, appimage_env: bool, dpkg_owns: bool, rpm_owns: bool) -> Option<Kind> {
    if appimage_env {
        return Some(Kind::AppImage);
    }
    let p = exe?.to_string_lossy().replace('\\', "/");
    if p.contains(".app/Contents/MacOS/") {
        return Some(Kind::MacApp);
    }
    if dpkg_owns {
        return Some(Kind::Deb);
    }
    if rpm_owns {
        return Some(Kind::Rpm);
    }
    None
}

#[cfg(not(windows))]
fn unix_owner_probe(exe: &Path) -> (bool, bool) {
    let path = exe.to_string_lossy().to_string();
    let run = |cmd: &str, args: &[&str]| -> bool {
        std::process::Command::new(cmd)
            .args(args)
            .arg(&path)
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null())
            .status()
            .map(|s| s.success())
            .unwrap_or(false)
    };
    (run("dpkg", &["-S"]), run("rpm", &["-qf"]))
}

#[cfg(windows)]
fn unix_owner_probe(_exe: &Path) -> (bool, bool) {
    (false, false)
}

pub fn runtime_kind(is_msix: bool) -> Kind {
    let exe = std::env::current_exe().ok();
    if !cfg!(windows) {
        let (dpkg, rpm) = exe.as_deref().map(unix_owner_probe).unwrap_or((false, false));
        if let Some(k) = detect_unix_kind(exe.as_deref(), std::env::var_os("APPIMAGE").is_some(), dpkg, rpm) {
            return k;
        }
        // No Windows installer exists for this OS, so there is nothing to run from GitHub.
        return Kind::Unknown;
    }
    let la = std::env::var_os("LOCALAPPDATA").map(PathBuf::from);
    let mut pfs: Vec<PathBuf> = Vec::new();
    for key in ["ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"] {
        if let Some(v) = std::env::var_os(key) {
            pfs.push(PathBuf::from(v));
        }
    }
    let winget_present = winget_install_present(la.as_deref(), exe.as_deref());
    detect_kind(DetectOpts {
        is_msix,
        winget_present,
        exe_path: exe.as_deref(),
        localappdata: la.as_deref(),
        program_files: &pfs,
    })
}

fn winget_install_present(localappdata: Option<&Path>, exe: Option<&Path>) -> bool {
    let Some(la) = localappdata else { return false };
    let packages = la.join("Microsoft").join("WinGet").join("Packages");
    let Ok(entries) = packages.read_dir() else { return false };
    let mut found = false;
    for ent in entries.flatten() {
        let name = ent.file_name().to_string_lossy().to_ascii_lowercase();
        if name.contains("ymmiah.mewlith") || name.contains("ymmiah.automotoai") {
            found = true;
            break;
        }
    }
    if !found {
        return false;
    }
    // If the running exe is clearly the Store package path, MSIX already won.
    if let Some(exe) = exe {
        let s = exe.to_string_lossy().replace('\\', "/").to_lowercase();
        if s.contains("/windowsapps/") {
            return false;
        }
    }
    true
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    #[test]
    fn channel_follows_the_app_version() {
        assert_eq!(Channel::of("5.6.1"), Channel::Stable);
        assert_eq!(Channel::of("v5.6.1"), Channel::Stable);
        assert_eq!(Channel::of("5.6.2-beta.1"), Channel::Beta);
        assert_eq!(Channel::of("5.6.2b1"), Channel::Beta);
    }

    #[test]
    fn store_and_winget_copies_must_not_self_update() {
        let la = PathBuf::from(r"C:\Users\x\AppData\Local");
        let pf = [PathBuf::from(r"C:\Program Files")];
        assert_eq!(
            detect_kind(DetectOpts {
                is_msix: true,
                winget_present: true,
                exe_path: Some(Path::new(r"C:\a\Mewlith.exe")),
                localappdata: Some(&la),
                program_files: &pf,
            }),
            Kind::Msix
        );
        assert!(!Kind::Msix.can_self_update());
        assert_eq!(
            detect_kind(DetectOpts {
                is_msix: false,
                winget_present: true,
                exe_path: Some(Path::new(r"C:\Users\x\AppData\Local\Mewlith\Mewlith.exe")),
                localappdata: Some(&la),
                program_files: &pf,
            }),
            Kind::Winget
        );
        assert!(!Kind::Winget.can_self_update());
        assert_eq!(
            detect_kind(DetectOpts {
                is_msix: false,
                winget_present: false,
                exe_path: Some(Path::new(r"C:\Users\x\AppData\Local\Mewlith\Mewlith.exe")),
                localappdata: Some(&la),
                program_files: &pf,
            }),
            Kind::Nsis
        );
        assert!(Kind::Nsis.can_self_update());
        assert_eq!(
            detect_kind(DetectOpts {
                is_msix: false,
                winget_present: false,
                exe_path: Some(Path::new(r"C:\Program Files\Mewlith\Mewlith.exe")),
                localappdata: Some(&la),
                program_files: &pf,
            }),
            Kind::Msi
        );
        assert_eq!(
            detect_kind(DetectOpts {
                is_msix: false,
                winget_present: false,
                exe_path: Some(Path::new(r"D:\Portable\Mewlith.exe")),
                localappdata: Some(&la),
                program_files: &pf,
            }),
            Kind::Portable
        );
    }

    #[test]
    fn mac_and_linux_installs_are_recognised_and_never_run_a_github_installer() {
        assert_eq!(detect_unix_kind(Some(Path::new("/x/a.AppImage")), true, false, false), Some(Kind::AppImage));
        assert_eq!(detect_unix_kind(Some(Path::new("/Applications/Mewlith.app/Contents/MacOS/Mewlith")), false, false, false), Some(Kind::MacApp));
        assert_eq!(detect_unix_kind(Some(Path::new("/usr/bin/mewlith")), false, true, false), Some(Kind::Deb));
        assert_eq!(detect_unix_kind(Some(Path::new("/usr/bin/mewlith")), false, false, true), Some(Kind::Rpm));
        assert_eq!(detect_unix_kind(Some(Path::new("/home/x/mewlith")), false, false, false), None);
        for k in [Kind::Deb, Kind::Rpm, Kind::Winget, Kind::Msix, Kind::Unknown] {
            assert!(!k.can_self_update());
        }
        for k in [Kind::MacApp, Kind::AppImage] {
            assert!(k.can_self_update());
        }
    }

    #[test]
    fn updater_assets_match_the_release_names() {
        assert_eq!(updater_asset_name("v5.6.3", Kind::AppImage, "x86_64"), "Mewlith-5.6.3-Linux-x86_64.AppImage");
        assert_eq!(updater_asset_name("5.6.3", Kind::AppImage, "aarch64"), "Mewlith-5.6.3-Linux-aarch64.AppImage");
        assert_eq!(updater_asset_name("5.6.3", Kind::MacApp, "aarch64"), "Mewlith-5.6.3-macOS-arm64.app.tar.gz");
        assert_eq!(updater_asset_name("5.6.3", Kind::MacApp, "x86_64"), "Mewlith-5.6.3-macOS-x64.app.tar.gz");
        assert_eq!(updater_asset_name("5.6.3", Kind::Msi, "x86_64"), "Mewlith-5.6.3-Windows-x64.msi");
        assert_eq!(updater_asset_name("5.6.3", Kind::Nsis, "x86_64"), "Mewlith-Setup-5.6.3-Windows-x64.exe");
        assert!(manual_update_hint(Kind::Deb).contains(".deb"));
        assert!(manual_update_hint(Kind::Rpm).contains(".rpm"));
    }

    #[test]
    fn sha256sums_and_release_pick_match_the_python_helpers() {
        let text = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa  Mewlith-Setup-5.6.2-beta.2-Windows-x64.exe\n\
                    bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb *Mewlith-5.6.2-beta.2-Windows-x64.msi\n";
        let sums = parse_sha256sums(text);
        let setup = installer_filename("5.6.2-beta.2", false);
        assert_eq!(setup, "Mewlith-Setup-5.6.2-beta.2-Windows-x64.exe");
        assert_eq!(expected_digest(&sums, &setup), Some("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"));
        let releases = serde_json::json!([
            {"tag_name": "v5.6.2-beta.2", "prerelease": true, "draft": false},
            {"tag_name": "v5.6.1", "prerelease": false, "draft": false}
        ]);
        let list = releases.as_array().unwrap();
        assert_eq!(pick_release_tag(list, Channel::Beta).as_deref(), Some("v5.6.2-beta.2"));
        assert_eq!(pick_release_tag(list, Channel::Stable).as_deref(), Some("v5.6.1"));
        let cmd = powershell_update_command(Channel::Beta);
        assert!(cmd.contains("-UpdateDesktop") && cmd.contains("-Channel beta"));
        assert!(!cmd.to_ascii_lowercase().contains("| iex"));
    }
}
