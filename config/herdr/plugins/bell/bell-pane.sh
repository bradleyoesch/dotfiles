#!/bin/sh
# The bell plugin's toggle action, bound to prefix+shift+b (see config.toml), and
# run as `bell-pane.sh PANE` from a shell. Toggles a bell for one pane: while
# it's on, Submarine (the ping-me skill's sound) plays each time the pane's agent
# finishes a turn or needs input, the agent's sidebar row shows a bell, and so
# does the workspace's row while any of its panes has the bell on. The bell is
# grey, and turns yellow when it rings, until the user switches to its
# workspace in the terminal app or rang_seconds pass. It stays quiet, and grey,
# while the user is already watching: the terminal app (iTerm by default) is the
# front app and the pane's workspace is focused, in any of its tabs or panes.
# With --ring, it rings once, like a bell that's on, without turning the bell on.
# ring-blocked.sh runs that whenever an agent blocks. A pane whose
# bell is on rings through its own loop instead, so --ring skips it.
# herdr's own [ui.sound] is off, since it can't be turned on for a single pane
# or mid-session.
# Settings come from the plugin's config.toml (see README.md),
# then the defaults below. HERDR_BELL_CMD and HERDR_BELL_TERMINAL override the
# file's command and terminal, e.g. for testing.
set -eu
herdr="${HERDR_BIN_PATH:-herdr}"
ring_once=
if [ "${1:-}" = --ring ]; then
  ring_once=1
  shift
fi
# As a plugin action, herdr sets HERDR_PANE_ID to the focused pane.
pane="${1:-${HERDR_PANE_ID:?no pane}}"

# setting KEY DEFAULT: the value of a top-level `key = "value"` or `key = 600`
# line in the config file, or DEFAULT when it is missing or empty.
config="${HERDR_BELL_CONFIG:-${HERDR_PLUGIN_CONFIG_DIR:-$HOME/.config/herdr/plugins/config/bell}/config.toml}"
setting() {
  v=
  if [ -f "$config" ]; then
    v=$(sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" "$config" | head -n 1)
    case "$v" in
      \"*) v=${v#\"}; v=${v%%\"*} ;;
      *) v=${v%%[[:space:]#]*} ;;
    esac
  fi
  printf '%s' "${v:-$2}"
}

bell="${HERDR_BELL_CMD:-$(setting command afplay)}"
sound=$(setting sound /System/Library/Sounds/Submarine.aiff)
case "$sound" in "~/"*) sound="$HOME/${sound#\~/}" ;; esac
icon=$(setting icon ♪)
rang_seconds=$(setting rang_seconds 600)
case "$rang_seconds" in *[!0-9]* | "") rang_seconds=600 ;; esac
terminal_app="${HERDR_BELL_TERMINAL:-$(setting terminal com.googlecode.iterm2)}"
state_dir="${TMPDIR:-/tmp}/herdr-bell"
pidfile="$state_dir/$(printf '%s' "$pane" | tr ':' '_').pid"
# Holds the PID of the latest --ring for the pane. It isn't a .pid file, so
# refresh_workspace doesn't take it for a bell that's on.
ringfile="$state_dir/$(printf '%s' "$pane" | tr ':' '_').ring"
mkdir -p "$state_dir"

# The sidebar shows the token through "$bell" in [ui.sidebar.agents] and
# [ui.sidebar.spaces] rows. herdr's parser wants the ID before the options.
show_bell() { "$herdr" pane report-metadata "$pane" --source bell --token "bell=$icon" >/dev/null; }
hide_bell() { "$herdr" pane report-metadata "$pane" --source bell --clear-token bell >/dev/null 2>&1 || true; }

# After a ring, the yellow $rang token replaces the grey $bell one. It has its
# own source, so that its TTL, a backstop in case this script dies, expires only
# the yellow bell.
show_rang() {
  hide_bell
  "$herdr" workspace report-metadata "$workspace" --source bell --clear-token bell >/dev/null 2>&1 || true
  ttl=$((rang_seconds * 1000))
  "$herdr" pane report-metadata "$pane" --source bell-rang --token "rang=$icon" --ttl-ms "$ttl" >/dev/null 2>&1 || true
  "$herdr" workspace report-metadata "$workspace" --source bell-rang --token "rang=$icon" --ttl-ms "$ttl" >/dev/null 2>&1 || true
}
hide_rang() {
  "$herdr" pane report-metadata "$pane" --source bell-rang --clear-token rang >/dev/null 2>&1 || true
  "$herdr" workspace report-metadata "$workspace" --source bell-rang --clear-token rang >/dev/null 2>&1 || true
}

bell_on() { [ -f "$pidfile" ] && kill -0 "$(cat "$pidfile")" 2>/dev/null; }

workspace_focused() { "$herdr" workspace get "$workspace" 2>/dev/null | grep -q '"focused":true'; }

# lsappinfo needs no Accessibility or Automation permission, unlike osascript.
terminal_front() { lsappinfo info -only bundleid "$(lsappinfo front)" 2>/dev/null | grep -q "\"$terminal_app\""; }

# The user can see the pane's workspace: herdr shows it, and its terminal app is
# in front of Chrome, editors, and the like.
user_watching() { terminal_front && workspace_focused; }

# Turns the bell grey again, or hides it when it's off, once the user is
# watching its workspace, or after rang_seconds.
fade_rang() {
  i=0
  while [ "$i" -lt "$rang_seconds" ] && ! user_watching; do
    sleep 1
    i=$((i + 1))
  done
  hide_rang
  if bell_on; then show_bell; fi
  refresh_workspace "$workspace"
}

workspace_of() {
  "$herdr" pane get "$1" 2>/dev/null | sed -n 's/.*"workspace_id":"\([^"]*\)".*/\1/p'
}

# Shows the workspace's bell while any pane in it has a live bell loop. The
# pane ID is in each pidfile's name, with ':' written as '_'.
refresh_workspace() {
  ws="$1"
  [ -n "$ws" ] || return 0
  for f in "$state_dir"/*.pid; do
    [ -f "$f" ] && kill -0 "$(cat "$f")" 2>/dev/null || continue
    other=$(basename "$f" .pid | tr '_' ':')
    if [ "$(workspace_of "$other")" = "$ws" ]; then
      "$herdr" workspace report-metadata "$ws" --source bell --token "bell=$icon" >/dev/null 2>&1 || true
      return 0
    fi
  done
  "$herdr" workspace report-metadata "$ws" --source bell --clear-token bell >/dev/null 2>&1 || true
}

workspace=$(workspace_of "$pane")

# Ring once and fade, unless the pane's bell is on and rings by itself. A newer
# ring for the pane stops the older one, so that it can't turn the bell off
# early. The older one exits 0 then, so herdr's plugin log doesn't call it failed.
if [ -n "$ring_once" ]; then
  bell_on && exit 0
  [ -n "$workspace" ] || exit 0
  user_watching && exit 0
  trap 'exit 0' TERM
  [ -f "$ringfile" ] && kill "$(cat "$ringfile")" 2>/dev/null || true
  echo $$ > "$ringfile"
  show_rang
  $bell "$sound" </dev/null >/dev/null 2>&1 &
  fade_rang
  [ "$(cat "$ringfile" 2>/dev/null)" != $$ ] || rm -f "$ringfile"
  exit 0
fi

# Already watching this pane: stop.
if bell_on; then
  pid=$(cat "$pidfile")
  pkill -P "$pid" 2>/dev/null || true
  kill "$pid" 2>/dev/null || true
  rm -f "$pidfile"
  hide_bell
  hide_rang
  refresh_workspace "$workspace"
  exit 0
fi

# Not an agent pane: nothing to watch.
"$herdr" agent get "$pane" >/dev/null 2>&1 || exit 0

# Wait for a turn to start, then for it to end or block, then ring. Ends when
# the agent or pane goes away, because agent wait then fails. The workspace is
# looked up before then, since a closed pane has none.
(
  trap 'rm -f "$pidfile"; hide_bell; hide_rang; refresh_workspace "$workspace"' EXIT
  fade_pid=
  while :; do
    "$herdr" agent wait "$pane" --until working
    "$herdr" agent wait "$pane" --until idle --until done --until blocked
    user_watching && continue
    show_rang
    # A new ring restarts the timer, so an older one can't turn the bell grey early.
    [ -z "$fade_pid" ] || kill "$fade_pid" 2>/dev/null || true
    fade_rang &
    fade_pid=$!
    $bell "$sound"
  done
) </dev/null >/dev/null 2>&1 &
echo $! > "$pidfile"
show_bell
refresh_workspace "$workspace"
