#!/usr/bin/env bash
# Put a built Magpie.app in place (default /Applications/Magpie.app) and optionally open it.
#   install-app.sh [--from build/Magpie.app] [--to /Applications/Magpie.app] [--wait-pid PID] [--open]
# --wait-pid waits (up to 30 s) for that process to exit first: "Rebuild & Restart" passes
# the running app's pid, so the bundle is never replaced under a live app.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
from="$repo/build/Magpie.app"
to="/Applications/Magpie.app"
wait_pid=""
open_after=0

while [ $# -gt 0 ]; do
  case "$1" in
    --from) from="$2"; shift 2 ;;
    --to) to="$2"; shift 2 ;;
    --wait-pid) wait_pid="$2"; shift 2 ;;
    --open) open_after=1; shift ;;
    *) echo "install-app.sh: unknown argument $1" >&2; exit 2 ;;
  esac
done

[ -d "$from/Contents/MacOS" ] || { echo "install-app.sh: no built app at $from" >&2; exit 1; }
case "$to" in
  *.app) ;;
  *) echo "install-app.sh: destination must end in .app: $to" >&2; exit 2 ;;
esac

if [ -n "$wait_pid" ]; then
  for _ in $(seq 1 150); do
    kill -0 "$wait_pid" 2>/dev/null || break
    sleep 0.2
  done
  if kill -0 "$wait_pid" 2>/dev/null; then
    echo "install-app.sh: process $wait_pid did not exit; not replacing $to" >&2
    exit 1
  fi
fi

src_real="$(cd "$from" && pwd -P)"
dst_real=""
[ -d "$to" ] && dst_real="$(cd "$to" && pwd -P)"
if [ "$src_real" != "$dst_real" ]; then
  staging="$to.installing"
  rm -rf "$staging"
  ditto "$from" "$staging"
  rm -rf "$to"
  mv "$staging" "$to"
  echo "installed $to"
fi

if [ "$open_after" = 1 ]; then
  open "$to"
fi
