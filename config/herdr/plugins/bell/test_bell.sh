#!/bin/sh
# Tests for bell-pane.sh, ring-blocked.sh and pane-closed.sh, with herdr,
# lsappinfo and the sound command stubbed. Run: sh test_bell.sh
# A few cases wait a second or two, for fade_rang or the bell loop.
set -u
here=$(cd "$(dirname "$0")" && pwd)
fail=0
tmp=$(mktemp -d)
trap 'pkill -f "$tmp/" 2>/dev/null; rm -rf "$tmp"' EXIT

check() { # name, expected substring present (1) or absent (0), log
  name=$1 want=$2 needle=$3
  if grep -q -- "$needle" "$log"; then got=1; else got=0; fi
  if [ "$got" = "$want" ]; then
    echo "ok   $name"
  else
    echo "FAIL $name: wanted '$needle' present=$want"
    sed 's/^/     /' "$log"
    fail=1
  fi
}

assert() { # name, command...
  name=$1; shift
  if "$@"; then
    echo "ok   $name"
  else
    echo "FAIL $name"
    sed 's/^/     /' "$log"
    fail=1
  fi
}

count() { grep -c -- "$1" "$log"; }

# eventually COMMAND...: retries COMMAND for up to 5 seconds.
eventually() {
  i=0
  until "$@"; do
    [ "$i" -lt 50 ] || return 1
    sleep 0.1
    i=$((i + 1))
  done
}

# --- stubs -------------------------------------------------------------------
mkdir -p "$tmp/stubs"
cat > "$tmp/stubs/lsappinfo" <<'STUB'
#!/bin/sh
[ "$1" = front ] && { echo "ASN:1"; exit 0; }
echo '"CFBundleIdentifier"="com.test.term"'
STUB
# `workspace get` says unfocused the first time and focused after, as when the
# user looks at the workspace. STUB_FOCUSED=always makes it focused from the
# start, and STUB_FOCUSED=never keeps it unfocused.
# `agent get` succeeds STUB_AGENT_LIVES times (default: always), then fails as
# it does for a closed pane.
# `agent wait` takes its outcome from the first line of $STUB_STATE/waits: ok
# (the status came), fail (timed out), or hang. With no lines left it fails.
cat > "$tmp/stubs/herdr" <<'STUB'
#!/bin/sh
echo "herdr $*" >> "$STUB_LOG"
case "$1 $2" in
  "pane get") echo '{"result":{"pane":{"pane_id":"w1:1","workspace_id":"w1"}}}' ;;
  "workspace get")
    n=$(cat "$STUB_STATE/gets" 2>/dev/null || echo 0)
    echo $((n + 1)) > "$STUB_STATE/gets"
    case "${STUB_FOCUSED:-}" in
      always) echo '{"focused":true}' ;;
      never) echo '{"focused":false}' ;;
      *) if [ "$n" -ge 1 ]; then echo '{"focused":true}'; else echo '{"focused":false}'; fi ;;
    esac ;;
  "agent get")
    [ -n "${STUB_AGENT_LIVES:-}" ] || exit 0
    n=$(cat "$STUB_STATE/agent_gets" 2>/dev/null || echo 0)
    echo $((n + 1)) > "$STUB_STATE/agent_gets"
    [ "$n" -lt "$STUB_AGENT_LIVES" ] || exit 1 ;;
  "agent wait")
    next=$(head -n 1 "$STUB_STATE/waits" 2>/dev/null)
    sed -i.bak 1d "$STUB_STATE/waits" 2>/dev/null
    case "$next" in
      ok) exit 0 ;;
      hang) exec sleep 30 ;;
      *) exit 1 ;;
    esac ;;
esac
exit 0
STUB
cat > "$tmp/stubs/sound" <<'STUB'
#!/bin/sh
echo "sound $*" >> "$STUB_LOG"
STUB
cat > "$tmp/stubs/badsound" <<'STUB'
#!/bin/sh
echo "badsound $*" >> "$STUB_LOG"
exit 1
STUB
chmod +x "$tmp/stubs/"*

# Variables set before a call to a shell function stay set after it in POSIX
# sh, so tests export them, and reset() unsets them.
# Each test gets its own log, since a fade left running by an earlier test
# keeps writing to the log it started with.
tests=0
reset() {
  tests=$((tests + 1))
  log="$tmp/log.$tests"
  rm -rf "$tmp/state" "$tmp/tmpdir"
  mkdir -p "$tmp/state" "$tmp/tmpdir"
  : > "$log"
  unset STUB_FOCUSED STUB_AGENT_LIVES SOUND
}

waits() { printf '%s\n' "$@" > "$tmp/state/waits"; }

bell() { # args...: runs bell-pane.sh with the stubs
  PATH="$tmp/stubs:$PATH" STUB_LOG="$log" STUB_STATE="$tmp/state" TMPDIR="$tmp/tmpdir" \
    HERDR_BIN_PATH="$tmp/stubs/herdr" HERDR_BELL_CMD="${SOUND:-$tmp/stubs/sound}" \
    HERDR_BELL_TERMINAL=com.test.term HERDR_BELL_CONFIG="${CONFIG:-$tmp/none.toml}" \
    HERDR_BELL_POLL_MS=50 \
    sh "$here/bell-pane.sh" "$@"
}
ring() { bell --ring w1:1; }

pidfile="$tmp/tmpdir/herdr-bell/w1_1.pid"
no_pidfile() { [ ! -e "$pidfile" ]; }
gone() { ! kill -0 "$1" 2>/dev/null; }

# --- arguments -----------------------------------------------------------------
reset
bell --help > "$log" 2>&1
assert "args: --help exits 0" [ $? = 0 ]
check "args: --help prints usage" 1 "^Usage: bell-pane.sh"

reset
bell --bogus w1:1 > "$log" 2>&1
assert "args: an unknown option exits 2" [ $? = 2 ]

reset
bell '../evil' > "$log" 2>&1
assert "args: a pane ID with a slash exits 2" [ $? = 2 ]
assert "args: ...and writes no state" [ ! -e "$tmp/tmpdir/herdr-bell" ]

reset
(unset HERDR_PANE_ID; bell > "$log" 2>&1)
assert "args: no pane exits 2" [ $? = 2 ]

# --- bell-pane.sh --ring -----------------------------------------------------
reset
ring
check "ring: plays the sound when nobody is watching" 1 "^sound "
check "ring: shows the yellow token" 1 "report-metadata w1:1 --source bell-rang --token rang"
check "ring: clears the token once the user looks" 1 "report-metadata w1:1 --source bell-rang --clear-token rang"

reset
export STUB_FOCUSED=always
ring
check "ring: stays quiet while the user is watching" 0 "^sound "
check "ring: shows no token while the user is watching" 0 "--token rang"

# A process that ps shows as a bell loop, as the PID of a bell that's on.
reset
mkdir -p "$tmp/fake" "$tmp/tmpdir/herdr-bell"
printf 'sleep 30\n' > "$tmp/fake/bell-pane.sh"
sh "$tmp/fake/bell-pane.sh" 2>/dev/null & loop=$!
echo "$loop" > "$pidfile"
ring
check "ring: skips a pane whose own bell is on" 0 "^sound "
pkill -P "$loop"; kill "$loop"; wait "$loop" 2>/dev/null

# A PID file left by a loop that was killed outright, whose PID now belongs to
# another process.
reset
mkdir -p "$tmp/tmpdir/herdr-bell"
sleep 30 & other=$!
echo "$other" > "$pidfile"
ring
check "ring: a stale PID file doesn't count as a bell that's on" 1 "^sound "
waits hang
bell w1:1
bell w1:1
assert "toggle: leaves a reused PID alone" kill -0 "$other"
kill "$other"; wait "$other" 2>/dev/null

# --- config file ---------------------------------------------------------------
CONFIG="$tmp/bell.toml"
cat > "$CONFIG" <<TOML
# a comment
sound = "~/sounds/ping.aiff"   # trailing comment
icon = "!"
rang_seconds = 5 # trailing comment
command = "$tmp/stubs/sound"
TOML
reset
ring
check "config: sound file, with ~ expanded" 1 "^sound $HOME/sounds/ping.aiff$"
check "config: icon" 1 "--token rang=!"
check "config: rang_seconds as the token's lifetime" 1 "--ttl-ms 5000"

printf 'rang_seconds = "soon"\nicon = ""\n' > "$CONFIG"
reset
ring
check "config: a bad rang_seconds falls back to 600" 1 "--ttl-ms 600000"
check "config: an empty icon falls back to the note" 1 "--token rang=♪"
check "config: the default sound" 1 "^sound /System/Library/Sounds/Submarine.aiff$"

# --- the bell loop -------------------------------------------------------------
printf 'rang_seconds = 1\n' > "$CONFIG"

reset
export STUB_AGENT_LIVES=0
bell w1:1
check "toggle: says so for a pane without an agent" 1 "notification show Bell"
assert "toggle: ...and starts no loop" no_pidfile

# Two turns, then the pane closes. The sound command fails each time.
reset
export STUB_FOCUSED=never STUB_AGENT_LIVES=1 SOUND="$tmp/stubs/badsound"
waits ok ok ok ok
bell w1:1
check "toggle: shows the grey token" 1 "report-metadata w1:1 --source bell --token bell"
assert "toggle: the loop ends once the pane is gone" eventually no_pidfile
sleep 0.3
assert "toggle: a failing sound command doesn't end the loop" [ "$(count '^badsound ')" = 2 ]
check "toggle: waits time out to check the pane" 1 "agent wait w1:1 --timeout 50 --until working"
check "toggle: clears the grey token when the loop ends" 1 "report-metadata w1:1 --source bell --clear-token bell"

# A wait that times out on a live pane waits again.
reset
export STUB_FOCUSED=never STUB_AGENT_LIVES=2
waits fail ok ok
bell w1:1
assert "toggle: retries a wait that timed out" eventually no_pidfile
sleep 0.3
assert "toggle: ...and still rings" [ "$(count '^sound ')" = 1 ]

reset
waits hang
bell --on w1:1
first=$(cat "$pidfile")
bell --on w1:1
assert "--on: leaves a bell that's on alone" [ "$(cat "$pidfile")" = "$first" ]
bell --off w1:1
assert "--off: turns the bell off" no_pidfile
assert "--off: ...and ends the loop" eventually gone "$first"
: > "$log"
bell --off w1:1
assert "--off: a bell that's off stays off" no_pidfile
check "--off: ...with no herdr calls" 0 "herdr"

reset
waits hang
bell w1:1
assert "toggle: turns the bell on" [ -s "$pidfile" ]
first=$(cat "$pidfile")
bell w1:1
assert "toggle: turns it off again" no_pidfile
assert "toggle: ...and ends the loop" eventually gone "$first"
unset CONFIG

# --- ring-blocked.sh and pane-closed.sh ------------------------------------------
# Lays out a plugin root whose bell-pane.sh is a recorder, without the
# executable bit, as an install might leave it.
root="$tmp/root"
mkdir -p "$root"
cp "$here/ring-blocked.sh" "$here/pane-closed.sh" "$root/"
cat > "$root/bell-pane.sh" <<'STUB'
echo "bell-pane $*" >> "$STUB_LOG"
STUB

event() { # script, json
  HERDR_PLUGIN_EVENT_JSON=$2 HERDR_PLUGIN_ROOT="$root" STUB_LOG="$log" sh "$root/$1"
}

reset
event ring-blocked.sh '{"pane_id":"w1:1","agent_status":"blocked"}'
check "event: blocked rings the pane" 1 "^bell-pane --ring w1:1$"

reset
event ring-blocked.sh '{"pane_id":"w1:1","agent_status":"working"}'
check "event: other statuses do nothing" 0 "bell-pane"

reset
event ring-blocked.sh '{"agent_status":"blocked"}'
check "event: no pane id does nothing" 0 "bell-pane"

reset
if event ring-blocked.sh '' 2>/dev/null; then echo "FAIL event: an empty event should fail"; fail=1; fi
[ -s "$log" ] && { echo "FAIL event: an empty event ran bell-pane"; fail=1; }

reset
event pane-closed.sh '{"pane_id":"w1:1","workspace_id":"w1"}'
check "event: a closed pane's bell turns off" 1 "^bell-pane --off w1:1$"

[ "$fail" = 0 ] && echo "all passed"
exit "$fail"
