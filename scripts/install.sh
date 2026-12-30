#!/usr/bin/env bash
# Mewlith installer for Linux, macOS, ChromeOS (Linux) and Raspberry Pi.
#
#   ./scripts/install.sh                     # release wheel (SHA-256 checked) into its own virtualenv
#   ./scripts/install.sh --from-source       # this checkout instead (developers, newest code)
#   ./scripts/install.sh --system-deps       # also install LibreOffice, poppler, 7-Zip, PHP (asks first, uses sudo)
#   ./scripts/install.sh --service           # also start Mewlith when you log in (systemd user service / launchd)
#   ./scripts/install.sh --uninstall         # remove the program (keeps your data in ~/.mewlith)
#
# Safe by design: nothing is piped into a shell, the release wheel is checked against a pinned SHA-256,
# nothing runs as root except the optional --system-deps package install (shown and confirmed first),
# and your keys go into ~/.mewlith/.env (mode 600), never into this folder.
set -euo pipefail

VERSION="5.7.4"
REPO="ymmiah/AutoMotoAI"
# pinned checksums of the wheels attached to the GitHub releases
sha_for() {
  case "$1" in
    5.5.0) echo "755bc31b8f8b6f1ed5330c5356b05e9509f94f0eafc3b6e9aa7eab443f223107" ;;
    5.6.0b1) echo "0c9529605b3d18e9739f408da745074a48dd77408fdc4526e241938955a13b22" ;;  # beta (tag v5.6.0-beta.1)
    5.6.0b2) echo "f4c1ab42003f2cf8964dfec783e005fa847a38831d5f22385b119d27922f68c5" ;;  # beta (tag v5.6.0-beta.2)
    5.6.0b3) echo "48dbf3a3f08c95781221fef287b8377f80a7caecba79e9b07a15a04a6f488216" ;;  # beta (tag v5.6.0-beta.3)
    5.6.0) echo "f95bad6d29346839382a4e770e539e800109bc3ab28d91b9c99b48f7f7dc633e" ;;  # stable (tag v5.6.0)
    5.6.1) echo "05c912fb57f3499d7a62c566e4c29f9937f93e09e09d2e47979b2b73d3301be3" ;;  # stable (tag v5.6.1)
    5.7.0) echo "35c23116a50ae827921f24588163fce4c1e11602e621763bbb9dd735f4420566" ;;  # stable (tag v5.7.0)
    5.7.1) echo "062356730af7154c0931075902420d4a4a782aed0b132d9df8ff4f3f2dd1f0fa" ;;  # stable (tag v5.7.1)
    5.7.3) echo "800d745ac039fb43413f92e5694e545a1942d1b5cbc081ccac1bd691277f9006" ;;  # stable (tag v5.7.3)
    5.7.4) echo "c012abff389f288e83b83a9d8a956a0d58d2ed2e5a3ac4bec4b8295d3dfbec8f" ;;  # stable (tag v5.7.4)
    5.7.2) echo "78230ae41886a99ff5bdca94591f1c61994e05402fbe08b1b83d17e07db59fad" ;;  # stable (tag v5.7.2)
    *) echo "" ;;
  esac
}

# Releases through 5.6.0 shipped as automoto_ai-*.whl; 5.6.1 and later ship as mewlith-*.whl.
wheel_name_for() {
  case "$1" in
    5.5.0|5.6.0b1|5.6.0b2|5.6.0b3|5.6.0) echo "automoto_ai-$1-py3-none-any.whl" ;;
    *) echo "mewlith-$1-py3-none-any.whl" ;;
  esac
}

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
DATA_DIR="${MEWLITH_DATA_DIR:-${AUTOMOTO_DATA_DIR:-$HOME/.mewlith}}"  # AUTOMOTO_*: the names before the rename
VENV="${MEWLITH_VENV:-${AUTOMOTO_VENV:-${XDG_DATA_HOME:-$HOME/.local/share}/mewlith/venv}}"
BIN_DIR="${MEWLITH_BIN_DIR:-${AUTOMOTO_BIN_DIR:-$HOME/.local/bin}}"
SOURCE="release"   # release | source | git
SRC_DIR="$REPO_DIR"
GIT_REF="main"
EXTRAS="office"
SHA=""
WHEEL=""
SYSTEM_DEPS=0
SERVICE=0
YES=0
UNIT="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/mewlith.service"
PLIST="$HOME/Library/LaunchAgents/com.ymmiah.mewlith.plist"
ACTION="install"

say()  { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!!\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31mxx\033[0m %s\n' "$*" >&2; exit 1; }

usage() {
  sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
  cat <<USAGE

Options:
  --version X        release to install (default $VERSION)
  --sha256 HASH      checksum for a release that isn't pinned in this script
  --wheel FILE       install a wheel you already downloaded (checked against the pinned SHA-256 or --sha256)
  --from-source [D]  install from a source checkout (default: this repo, $REPO_DIR)
  --from-git REF     install from GitHub at a tag/branch (needs git), e.g. --from-git main
  --extras LIST      optional Python extras: office (pandas, default), data (Parquet/7z/TOML), desktop (pyautogui); "" for none
  --full             same as --extras office,data
  --system-deps      install LibreOffice, poppler, 7-Zip and PHP with your package manager (sudo, asks first)
  --venv DIR         virtualenv location (default $VENV)
  --bin-dir DIR      where the \`mewlith\` command goes (default $BIN_DIR)
  --service          start Mewlith automatically at login (Linux: systemd user service, macOS: launchd agent)
  --yes              don't ask before --system-deps / --uninstall --purge
  --update-desktop   updates the engine (SHA-256 checked). To update the Mac app, download the new unsigned .dmg from the GitHub release (it does not auto-update).
  --uninstall        remove the virtualenv and the command (keeps $DATA_DIR)
  --purge            with --uninstall: also delete $DATA_DIR (chats, memory, files, keys)
USAGE
}

PURGE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --version) VERSION="${2:?}"; shift 2 ;;
    --sha256) SHA="${2:?}"; shift 2 ;;
    --wheel) WHEEL="${2:?}"; shift 2 ;;
    --from-source) SOURCE="source"; if [ $# -gt 1 ] && [ "${2#--}" = "$2" ]; then SRC_DIR="$2"; shift; fi; shift ;;
    --from-git) SOURCE="git"; GIT_REF="${2:?}"; shift 2 ;;
    --extras) EXTRAS="${2-}"; shift 2 ;;
    --full) EXTRAS="office,data"; shift ;;
    --system-deps) SYSTEM_DEPS=1; shift ;;
    --service) SERVICE=1; shift ;;
    --venv) VENV="${2:?}"; shift 2 ;;
    --bin-dir) BIN_DIR="${2:?}"; shift 2 ;;
    --yes|-y) YES=1; shift ;;
    --headless) HEADLESS=1; YES=1; shift ;;
    --update-desktop|--update-app) warn "This flag updates the engine only (the wheel is SHA-256 checked). On a Mac, download the new unsigned .dmg from the GitHub release to update the app (right-click → Open the first time). Linux has no desktop installer yet."; shift ;;
    --uninstall) ACTION="uninstall"; shift ;;
    --purge) PURGE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option: $1 (see --help)" ;;
  esac
done

confirm() {  # confirm "question" -> 0 if yes
  [ "$YES" = 1 ] && return 0
  [ -t 0 ] || { warn "not a terminal - pass --yes to agree"; return 1; }
  printf '%s [y/N] ' "$1"; read -r ans; case "$ans" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}

have_user_systemd() { command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; }

remove_service() {
  if [ -f "$UNIT" ]; then
    have_user_systemd && systemctl --user disable --now mewlith.service >/dev/null 2>&1 || true
    rm -f "$UNIT"; have_user_systemd && systemctl --user daemon-reload || true
    say "Removed the systemd user service"
  fi
  if [ -f "$PLIST" ]; then
    launchctl bootout "gui/$(id -u)" "$PLIST" >/dev/null 2>&1 || true
    rm -f "$PLIST"; say "Removed the launchd agent"
  fi
}

if [ "$ACTION" = "uninstall" ]; then
  remove_service
  say "Removing $VENV and $BIN_DIR/mewlith"
  rm -rf "$VENV"; rm -f "$BIN_DIR/mewlith"
  if [ -f "$BIN_DIR/automoto" ] && grep -q "made by scripts/install.sh" "$BIN_DIR/automoto" 2>/dev/null; then rm -f "$BIN_DIR/automoto"; fi
  if [ "$PURGE" = 1 ]; then
    if confirm "Also delete $DATA_DIR (chats, memory, workspace files, keys)?"; then rm -rf "$DATA_DIR"; say "Deleted $DATA_DIR"; fi
  else
    say "Kept your data in $DATA_DIR (delete it yourself, or run with --uninstall --purge)"
  fi
  exit 0
fi

# ---- 1. Python 3.11+ -------------------------------------------------------------------------------
PY=""
for c in python3.13 python3.12 python3.11 python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
    PY="$(command -v "$c")"; break
  fi
done
if [ -z "$PY" ]; then
  warn "Python 3.11 or newer is needed. Install it, then run this again:"
  case "$(uname -s)" in
    Darwin) echo "  brew install python@3.12      (Homebrew: https://brew.sh)" ;;
    *) echo "  Ubuntu/Debian: sudo apt install python3 python3-venv   Fedora: sudo dnf install python3   Arch: sudo pacman -S python" ;;
  esac
  exit 1
fi
say "Using $("$PY" -V 2>&1) at $PY"
SHARED_PREEXISTING="python3"
SHARED_INSTALLED=""

# ---- 2. optional system tools (LibreOffice, poppler, 7-Zip, PHP) -----------------------------------
if [ "$SYSTEM_DEPS" = 1 ]; then
  CMD=""
  if [ "$(uname -s)" = "Darwin" ]; then
    command -v brew >/dev/null 2>&1 || die "Homebrew not found - install it from https://brew.sh first"
    CMD="brew install poppler sevenzip php && brew install --cask libreoffice"
  elif command -v apt-get >/dev/null 2>&1; then
    CMD="sudo apt-get update && sudo apt-get install -y --no-install-recommends libreoffice-writer libreoffice-calc libreoffice-impress poppler-utils 7zip php-cli"
  elif command -v dnf >/dev/null 2>&1; then
    CMD="sudo dnf install -y libreoffice-writer libreoffice-calc libreoffice-impress poppler-utils 7zip php-cli"
  elif command -v pacman >/dev/null 2>&1; then
    CMD="sudo pacman -S --needed --noconfirm libreoffice-fresh poppler 7zip php"
  fi
  if [ -z "$CMD" ]; then
    warn "Unknown package manager - install LibreOffice, poppler (pdftotext), 7-Zip and PHP yourself (all optional)."
  else
    echo "  $CMD"
    if confirm "Run this to install the optional Office/PDF/archive/PHP tools?"; then
      _had_lo=0; _had_pdf=0; _had_7z=0; _had_php=0
      command -v soffice >/dev/null 2>&1 && _had_lo=1 && SHARED_PREEXISTING="$SHARED_PREEXISTING libreoffice"
      command -v pdftotext >/dev/null 2>&1 && _had_pdf=1 && SHARED_PREEXISTING="$SHARED_PREEXISTING poppler"
      (command -v 7z >/dev/null 2>&1 || command -v 7zz >/dev/null 2>&1) && _had_7z=1 && SHARED_PREEXISTING="$SHARED_PREEXISTING 7zip"
      command -v php >/dev/null 2>&1 && _had_php=1 && SHARED_PREEXISTING="$SHARED_PREEXISTING php"
      sh -c "$CMD"
      [ "$_had_lo" = 0 ] && command -v soffice >/dev/null 2>&1 && SHARED_INSTALLED="$SHARED_INSTALLED libreoffice"
      [ "$_had_pdf" = 0 ] && command -v pdftotext >/dev/null 2>&1 && SHARED_INSTALLED="$SHARED_INSTALLED poppler"
      [ "$_had_7z" = 0 ] && (command -v 7z >/dev/null 2>&1 || command -v 7zz >/dev/null 2>&1) && SHARED_INSTALLED="$SHARED_INSTALLED 7zip"
      [ "$_had_php" = 0 ] && command -v php >/dev/null 2>&1 && SHARED_INSTALLED="$SHARED_INSTALLED php"
    else warn "Skipped system tools."; fi
  fi
fi

# ---- 3. virtualenv ---------------------------------------------------------------------------------
if [ ! -x "$VENV/bin/python" ]; then
  say "Creating a private virtualenv in $VENV"
  mkdir -p "$(dirname "$VENV")"
  if ! "$PY" -m venv "$VENV" 2>/tmp/mewlith-venv.err; then
    cat /tmp/mewlith-venv.err >&2
    die "Couldn't create a virtualenv. On Ubuntu/Debian run: sudo apt install python3-venv"
  fi
fi
VPY="$VENV/bin/python"
"$VPY" -m pip install --quiet --upgrade pip

# ---- 4. get and install Mewlith -------------------------------------------------------------------
EXTRA_SPEC=""
[ -n "$EXTRAS" ] && EXTRA_SPEC="[$EXTRAS]"
case "$SOURCE" in
  release)
    PINNED="$(sha_for "$VERSION")"
    [ -n "$SHA" ] || SHA="$PINNED"
    [ -n "$SHA" ] || die "No pinned checksum for $VERSION - pass --sha256 <hash from the release page> or use --from-source"
    # pip needs the wheel's own file name (automoto_ai-* before the rename, mewlith-* from 5.6.1).
    if [ -n "$WHEEL" ]; then NAME="$(basename "$WHEEL")"
    else NAME="$(wheel_name_for "$VERSION")"; fi
    TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
    if [ -n "$WHEEL" ]; then
      cp "$WHEEL" "$TMP/$NAME"
    else
      # beta wheels (5.6.0b1) live under the tag v5.6.0-beta.1
      TAG="v$(printf %s "$VERSION" | sed -E 's/^([0-9]+\.[0-9]+\.[0-9]+)b([0-9]+)$/\1-beta.\2/')"
      URL="https://github.com/$REPO/releases/download/$TAG/$NAME"
      say "Downloading $URL"
      "$VPY" - "$URL" "$TMP/$NAME" <<'PYDL'
import sys, urllib.request
url, out = sys.argv[1], sys.argv[2]
if not url.startswith("https://github.com/"):
    raise SystemExit("refusing a non-GitHub URL")
with urllib.request.urlopen(url, timeout=120) as r, open(out, "wb") as f:  # nosec - fixed https URL
    f.write(r.read())
PYDL
    fi
    GOT="$("$VPY" -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$TMP/$NAME")"
    [ "$GOT" = "$SHA" ] || die "Checksum mismatch for $NAME (got $GOT, expected $SHA) - not installing"
    say "SHA-256 verified: $GOT"
    "$VPY" -m pip install --quiet --upgrade "$TMP/$NAME$EXTRA_SPEC"
    ;;
  source)
    [ -f "$SRC_DIR/pyproject.toml" ] || die "$SRC_DIR is not a Mewlith source folder (no pyproject.toml)"
    say "Installing from source: $SRC_DIR"
    "$VPY" -m pip install --quiet --upgrade "$SRC_DIR$EXTRA_SPEC"
    ;;
  git)
    command -v git >/dev/null 2>&1 || die "git is needed for --from-git"
    say "Installing from https://github.com/$REPO @ $GIT_REF"
    "$VPY" -m pip install --quiet --upgrade "mewlith$EXTRA_SPEC @ git+https://github.com/$REPO.git@$GIT_REF"
    ;;
esac

# ---- 4b. upgrading from AutoMoto AI (Mewlith's old name) -------------------------------------------
# Copy (never move) ~/.automoto to ~/.mewlith once, so chats, memory, keys and files come along; swap the old
# login service for the new one; and keep the old `automoto` command working as a pointer to `mewlith`.
OLD_DATA="$HOME/.automoto"
if [ -z "${MEWLITH_DATA_DIR:-}${AUTOMOTO_DATA_DIR:-}" ] && [ ! -e "$DATA_DIR" ] && [ -d "$OLD_DATA" ] && [ ! -L "$OLD_DATA" ]; then
  if cp -Rp "$OLD_DATA" "$DATA_DIR.migrating.$$" && mv "$DATA_DIR.migrating.$$" "$DATA_DIR"; then
    printf 'Mewlith (formerly AutoMoto AI) now keeps its data in %s.\nThis folder was copied there and is no longer used.\n' "$DATA_DIR" > "$OLD_DATA/MOVED-TO-MEWLITH.txt" 2>/dev/null || true
    say "Copied your AutoMoto data from $OLD_DATA to $DATA_DIR (the old folder is kept; delete it when you're happy)"
  else
    rm -rf "$DATA_DIR.migrating.$$"; warn "couldn't copy $OLD_DATA - Mewlith will try again when it starts"
  fi
fi
OLD_UNIT="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/automoto.service"
OLD_PLIST="$HOME/Library/LaunchAgents/com.ymmiah.automoto.plist"
if [ -f "$OLD_UNIT" ]; then
  have_user_systemd && systemctl --user disable --now automoto.service >/dev/null 2>&1 || true
  rm -f "$OLD_UNIT"; have_user_systemd && systemctl --user daemon-reload || true
  SERVICE=1; say "Replaced the old AutoMoto login service with the Mewlith one"
fi
if [ -f "$OLD_PLIST" ]; then
  launchctl bootout "gui/$(id -u)" "$OLD_PLIST" >/dev/null 2>&1 || true
  rm -f "$OLD_PLIST"; SERVICE=1; say "Replaced the old AutoMoto launchd agent with the Mewlith one"
fi
if [ -f "$BIN_DIR/automoto" ] && grep -q "made by scripts/install.sh" "$BIN_DIR/automoto" 2>/dev/null; then
  printf '#!/bin/sh\n# Old name, made by scripts/install.sh: AutoMoto AI is now Mewlith.\nexec "%s" "$@"\n' "$BIN_DIR/mewlith" > "$BIN_DIR/automoto"
  chmod 755 "$BIN_DIR/automoto"
fi

# An old AutoMoto AI app or engine left over from before the rename would open the old window. The app itself can
# only be removed by you (dragging it to the Trash / your package manager), so say so instead of deleting it.
for OLD_APP in "/Applications/AutoMoto AI.app" "$HOME/Applications/AutoMoto AI.app"; do
  if [ -d "$OLD_APP" ]; then
    warn "the old '$OLD_APP' is still installed. Move it to the Trash: Mewlith.app replaces it (your data was copied to $DATA_DIR)."
  fi
done
if command -v dpkg >/dev/null 2>&1 && dpkg -s automoto-ai >/dev/null 2>&1; then
  warn "the old 'automoto-ai' package is still installed. Remove it with: sudo apt remove automoto-ai (the Mewlith package replaces it)."
fi
if command -v curl >/dev/null 2>&1; then
  case "$(curl -fsS --max-time 2 http://127.0.0.1:8765/api/health 2>/dev/null || true)" in
    *'"app":"AutoMoto'*) warn "an old AutoMoto AI engine is still running on port 8765 and would show the old look. Quit it (or log out and in), or click 'Close the old engine' in the Mewlith app." ;;
  esac
fi

# ---- 5. the `mewlith` command (reads ~/.mewlith/.env) -------------------------------------------
mkdir -p "$BIN_DIR"
cat > "$BIN_DIR/mewlith" <<WRAP
#!/bin/sh
# Mewlith launcher made by scripts/install.sh - loads keys from \$MEWLITH_DATA_DIR/.env (default ~/.mewlith/.env)
exec "$VPY" -c 'import os, sys
sys.path[:] = [p for p in sys.path if p not in ("", ".")]  # never pick up an mewlith/ folder in the current directory
from dotenv import load_dotenv
d = os.environ.get("MEWLITH_DATA_DIR") or os.environ.get("AUTOMOTO_DATA_DIR") or os.path.join(os.path.expanduser("~"), ".mewlith")
load_dotenv(os.path.join(os.path.expanduser(d), ".env"), override=False)
sys.argv[0] = "mewlith"
import importlib.util
m = "mewlith" if importlib.util.find_spec("mewlith") else "automoto"  # releases before the rename
sys.exit(__import__(m + ".cli", fromlist=["main"]).main())' "\$@"
WRAP
chmod 755 "$BIN_DIR/mewlith"

# ---- 6. settings file for keys -----------------------------------------------------------------------

# Record shared system tools installed by Mewlith vs pre-existing so uninstall asks before touching shared tools.
mkdir -p "$DATA_DIR"
"$VPY" - "$DATA_DIR/install-manifest.json" "$VERSION" "$SHARED_INSTALLED" "$SHARED_PREEXISTING" <<'PYMANIFEST'
import json, pathlib, sys, time
p, ver, inst_raw, pre_raw = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3].split(), sys.argv[4].split()
prior = []
if p.is_file():
    try:
        prior = json.loads(p.read_text(encoding="utf-8")).get("shared_tools_installed_by_mewlith") or []
    except Exception:
        prior = []
seen = {x.get("id") for x in prior if isinstance(x, dict)}
for name in inst_raw:
    if name and name not in seen:
        prior.append({"id": name, "name": name, "manager": "system"})
        seen.add(name)
data = {
    "schema_version": 1,
    "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "mewlith_version": ver,
    "shared_tools_installed_by_mewlith": prior,
    "shared_tools_preexisting": sorted(set(x for x in pre_raw if x)),
}
p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
PYMANIFEST
chmod 700 "$DATA_DIR" 2>/dev/null || true
if [ ! -f "$DATA_DIR/.env" ]; then
  umask 077
  cat > "$DATA_DIR/.env" <<'ENV'
# Mewlith settings. Add at least ONE key (free: NVIDIA NIM at https://build.nvidia.com,
# Gemini at https://aistudio.google.com/apikey, Groq at https://console.groq.com/keys,
# OpenRouter at https://openrouter.ai/keys). Environment variables override this file.
NVIDIA_API_KEY=
GEMINI_API_KEY=
GROQ_API_KEY=
OPENROUTER_API_KEY=
# Slow answers / timeouts? Raise this (seconds):
AI_TIMEOUT=120
ENV
  say "Created $DATA_DIR/.env (only you can read it) - put your key(s) there"
else
  say "Kept your existing $DATA_DIR/.env"
fi

# ---- 7. check ------------------------------------------------------------------------------------------
"$BIN_DIR/mewlith" --version

# ---- 8. optional: start at login ----------------------------------------------------------------------
if [ "$SERVICE" = 1 ]; then
  SVC_PATH="$BIN_DIR:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
  if [ "$(uname -s)" = "Darwin" ]; then
    mkdir -p "$(dirname "$PLIST")"
    cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.ymmiah.mewlith</string>
  <key>ProgramArguments</key>
  <array><string>$BIN_DIR/mewlith</string><string>serve</string><string>--no-browser</string></array>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>$SVC_PATH</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>StandardOutPath</key><string>$DATA_DIR/mewlith.log</string>
  <key>StandardErrorPath</key><string>$DATA_DIR/mewlith.log</string>
</dict>
</plist>
PL
    launchctl bootout "gui/$(id -u)" "$PLIST" >/dev/null 2>&1 || true
    if launchctl bootstrap "gui/$(id -u)" "$PLIST"; then
      say "Mewlith now starts when you log in (launchd agent $PLIST). Open it with: mewlith open"
    else
      warn "Couldn't load the launchd agent; it will load at your next login ($PLIST)"
    fi
  else
    mkdir -p "$(dirname "$UNIT")"
    cat > "$UNIT" <<UN
[Unit]
Description=Mewlith (local web app on http://127.0.0.1:8765)
After=network-online.target

[Service]
ExecStart=$BIN_DIR/mewlith serve --no-browser
Environment=PATH=$SVC_PATH
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
UN
    if have_user_systemd; then
      systemctl --user daemon-reload
      systemctl --user enable --now mewlith.service
      say "Mewlith now runs as a systemd user service. Open it with: mewlith open   (logs: journalctl --user -u mewlith)"
      say "To keep it running after you log out / at boot: sudo loginctl enable-linger $USER"
    else
      warn "No systemd user session here (containers, WSL without systemd, ChromeOS). Wrote $UNIT anyway;"
      warn "start Mewlith yourself with: mewlith serve"
    fi
  fi
fi
case ":$PATH:" in
  *":$BIN_DIR:"*) RUN="mewlith" ;;
  *) RUN="$BIN_DIR/mewlith"
     warn "$BIN_DIR is not on your PATH. Add it:  echo 'export PATH=\"$BIN_DIR:\$PATH\"' >> ~/.$(basename "${SHELL:-bash}")rc  (then open a new terminal)" ;;
esac
if [ "${HEADLESS:-0}" = "1" ]; then
  printf 'MEWLITH_STEP|100|Mewlith engine is ready.\n'
else
cat <<DONE

Done. Next:
  1. Edit $DATA_DIR/.env and paste a key (e.g. NVIDIA_API_KEY=nvapi-...)
  2. $RUN status          # shows which AIs are ready
  3. $RUN serve           # opens the web app in your browser (http://127.0.0.1:8765)
Guide: https://github.com/$REPO/blob/main/docs/INSTALL.md
DONE
fi
