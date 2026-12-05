#!/bin/bash
# Remote access: a Cloudflare quick tunnel to the local server, announced on the Firebase launcher page.
# See Docs/REMOTE_ACCESS.md.
#
#   scripts/remote.sh start     start cloudflared in the background (quick tunnel: no Cloudflare account needed)
#   scripts/remote.sh stop      stop it
#   scripts/remote.sh restart   stop + start (the address changes; the worker republishes it within 2 minutes)
#   scripts/remote.sh status    tunnel address, last published address and launcher URL
#   scripts/remote.sh publish   publish the current address now (the worker's remote_publish job does it every 2 min)
#   scripts/remote.sh page      deploy the launcher page itself (first setup, or after changing deploy/firebase)
#   scripts/remote.sh run       run cloudflared in the foreground (what the LaunchAgent runs)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
LOGS="$ROOT/data/logs"
PIDFILE="$ROOT/data/tunnel.pid"
CLOUDFLARED="${SCOUT_CLOUDFLARED:-$(command -v cloudflared 2>/dev/null || echo /opt/homebrew/bin/cloudflared)}"

# Read the settings through scout/config.py so .env applies the same way as for the worker and the server.
read -r METRICS HOST PORT < <(cd "$ROOT" && "$PY" -c \
  "from scout import config; print(config.TUNNEL_METRICS, config.HOST, config.PORT)")

running_pid() {
  [ -f "$PIDFILE" ] || return 1
  local pid; pid="$(cat "$PIDFILE")"
  kill -0 "$pid" 2>/dev/null && ps -p "$pid" -o command= | grep -q cloudflared && echo "$pid"
}

tunnel_args() {
  echo tunnel --no-autoupdate --metrics "$METRICS" --url "http://$HOST:$PORT"
}

case "${1:-status}" in
  run)
    [ -x "$CLOUDFLARED" ] || { echo "cloudflared not found: brew install cloudflared" >&2; exit 1; }
    # shellcheck disable=SC2046
    exec "$CLOUDFLARED" $(tunnel_args)
    ;;
  start)
    [ -x "$CLOUDFLARED" ] || { echo "cloudflared not found: brew install cloudflared" >&2; exit 1; }
    if pid="$(running_pid)"; then echo "tunnel already running (pid $pid)"; exit 0; fi
    mkdir -p "$LOGS"
    # shellcheck disable=SC2046
    nohup "$CLOUDFLARED" $(tunnel_args) >>"$LOGS/tunnel.log" 2>&1 &
    echo $! >"$PIDFILE"
    for _ in $(seq 1 30); do
      host="$(curl -fsS "http://$METRICS/quicktunnel" 2>/dev/null | "$PY" -c 'import json,sys; print(json.load(sys.stdin).get("hostname",""))' 2>/dev/null || true)"
      [ -n "$host" ] && { echo "tunnel up: https://$host (pid $(cat "$PIDFILE"))"; exit 0; }
      sleep 1
    done
    echo "cloudflared started (pid $(cat "$PIDFILE")) but has no address yet; see $LOGS/tunnel.log" >&2
    ;;
  stop)
    if pid="$(running_pid)"; then kill "$pid" && echo "stopped tunnel (pid $pid)"; else echo "tunnel not running"; fi
    rm -f "$PIDFILE"
    ;;
  restart)
    "$0" stop
    "$0" start
    ;;
  status)
    if pid="$(running_pid)"; then echo "tunnel: running (pid $pid)"; else echo "tunnel: not started by this script (the LaunchAgent may run it)"; fi
    cd "$ROOT" && "$PY" -c '
from scout import config, remote
host = remote.tunnel_hostname()
print("tunnel address:   ", f"https://{host}" if host else "none (cloudflared does not answer on " + config.TUNNEL_METRICS + ")")
last = remote.last_published()
print("published address:", last.get("url") or "none", "(" + str(last.get("published_at")) + ")" if last else "")
print("launcher:         ", f"https://{config.FIREBASE_PROJECT}.web.app" if config.FIREBASE_PROJECT else "SCOUT_FIREBASE_PROJECT not set")
print("remote access:    ", "on" if config.REMOTE_ENABLED else "off (SCOUT_REMOTE_ENABLED=false)")
'
    ;;
  publish)
    cd "$ROOT" && "$PY" -c 'import json; from scout import remote; print(json.dumps(remote.publish(force=True), indent=2))'
    ;;
  page)
    cd "$ROOT" && "$PY" -c 'import json; from scout import remote; print(json.dumps(remote.deploy_page(), indent=2))'
    ;;
  *)
    echo "usage: $0 start|stop|restart|status|publish|page|run" >&2
    exit 2
    ;;
esac
