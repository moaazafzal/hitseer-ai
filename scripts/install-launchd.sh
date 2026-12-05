#!/bin/bash
# Run the Aqua Scout worker and web server as macOS LaunchAgents: start at login, restart after a crash.
#
#   scripts/install-launchd.sh install     write + load both agents (stops nothing else; stop manual runs first)
#   scripts/install-launchd.sh uninstall   unload + remove both agents
#   scripts/install-launchd.sh restart     restart both (after code or .env changes)
#   scripts/install-launchd.sh status      show state + last log lines
#
# macOS privacy (TCC) blocks processes that launchd starts directly from reading ~/Desktop. When `uv` is
# installed (it already has Desktop access on this Mac) the agents start through it; otherwise they start the
# venv Python directly and you may need to give that Python "Files and Folders > Desktop" access.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
UV="${SCOUT_UV:-$(command -v uv 2>/dev/null || echo "$HOME/.local/bin/uv")}"
AGENTS="$HOME/Library/LaunchAgents"
LOGS="$ROOT/data/logs"
DOMAIN="gui/$(id -u)"
NAMES=(worker server)

label() { echo "com.aquascout.$1"; }
plist() { echo "$AGENTS/$(label "$1").plist"; }

write_plist() {
  local name="$1" args
  if [ -x "$UV" ]; then
    args="        <string>$UV</string>
        <string>run</string>
        <string>--no-project</string>
        <string>python</string>
        <string>-c</string>
        <string>import subprocess, sys; sys.exit(subprocess.run([\"$PY\", \"-m\", \"scout\", \"$name\"], cwd=\"$ROOT\").returncode)</string>"
  else
    args="        <string>$PY</string>
        <string>-m</string>
        <string>scout</string>
        <string>$name</string>"
  fi
  cat > "$(plist "$name")" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$(label "$name")</string>
    <key>ProgramArguments</key>
    <array>
$args
    </array>
    <key>WorkingDirectory</key>
    <string>$ROOT</string>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$HOME/.local/bin</string>
        <key>PYTHONUNBUFFERED</key>
        <string>1</string>
    </dict>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>ThrottleInterval</key>
    <integer>30</integer>
    <key>StandardOutPath</key>
    <string>$LOGS/$name.launchd.log</string>
    <key>StandardErrorPath</key>
    <string>$LOGS/$name.launchd.log</string>
</dict>
</plist>
EOF
  plutil -lint "$(plist "$name")" >/dev/null
}

case "${1:-status}" in
  install)
    [ -x "$PY" ] || { echo "no venv at $PY: run python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'" >&2; exit 1; }
    mkdir -p "$AGENTS" "$LOGS"
    for n in "${NAMES[@]}"; do
      launchctl bootout "$DOMAIN/$(label "$n")" 2>/dev/null || true
      write_plist "$n"
      launchctl bootstrap "$DOMAIN" "$(plist "$n")"
      echo "loaded $(label "$n")"
    done
    ;;
  uninstall)
    for n in "${NAMES[@]}"; do
      launchctl bootout "$DOMAIN/$(label "$n")" 2>/dev/null || true
      rm -f "$(plist "$n")"
      echo "removed $(label "$n")"
    done
    ;;
  restart)
    for n in "${NAMES[@]}"; do
      launchctl kickstart -k "$DOMAIN/$(label "$n")" && echo "restarted $(label "$n")"
    done
    ;;
  status)
    for n in "${NAMES[@]}"; do
      echo "== $(label "$n")"
      launchctl print "$DOMAIN/$(label "$n")" 2>/dev/null | grep -E "^\s+(state|pid|last exit code) =" || echo "   not loaded"
      tail -n 3 "$LOGS/$n.launchd.log" 2>/dev/null | sed 's/^/   /' || true
    done
    ;;
  *)
    echo "usage: $0 install|uninstall|restart|status" >&2
    exit 2
    ;;
esac
