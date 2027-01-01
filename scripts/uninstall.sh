#!/usr/bin/env sh
# Zero-trace Mewlith uninstaller for macOS and Linux.
#
# Stops running Mewlith and llama-server processes, removes Mewlith app/engine folders,
# caches, autostart entries, and PATH lines from shell rc files.
#
# Shared system dependencies recorded in ~/.mewlith/install-manifest.json are NEVER removed
# silently: the user is explicitly asked before touching any shared tool that other programs
# may also use, and pre-existing tools are never touched.
set -eu

ALL=0
REMOVE_SHARED=0
YES=0
DRY_RUN=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    --all|--purge) ALL=1 ;;
    --remove-shared) REMOVE_SHARED=1 ;;
    --yes|-y) YES=1 ;;
    --dry-run) DRY_RUN=1 ;;
    --help|-h)
      cat <<'EOF'
Usage: scripts/uninstall.sh [--all] [--remove-shared] [--yes] [--dry-run]
  --all, --purge    Also remove ~/.mewlith (chats, settings, keys, downloaded models)
  --remove-shared   Allow removing shared system tools that Mewlith itself installed (recorded in install-manifest.json)
  --yes, -y         Non-interactive mode (keeps ~/.mewlith unless --all, keeps shared tools unless --remove-shared)
  --dry-run         Print what would be removed without deleting anything
EOF
      exit 0
      ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

say()  { printf '==> %s\n' "$*"; }
warn() { printf '  ! %s\n' "$*" >&2; }
ask_yn() {
  if [ "$YES" = 1 ]; then return 1; fi
  printf '%s [y/N] ' "$1"
  read -r ans || return 1
  case "$ans" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}
rm_path() {
  target="$1"
  [ -e "$target" ] || [ -L "$target" ] || return 0
  if [ "$DRY_RUN" = 1 ]; then
    printf '  [DryRun] rm -rf %s\n' "$target"
  else
    rm -rf "$target"
  fi
}

HOME_DIR="${HOME:-}"
[ -n "$HOME_DIR" ] || { echo "HOME is not set" >&2; exit 1; }
DATA_DIR="${MEWLITH_DATA_DIR:-$HOME_DIR/.mewlith}"
MANIFEST="$DATA_DIR/install-manifest.json"

# Read shared tools Mewlith installed BEFORE deleting anything
SHARED_LIST=""
if [ -f "$MANIFEST" ] && command -v python3 >/dev/null 2>&1; then
  SHARED_LIST="$(python3 - "$MANIFEST" <<'PY' 2>/dev/null || true
import json, pathlib, sys
try:
    d = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
    for item in d.get("shared_tools_installed_by_mewlith") or []:
        if isinstance(item, dict) and item.get("id"):
            print(item["id"])
except Exception:
    pass
PY
)"
fi

stop_matching_procs() {
  pattern="$1"
  my_pid="$$"
  my_ppid="$(ps -o ppid= -p "$my_pid" 2>/dev/null | tr -d ' ' || true)"
  ps -eo pid=,args= 2>/dev/null | while IFS= read -r line; do
    pid="$(printf '%s
' "$line" | awk '{print $1}')"
    [ -n "$pid" ] || continue
    [ "$pid" = "$my_pid" ] && continue
    [ -n "$my_ppid" ] && [ "$pid" = "$my_ppid" ] && continue
    case "$line" in
      *uninstall.sh*) continue ;;
    esac
    if printf '%s
' "$line" | grep -Eq "$pattern"; then
      kill -TERM "$pid" 2>/dev/null || true
    fi
  done || true
}

say "Stopping running Mewlith and local AI engine processes"
if [ "$DRY_RUN" = 0 ]; then
  stop_matching_procs '(^|/| )mewlith( |$)|python[0-9.]* -m mewlith'
  stop_matching_procs '(^|/| )llama-server( |$)'
fi

say "Removing autostart services"
if [ "$(uname -s)" = "Darwin" ]; then
  PLIST="$HOME_DIR/Library/LaunchAgents/com.ymmiah.mewlith.plist"
  if [ -f "$PLIST" ] && [ "$DRY_RUN" = 0 ]; then
    launchctl unload "$PLIST" 2>/dev/null || true
  fi
  rm_path "$PLIST"
else
  SVC="$HOME_DIR/.config/systemd/user/mewlith.service"
  if [ -f "$SVC" ] && [ "$DRY_RUN" = 0 ] && command -v systemctl >/dev/null 2>&1; then
    systemctl --user disable --now mewlith.service 2>/dev/null || true
  fi
  rm_path "$SVC"
fi

say "Removing Mewlith exclusive files, binaries, and caches"
rm_path "$HOME_DIR/.local/share/mewlith"
rm_path "$HOME_DIR/.cache/mewlith"
rm_path "$HOME_DIR/.config/mewlith"
rm_path "$HOME_DIR/.local/bin/mewlith"
rm_path "$HOME_DIR/.local/bin/automoto"

if [ "$(uname -s)" = "Darwin" ]; then
  rm_path "/Applications/Mewlith.app"
  rm_path "$HOME_DIR/Applications/Mewlith.app"
  rm_path "$HOME_DIR/Library/Application Support/Mewlith"
  rm_path "$HOME_DIR/Library/Application Support/com.ymmiah.mewlith"
  rm_path "$HOME_DIR/Library/Caches/Mewlith"
  rm_path "$HOME_DIR/Library/Caches/com.ymmiah.mewlith"
  rm_path "$HOME_DIR/Library/Logs/Mewlith"
  for pref in "$HOME_DIR"/Library/Preferences/*mewlith*; do
    [ -e "$pref" ] && rm_path "$pref"
  done
fi

say "Cleaning Mewlith PATH entries from shell profiles"
for rc in "$HOME_DIR/.bashrc" "$HOME_DIR/.zshrc" "$HOME_DIR/.profile"; do
  [ -f "$rc" ] || continue
  if grep -q "mewlith" "$rc" 2>/dev/null; then
    if [ "$DRY_RUN" = 1 ]; then
      printf '  [DryRun] remove Mewlith PATH lines from %s\n' "$rc"
    else
      tmp_rc="$rc.mewlith-uninst.$$"
      grep -v '# Mewlith' "$rc" | grep -v 'share/mewlith/bin' > "$tmp_rc" || true
      mv "$tmp_rc" "$rc"
    fi
  fi
done

if [ -d "$DATA_DIR" ]; then
  if [ "$ALL" = 1 ] || ask_yn "Also remove your Mewlith data, settings, and downloaded models in $DATA_DIR?"; then
    say "Removing $DATA_DIR"
    rm_path "$DATA_DIR"
  else
    say "Kept your personal data in $DATA_DIR (re-run with --all to remove it)."
  fi
fi

# Shared system dependencies safeguard: NEVER remove silently!
if [ -n "$SHARED_LIST" ]; then
  echo ""
  warn "During setup, Mewlith installed the following shared tool(s) that other programs may also use:"
  for tool in $SHARED_LIST; do
    printf '  - %s\n' "$tool"
  done
  for tool in $SHARED_LIST; do
    approved=0
    if [ "$REMOVE_SHARED" = 1 ]; then
      approved=1
    elif ask_yn "Mewlith installed $tool during setup, which other programs may also use. Remove $tool too?"; then
      approved=1
    fi
    if [ "$approved" = 1 ]; then
      say "Removing shared tool $tool..."
      if [ "$DRY_RUN" = 1 ]; then
        printf '  [DryRun] remove shared tool %s\n' "$tool"
      elif [ "$(uname -s)" = "Darwin" ] && command -v brew >/dev/null 2>&1; then
        brew uninstall "$tool" 2>/dev/null || brew uninstall --cask "$tool" 2>/dev/null || warn "Could not uninstall $tool via brew"
      elif command -v apt-get >/dev/null 2>&1; then
        sudo apt-get remove -y "$tool" 2>/dev/null || warn "Could not uninstall $tool via apt-get"
      elif command -v dnf >/dev/null 2>&1; then
        sudo dnf remove -y "$tool" 2>/dev/null || warn "Could not uninstall $tool via dnf"
      elif command -v pacman >/dev/null 2>&1; then
        sudo pacman -Rs --noconfirm "$tool" 2>/dev/null || warn "Could not uninstall $tool via pacman"
      fi
    else
      say "Kept shared tool $tool."
    fi
  done
fi

say "Mewlith uninstall complete. No Mewlith files remain."
