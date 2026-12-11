#!/bin/sh
# Mewlith Doctor for macOS and Linux: a read-only health, system and security check.
#
#   sh mewlith-doctor.sh [--json FILE] [--no-network] [--check-updates] [--deep] [--only A,B] [--quiet] [--no-color]
#                        [--port N] [--data-dir DIR] [--package-dir DIR] [--help]
#
# It changes nothing, needs no admin rights, uploads nothing and never prints keys. The checks live in
# mewlith_doctor.py (standard library only, Python 3.8+). This wrapper finds a Python, fetches that file from the
# public repository if it is not next to this script, and runs it. With no Python at all it runs a short
# built-in subset so you still get an answer.
set -u

RAW_BASE="${MEWLITH_DOCTOR_BASE:-https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/doctor}"

usage() {
  cat <<'EOF'
Mewlith Doctor (macOS / Linux) - read-only health, system and security check

  sh mewlith-doctor.sh [options]

  --json FILE        also write a redacted JSON report (safe to share)
  --no-network       do not contact any server
  --check-updates    also ask the operating system about pending updates (contacts the OS update service)
  --deep             hash every engine file (slower)
  --only A,B         run only some groups, for example Security,Hardware
  --quiet            show only warnings and failures
  --no-color         plain text
  --port N           Mewlith server port (default 8765)
  --data-dir DIR     Mewlith data folder (default ~/.mewlith)
  --package-dir DIR  a Mewlith source or install folder to inspect
EOF
}

for a in "$@"; do
  case "$a" in -h|--help) usage; exit 0 ;; esac
done

here=$(cd "$(dirname "$0")" 2>/dev/null && pwd) || here=""

# ---- find a Python 3.8+ -------------------------------------------------------------------------------------------
find_python() {
  for cand in "${MEWLITH_PYTHON:-}" python3 python \
    "${XDG_DATA_HOME:-$HOME/.local/share}/mewlith/venv/bin/python" \
    "$HOME/Library/Application Support/mewlith/venv/bin/python" \
    "$HOME/.mewlith/venv/bin/python"; do
    [ -n "$cand" ] || continue
    if command -v "$cand" >/dev/null 2>&1; then p=$(command -v "$cand"); else p=$cand; fi
    [ -x "$p" ] || continue
    if "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
      printf '%s\n' "$p"
      return 0
    fi
  done
  return 1
}

fetch() { # fetch URL DEST
  if command -v curl >/dev/null 2>&1; then curl -fsSL --max-time 30 -o "$2" "$1"
  elif command -v wget >/dev/null 2>&1; then wget -q -T 30 -O "$2" "$1"
  else return 1; fi
}

PY=$(find_python) || PY=""
if [ -n "$PY" ]; then
  script="$here/mewlith_doctor.py"
  tmpdir=""
  if [ ! -f "$script" ]; then
    tmpdir=$(mktemp -d 2>/dev/null || mktemp -d -t mewlith-doctor) || tmpdir=""
    if [ -n "$tmpdir" ] && fetch "$RAW_BASE/mewlith_doctor.py" "$tmpdir/mewlith_doctor.py"; then
      script="$tmpdir/mewlith_doctor.py"
    else
      script=""
    fi
  fi
  if [ -n "$script" ]; then
    "$PY" "$script" "$@"
    rc=$?
    [ -n "$tmpdir" ] && rm -rf "$tmpdir"
    exit $rc
  fi
  [ -n "$tmpdir" ] && rm -rf "$tmpdir"
  echo "Could not download mewlith_doctor.py from $RAW_BASE (offline?). Running the short built-in check instead." >&2
else
  echo "No Python 3.8+ found. Running the short built-in check (install Python 3 for the full Doctor)." >&2
fi

case " $* " in
  *" --ui "*)
    echo "The simple Doctor page needs Python 3.8 or newer, and none was found." >&2
    echo "Install Python from https://www.python.org/downloads/ (or: brew install python  /  sudo apt install python3), then open Mewlith Doctor again." >&2
    exit 2 ;;
esac

# ---- reduced fallback: a few checks in plain sh --------------------------------------------------------------------
PORT=8765
DATA="${MEWLITH_DATA_DIR:-${AUTOMOTO_DATA_DIR:-$HOME/.mewlith}}"
JSON=""
while [ $# -gt 0 ]; do
  case "$1" in
    --port) PORT="${2:-8765}"; shift ;;
    --data-dir) DATA="${2:-$DATA}"; shift ;;
    --json) JSON="${2:-}"; shift ;;
  esac
  shift
done

pass=0; warn=0; fail=0
rows=""
clean() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g' | tr -d '\n\r\t'; }
row() { # status title detail fix
  case "$1" in PASS) pass=$((pass + 1)) ;; WARN) warn=$((warn + 1)) ;; FAIL) fail=$((fail + 1)) ;; esac
  printf '%-5s %s\n       %s\n' "$1" "$2" "$3"
  [ -n "${4:-}" ] && printf '       Fix: %s\n' "$4"
  rows="$rows{\"status\":\"$1\",\"title\":\"$(clean "$2")\",\"detail\":\"$(clean "$3")\",\"fix\":\"$(clean "${4:-}")\"},"
}
redact_home() { sed "s|$HOME|~|g"; }

printf 'Mewlith Doctor (short mode, no Python)  -  read-only\n%s\n\n' "$(uname -srm)"

if [ -d "$DATA" ]; then row PASS "Data folder" "$(printf '%s' "$DATA" | redact_home) exists."
else row INFO "Data folder" "$(printf '%s' "$DATA" | redact_home) does not exist yet. It is created the first time Mewlith runs."; fi

# loopback only, so these are not network checks
if command -v curl >/dev/null 2>&1; then
  h=$(curl -fsS --max-time 4 --noproxy '*' "http://127.0.0.1:$PORT/api/health" 2>/dev/null || true)
  case "$h" in
    *'"ok":true'*|*'"ok": true'*) row PASS "Mewlith server on port $PORT" "Health endpoint answered." ;;
    *) row WARN "Mewlith server on port $PORT" "Nothing answered on 127.0.0.1:$PORT." "Open Mewlith, then run this check again." ;;
  esac
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 4 --noproxy '*' "http://127.0.0.1:$PORT/api/status" 2>/dev/null || true)
  case "$code" in
    401|403) row PASS "Local API refuses requests without sign-in" "/api/status answered HTTP $code." ;;
    200) row FAIL "[CRITICAL] Local API answers without sign-in" "/api/status answered HTTP 200 with no token." "Update Mewlith to the latest release and restart it." ;;
  esac
fi

for t in ffmpeg ffprobe; do
  if command -v "$t" >/dev/null 2>&1; then row PASS "$t" "$("$t" -version 2>/dev/null | head -n 1 | cut -c1-60)"
  else row WARN "$t" "Not found on PATH." "Install FFmpeg: brew install ffmpeg (macOS) or sudo apt install ffmpeg (Linux)."; fi
done

free_kb=$(df -Pk "$HOME" 2>/dev/null | awk 'NR==2 {print $4}')
if [ -n "${free_kb:-}" ]; then
  gb=$((free_kb / 1048576))
  if [ "$gb" -ge 10 ]; then row PASS "Free disk space" "$gb GB free."; else row WARN "Free disk space" "Only $gb GB free." "Free some space; AI models need several GB."; fi
fi

for f in "$DATA/.env" "$DATA/mcp.json"; do
  [ -f "$f" ] || continue
  # shellcheck disable=SC2012  # the file name is fixed and safe; ls prints the mode string portably
  mode=$(ls -ld "$f" | cut -c1-10)
  [ -n "$mode" ] || continue
  case "$mode" in
    ?rw-------|?r--------) row PASS "Key file $(basename "$f") is private" "Mode $mode." ;;
    *) row FAIL "[HIGH] Key file $(basename "$f") is readable by others" "Mode $mode." "chmod 600 \"$f\"" ;;
  esac
done

if command -v lsof >/dev/null 2>&1; then
  if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN 2>/dev/null | grep -Eq '(\*|0\.0\.0\.0):'"$PORT"; then
    row FAIL "[HIGH] Mewlith server is open to the network" "Port $PORT listens on all interfaces." "Restart Mewlith without --host 0.0.0.0 so it listens on 127.0.0.1 only."
  fi
fi

total=$((pass + warn + fail))
[ "$total" -gt 0 ] || total=1
score=$(( (pass * 100 + warn * 50) / total ))
printf '\nHealth score: %s/100   PASS %s   WARN %s   FAIL %s   (short mode: install Python 3 for the full Doctor)\n' "$score" "$pass" "$warn" "$fail"
printf 'Nothing was changed, nothing was uploaded, and keys were never printed.\n'

if [ -n "$JSON" ]; then
  printf '{"tool":"mewlith-doctor","mode":"short","summary":{"score":%s,"pass":%s,"warn":%s,"fail":%s},"checks":[%s]}\n' \
    "$score" "$pass" "$warn" "$fail" "${rows%,}" >"$JSON" && printf 'Report saved to %s\n' "$JSON"
fi
[ "$fail" -eq 0 ]
