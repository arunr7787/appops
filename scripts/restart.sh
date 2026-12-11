#!/bin/sh
set -e
LABEL=com.arunr.appops-app
PLIST="$HOME/Library/LaunchAgents/${LABEL}.plist"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DOMAIN="gui/$(id -u)"
[ -f "$PLIST" ] || { echo "missing $PLIST" >&2; exit 1; }
(cd "$ROOT" && python3 evals.py >/dev/null) || { echo "not restarting: run python3 evals.py" >&2; exit 1; }
launchctl print "${DOMAIN}/${LABEL}" >/dev/null 2>&1 || launchctl bootstrap "$DOMAIN" "$PLIST"
launchctl kickstart -k "${DOMAIN}/${LABEL}"
i=0
while [ "$i" -lt 40 ]; do
  curl -sf --max-time 1 http://127.0.0.1:8810/health >/dev/null && break
  i=$((i + 1)); sleep 0.25
done
curl -sf --max-time 2 http://127.0.0.1:8810/health >/dev/null || { echo "not healthy" >&2; tail -30 /tmp/appops-app.err >&2; exit 1; }
cd "$ROOT" && python3 tests/smoke_test.py --live-only
echo "http://bots:8810"
