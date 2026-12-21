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
# --on and --off turn the bell on or off whatever its state, for scripts that
# must not toggle it the wrong way.
# herdr's own [ui.sound] is off, since it can't be turned on for a single pane
# or mid-session.
# Settings come from the plugin's config.toml (see README.md),
# then the defaults below. HERDR_BELL_CMD and HERDR_BELL_TERMINAL override the
# file's command and terminal, e.g. for testing.
set -eu
herdr="${HERDR_BIN_PATH:-herdr}"

usage() {
  cat <<'USAGE'
Usage: bell-pane.sh [--on | --off | --ring] [PANE]
Toggles the bell for PANE, or for $HERDR_PANE_ID when PANE is left out.
  --on    turn the bell on, or leave it on
  --off   turn the bell off, or leave it off
  --ring  ring once without turning the bell on
USAGE
}

mode=toggle
case "${1:-}" in
  --ring) mode=ring; shift ;;
  --on) mode=on; shift ;;
  --off) mode=off; shift ;;
  -h | --help) usage; exit 0 ;;
  -*) echo "bell-pane.sh: unknown option: $1" >&2; usage >&2; exit 2 ;;
esac
[ "$#" -le 1 ] || { usage >&2; exit 2; }
# As a plugin action, herdr sets HERDR_PANE_ID to the focused pane.
pane="${1:-${HERDR_PANE_ID:-}}"
if [ -z "$pane" ]; then
  echo "bell-pane.sh: no pane: pass a pane ID or set HERDR_PANE_ID" >&2
  exit 2
fi
# The pane ID becomes part of a file name below, so it must not hold a '/'.
case "$pane" in
  *[!A-Za-z0-9:_.-]* | .*)
    echo "bell-pane.sh: not a pane ID: $pane" >&2
    exit 2 ;;
esac

# setting KEY DEFAULT: the value of a top-level `key = "value"` or `key = 600`
# line in the config file, or DEFAULT when it is missing or empty.
config="${HERDR_BELL_CONFIG:-${HERDR_PLUGIN_CONFIG_DIR:-$HOME/.config/herdr/plugins/config/bradleyoesch.bell}/config.toml}"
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
# How long each agent wait lasts before the loop checks that its pane still
# exists. herdr doesn't end a wait when its pane closes.
poll_ms="${HERDR_BELL_POLL_MS:-30000}"
case "$poll_ms" in *[!0-9]* | "") poll_ms=30000 ;; esac
# macOS gives each user their own TMPDIR. A shared /tmp gets a folder per user,
# so that another user can't plant PID files here.
if [ -n "${TMPDIR:-}" ]; then
  state_dir="${TMPDIR%/}/herdr-bell"
else
  state_dir="/tmp/herdr-bell-$(id -u)"
fi
pidfile="$state_dir/$(printf '%s' "$pane" | tr ':' '_').pid"
# Holds the PID of the latest --ring for the pane. It isn't a .pid file, so
# refresh_workspace doesn't take it for a bell that's on.
ringfile="$state_dir/$(printf '%s' "$pane" | tr ':' '_').ring"
(umask 077 && mkdir -p "$state_dir")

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

# ours PIDFILE: the PID in PIDFILE belongs to a live copy of this script. A
# PID left behind by a loop that was killed outright can be reused by another
# process, which must not be taken for a bell, or be killed.
ours() {
  [ -f "$1" ] || return 1
  p=$(cat "$1" 2>/dev/null) || return 1
  case "$p" in "" | *[!0-9]*) return 1 ;; esac
  kill -0 "$p" 2>/dev/null || return 1
  ps -o command= -p "$p" 2>/dev/null | grep -q 'bell-pane\.sh'
}

bell_on() { ours "$pidfile"; }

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
    ours "$f" || continue
    other=$(basename "$f" .pid | tr '_' ':')
    if [ "$(workspace_of "$other")" = "$ws" ]; then
      "$herdr" workspace report-metadata "$ws" --source bell --token "bell=$icon" >/dev/null 2>&1 || true
      return 0
    fi
  done
  "$herdr" workspace report-metadata "$ws" --source bell --clear-token bell >/dev/null 2>&1 || true
}

# Nothing to turn off. pane-closed.sh runs --off for every pane that closes,
# so this skips the herdr calls below for panes that never had a bell.
[ "$mode" = off ] && [ ! -e "$pidfile" ] && exit 0

workspace=$(workspace_of "$pane")

# Ring once and fade, unless the pane's bell is on and rings by itself. A newer
# ring for the pane stops the older one, so that it can't turn the bell off
# early. The older one exits 0 then, so herdr's plugin log doesn't call it failed.
if [ "$mode" = ring ]; then
  bell_on && exit 0
  [ -n "$workspace" ] || exit 0
  user_watching && exit 0
  trap 'exit 0' TERM
  ! ours "$ringfile" || kill "$(cat "$ringfile")" 2>/dev/null || true
  echo $$ > "$ringfile"
  show_rang
  $bell "$sound" </dev/null >/dev/null 2>&1 &
  fade_rang
  [ "$(cat "$ringfile" 2>/dev/null)" != $$ ] || rm -f "$ringfile"
  exit 0
fi

# Already watching this pane: stop, unless asked to turn it on.
if bell_on; then
  [ "$mode" = on ] && exit 0
  pid=$(cat "$pidfile")
  pkill -P "$pid" 2>/dev/null || true
  kill "$pid" 2>/dev/null || true
  rm -f "$pidfile"
  hide_bell
  hide_rang
  refresh_workspace "$workspace"
  exit 0
fi

# Off, and asked to turn it off: clears the tokens and PID file that a loop
# killed outright left behind.
if [ "$mode" = off ]; then
  rm -f "$pidfile"
  hide_bell
  refresh_workspace "$workspace"
  exit 0
fi

# Not an agent pane: nothing to watch. Says so, since the key would otherwise
# seem to do nothing.
if ! "$herdr" agent get "$pane" >/dev/null 2>&1; then
  "$herdr" notification show "Bell" --body "No agent in pane $pane to ring for" >/dev/null 2>&1 || true
  exit 0
fi

# wait_for STATUS...: waits until the pane's agent reaches one of STATUS. Fails
# once the agent or its pane is gone. herdr doesn't end a wait whose pane
# closes, so each wait times out after poll_ms, to check that the pane is still
# there.
wait_for() {
  set --$(printf ' --until %s' "$@")
  while ! "$herdr" agent wait "$pane" --timeout "$poll_ms" "$@" >/dev/null 2>&1; do
    "$herdr" agent get "$pane" >/dev/null 2>&1 || return 1
    # A wait that fails at once, rather than timing out, mustn't spin.
    sleep 1
  done
}

# Wait for a turn to start, then for it to end or block, then ring. Ends when
# the agent or pane goes away. The workspace is looked up before then, since a
# closed pane has none.
(
  trap 'rm -f "$pidfile"; hide_bell; hide_rang; refresh_workspace "$workspace"' EXIT
  fade_pid=
  while :; do
    wait_for working || break
    wait_for idle done blocked || break
    user_watching && continue
    show_rang
    # A new ring restarts the timer, so an older one can't turn the bell grey early.
    [ -z "$fade_pid" ] || kill "$fade_pid" 2>/dev/null || true
    fade_rang &
    fade_pid=$!
    # In the background, so that a missing sound file or player doesn't end
    # the loop, and a long sound doesn't miss the next turn.
    $bell "$sound" &
  done
) </dev/null >/dev/null 2>&1 &
echo $! > "$pidfile"
show_bell
refresh_workspace "$workspace"
