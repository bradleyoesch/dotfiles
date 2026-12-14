#!/bin/sh
# Bound to prefix+shift+b (see config.toml). Toggles a bell for one pane: while
# it's on, Submarine (the ping-me skill's sound) plays each time the pane's agent
# finishes a turn or needs input, and the agent's sidebar row shows a bell.
# herdr's own [ui.sound] is off, since it can't be turned on for a single pane
# or mid-session.
# HERDR_BELL_CMD replaces afplay, e.g. for testing.
set -eu
herdr="${HERDR_BIN_PATH:-herdr}"
pane="${1:-${HERDR_ACTIVE_PANE_ID:?no active pane}}"
bell="${HERDR_BELL_CMD:-afplay}"
sound=/System/Library/Sounds/Submarine.aiff
state_dir="${TMPDIR:-/tmp}/herdr-bell"
pidfile="$state_dir/$(printf '%s' "$pane" | tr ':' '_').pid"
mkdir -p "$state_dir"

# The sidebar shows the token through "$bell" in [ui.sidebar.agents] rows.
# herdr's parser wants the pane ID before the options.
show_bell() { "$herdr" pane report-metadata "$pane" --source bell --token bell=🔔 >/dev/null; }
hide_bell() { "$herdr" pane report-metadata "$pane" --source bell --clear-token bell >/dev/null 2>&1 || true; }

# Already watching this pane: stop.
if [ -f "$pidfile" ] && kill -0 "$(cat "$pidfile")" 2>/dev/null; then
  pid=$(cat "$pidfile")
  pkill -P "$pid" 2>/dev/null || true
  kill "$pid" 2>/dev/null || true
  rm -f "$pidfile"
  hide_bell
  exit 0
fi

# Not an agent pane: nothing to watch.
"$herdr" agent get "$pane" >/dev/null 2>&1 || exit 0

# Wait for a turn to start, then for it to end or block, then ring. Ends when
# the agent or pane goes away, because agent wait then fails.
(
  trap 'rm -f "$pidfile"; hide_bell' EXIT
  while :; do
    "$herdr" agent wait "$pane" --until working
    "$herdr" agent wait "$pane" --until idle --until done --until blocked
    $bell "$sound"
  done
) </dev/null >/dev/null 2>&1 &
echo $! > "$pidfile"
show_bell
