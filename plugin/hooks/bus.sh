#!/usr/bin/env bash
# PostToolUse hook of the team chat: `bus.sh`, after each tool call.
#
# Only an agent of an autopilot run has `AUTOPILOT_BUS_DIR`: each other chat exits at once, before
# the hook looks for a Python. Else it finds a working Python and starts `scripts/bus_hook.py`, which
# shows a new team chat message from that folder. The hook calls no CLI. Fails open: no working
# Python or a problem of the script -> nothing happens, and the exit code is 0.
set -uo pipefail

[ -n "${AUTOPILOT_BUS_DIR:-}" ] || exit 0

py=""
for c in python3 python py; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c "import sys" >/dev/null 2>&1; then
    py=$c
    break
  fi
done
[ -n "$py" ] || exit 0

root=${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT:-"$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"}}
script="$root/scripts/bus_hook.py"
[ -f "$script" ] || exit 0

"$py" "$script" 2>/dev/null || true
exit 0
