#!/bin/sh
# Linux: run this file (right-click > Run, or `sh "Mewlith Doctor.sh"`). It opens Mewlith Doctor, a simple page in your browser that
# checks Mewlith and fixes problems for you. It only listens on this computer (127.0.0.1) and changes nothing until you press Fix it.
cd "$(dirname "$0")" 2>/dev/null || cd "$HOME" || exit 1
BASE="https://raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/doctor"
if [ -f ./mewlith-doctor.sh ]; then
  sh ./mewlith-doctor.sh --ui
  rc=$?
else
  f=$(mktemp) || exit 1
  if curl -fsSL "$BASE/mewlith-doctor.sh" -o "$f" 2>/dev/null || wget -q -O "$f" "$BASE/mewlith-doctor.sh"; then
    sh "$f" --ui
    rc=$?
  else
    echo "Could not download Mewlith Doctor. Check your internet connection and try again."
    rc=1
  fi
  rm -f "$f"
fi
if [ "$rc" -ne 0 ] && [ -t 0 ]; then
  printf '\nPress Return to close. '
  read -r _
fi
exit "$rc"
