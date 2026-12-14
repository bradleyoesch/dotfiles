#!/bin/sh
# Bound to prefix+{ and prefix+} (see config.toml). Ports tmux's swap-pane -U
# and -D: swaps the current pane with the previous or next pane in the tab,
# wrapping around, and focus moves with it. herdr's own swap keys
# (prefix+shift+h/j/k/l) go by direction instead.
# Usage: swap-pane.sh previous|next [pane_id]
set -eu
herdr="${HERDR_BIN_PATH:-herdr}"
direction="${1:?usage: swap-pane.sh previous|next [pane_id]}"
pane="${2:-${HERDR_ACTIVE_PANE_ID:?no active pane}}"

# herdr lists a tab's panes in layout order, like tmux's pane numbers.
panes=$("$herdr" pane layout --pane "$pane" | jq -r '.result.layout.panes[].pane_id')
count=$(printf '%s\n' "$panes" | wc -l | tr -d ' ')
[ "$count" -gt 1 ] || exit 0
index=$(printf '%s\n' "$panes" | grep -nxF "$pane" | cut -d: -f1)

case "$direction" in
  previous) target=$(( (index + count - 2) % count + 1 )) ;;
  next)     target=$(( index % count + 1 )) ;;
  *)        echo "usage: swap-pane.sh previous|next [pane_id]" >&2; exit 2 ;;
esac

"$herdr" pane swap --source-pane "$pane" --target-pane "$(printf '%s\n' "$panes" | sed -n "${target}p")" >/dev/null
