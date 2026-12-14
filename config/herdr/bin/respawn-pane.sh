#!/bin/sh
# Bound to prefix+shift+s (see config.toml). Ports this tmux binding:
#   bind N respawn-pane -k -c "#{pane_current_path}" "$SHELL -l"
# herdr has no respawn, so this opens a fresh shell pane in the same folder and
# closes the old one. The new pane takes the old one's place in the layout.
set -eu
herdr="${HERDR_BIN_PATH:-herdr}"
pane="${1:-${HERDR_ACTIVE_PANE_ID:?no active pane}}"
info=$("$herdr" pane get "$pane")
cwd=$(printf '%s' "$info" | jq -r '.result.pane.foreground_cwd // .result.pane.cwd // empty')
"$herdr" pane split "$pane" --direction down --focus --cwd "${cwd:-$HOME}" >/dev/null
"$herdr" pane close "$pane" >/dev/null
