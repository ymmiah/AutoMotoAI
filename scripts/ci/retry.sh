#!/usr/bin/env bash
# Bounded exponential retry for flaky, network-bound CI commands
# (pip install, npm ci, cargo fetch, external downloads).
#
# Usage: bash scripts/ci/retry.sh [--attempts N] [--delay SECONDS] -- command [args...]
#
# Retries at most N times (default 3) with delays 5s, 10s, 20s ... capped at 60s.
# A real failure (bad lockfile, compile error) still fails the step after the last
# attempt, so genuine problems are never hidden. When every attempt fails, a marker
# is written for scripts/ci/diagnose.sh so the failure summary can classify it.
set -uo pipefail

attempts="${MEWLITH_RETRY_ATTEMPTS:-3}"
delay="${MEWLITH_RETRY_DELAY:-5}"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --attempts) attempts="$2"; shift 2 ;;
    --delay) delay="$2"; shift 2 ;;
    --) shift; break ;;
    *) break ;;
  esac
done

if [ "$#" -eq 0 ]; then
  echo "retry.sh: no command given" >&2
  exit 2
fi
case "$attempts" in ''|*[!0-9]*) echo "retry.sh: --attempts must be a number" >&2; exit 2 ;; esac
case "$delay" in ''|*[!0-9]*) echo "retry.sh: --delay must be a number" >&2; exit 2 ;; esac
[ "$attempts" -ge 1 ] || attempts=1
[ "$attempts" -le 5 ] || attempts=5   # hard upper bound

n=1
while :; do
  "$@"
  status=$?
  if [ "$status" -eq 0 ]; then
    [ "$n" -gt 1 ] && echo "retry.sh: succeeded on attempt ${n}/${attempts}"
    exit 0
  fi
  if [ "$n" -ge "$attempts" ]; then
    echo "::warning::retry.sh: '$*' failed ${attempts} time(s) (exit ${status}); giving up."
    marker_dir="${RUNNER_TEMP:-${TMPDIR:-/tmp}}"
    printf '%s\n' "$*" >> "${marker_dir}/mewlith-retry-exhausted.txt" 2>/dev/null || true
    exit "$status"
  fi
  echo "::warning::retry.sh: attempt ${n}/${attempts} of '$*' failed (exit ${status}); retrying in ${delay}s"
  sleep "$delay"
  delay=$((delay * 2))
  [ "$delay" -le 60 ] || delay=60
  n=$((n + 1))
done
