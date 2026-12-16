#!/usr/bin/env bash
# Hook entry point for autopilot: `hook.sh session-start|prompt|stop`.
#
# Finds a working Python and starts the finder, `scripts/find_cli.py run hook <event>`. The finder
# looks for the installed `autopilot` command, checks its version against `scripts/cli-versions.json`
# and runs `autopilot hook <event>` with the hook input from stdin. The shell never sees a path of
# the CLI. The hook prints nothing unless a run in this repository needs a chat (a live run that no
# chat is watching, a lost run that needs a resume, or a finished run whose end was not reported),
# or the account of the chat changed and its runs must follow. Fails open: no working Python, no
# finder, no CLI or a CLI outside the accepted range -> nothing happens, and the exit code is 0.
set -uo pipefail

py=""
for c in python3 python py; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c "import sys" >/dev/null 2>&1; then
    py=$c
    break
  fi
done
[ -n "$py" ] || exit 0

root=${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT:-"$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"}}
finder="$root/scripts/find_cli.py"
[ -f "$finder" ] || exit 0

"$py" "$finder" run hook "${1:-prompt}" 2>/dev/null || true
exit 0
