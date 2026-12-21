#!/bin/sh
# Tests for ring-blocked.sh and `bell-pane.sh --ring`, with herdr, lsappinfo and
# the sound command stubbed. Run: sh test_bell.sh
# One case sleeps a second, while fade_rang waits for the user to look.
set -u
here=$(cd "$(dirname "$0")" && pwd)
bin="$here/../../bin"
fail=0
tmp=$(mktemp -d)
trap 'kill $(cat "$tmp"/sleeper 2>/dev/null) 2>/dev/null; rm -rf "$tmp"' EXIT

check() { # name, expected substring present (1) or absent (0), log
  name=$1 want=$2 needle=$3
  if grep -q -- "$needle" "$tmp/log"; then got=1; else got=0; fi
  if [ "$got" = "$want" ]; then
    echo "ok   $name"
  else
    echo "FAIL $name: wanted '$needle' present=$want"
    sed 's/^/     /' "$tmp/log"
    fail=1
  fi
}

# --- stubs -------------------------------------------------------------------
mkdir -p "$tmp/stubs"
cat > "$tmp/stubs/lsappinfo" <<'STUB'
#!/bin/sh
[ "$1" = front ] && { echo "ASN:1"; exit 0; }
echo '"CFBundleIdentifier"="com.test.term"'
STUB
# `workspace get` says unfocused the first time and focused after, as when the user
# looks at the workspace; HERDR_STUB_FOCUSED=1 makes it focused from the start.
cat > "$tmp/stubs/herdr" <<'STUB'
#!/bin/sh
echo "herdr $*" >> "$STUB_LOG"
case "$1 $2" in
  "pane get") echo '{"workspace_id":"w1"}' ;;
  "workspace get")
    n=$(cat "$STUB_STATE/gets" 2>/dev/null || echo 0)
    echo $((n + 1)) > "$STUB_STATE/gets"
    if [ "${HERDR_STUB_FOCUSED:-}" = 1 ] || [ "$n" -ge 1 ]; then echo '{"focused":true}'; else echo '{"focused":false}'; fi ;;
esac
exit 0
STUB
cat > "$tmp/stubs/sound" <<'STUB'
#!/bin/sh
echo "sound $*" >> "$STUB_LOG"
STUB
chmod +x "$tmp/stubs/"*

reset() {
  rm -rf "$tmp/state" "$tmp/tmpdir"
  mkdir -p "$tmp/state" "$tmp/tmpdir"
  : > "$tmp/log"
}

ring() { # runs bell-pane.sh --ring for pane w1:1
  PATH="$tmp/stubs:$PATH" STUB_LOG="$tmp/log" STUB_STATE="$tmp/state" TMPDIR="$tmp/tmpdir" \
    HERDR_BIN_PATH="$tmp/stubs/herdr" HERDR_BELL_CMD="$tmp/stubs/sound" \
    HERDR_BELL_TERMINAL=com.test.term HERDR_BELL_CONFIG="${CONFIG:-$tmp/none.toml}" \
    sh "$bin/bell-pane.sh" --ring w1:1
}

# --- bell-pane.sh --ring -----------------------------------------------------
reset
ring
check "ring: plays the sound when nobody is watching" 1 "^sound "
check "ring: shows the yellow token" 1 "report-metadata w1:1 --source bell-rang --token rang"
check "ring: clears the token once the user looks" 1 "report-metadata w1:1 --source bell-rang --clear-token rang"

reset
HERDR_STUB_FOCUSED=1 ring
check "ring: stays quiet while the user is watching" 0 "^sound "
check "ring: shows no token while the user is watching" 0 "--token rang"

reset
sleep 30 & echo $! > "$tmp/sleeper"
mkdir -p "$tmp/tmpdir/herdr-bell"
cp "$tmp/sleeper" "$tmp/tmpdir/herdr-bell/w1_1.pid"
ring
check "ring: skips a pane whose own bell is on" 0 "^sound "
kill "$(cat "$tmp/sleeper")"; wait "$(cat "$tmp/sleeper")" 2>/dev/null

# --- config file ---------------------------------------------------------------
CONFIG="$tmp/bell.toml"
cat > "$CONFIG" <<'TOML'
# a comment
sound = "~/sounds/ping.aiff"   # trailing comment
icon = "!"
rang_seconds = 5 # trailing comment
command = "$tmp/stubs/sound"
TOML
sed -i.bak "s|\$tmp|$tmp|" "$CONFIG"
reset
HERDR_STUB_FOCUSED= ring
check "config: sound file, with ~ expanded" 1 "^sound $HOME/sounds/ping.aiff$"
check "config: icon" 1 "--token rang=!"
check "config: rang_seconds as the token's lifetime" 1 "--ttl-ms 5000"

printf 'rang_seconds = "soon"\nicon = ""\n' > "$CONFIG"
reset
HERDR_BELL_CMD="$tmp/stubs/sound" ring
check "config: a bad rang_seconds falls back to 600" 1 "--ttl-ms 600000"
check "config: an empty icon falls back to the note" 1 "--token rang=♪"
check "config: the default sound" 1 "^sound /System/Library/Sounds/Submarine.aiff$"
unset CONFIG

# --- ring-blocked.sh ---------------------------------------------------------
# Lays out a plugin root so that ../../bin/bell-pane.sh is a recorder.
root="$tmp/tree/plugins/bell"
mkdir -p "$root" "$tmp/tree/bin"
cp "$here/ring-blocked.sh" "$root/"
cat > "$tmp/tree/bin/bell-pane.sh" <<'STUB'
#!/bin/sh
echo "bell-pane $*" >> "$STUB_LOG"
STUB
chmod +x "$tmp/tree/bin/bell-pane.sh"

event() { # json
  HERDR_PLUGIN_EVENT_JSON=$1 HERDR_PLUGIN_ROOT="$root" STUB_LOG="$tmp/log" sh "$root/ring-blocked.sh"
}

reset
event '{"pane_id":"w1:1","agent_status":"blocked"}'
check "event: blocked rings the pane" 1 "^bell-pane --ring w1:1$"

reset
event '{"pane_id":"w1:1","agent_status":"working"}'
check "event: other statuses do nothing" 0 "bell-pane"

reset
event '{"agent_status":"blocked"}'
check "event: no pane id does nothing" 0 "bell-pane"

reset
HERDR_PLUGIN_EVENT_JSON= sh "$root/ring-blocked.sh" 2>/dev/null && echo "FAIL event: empty event should fail" && fail=1
[ -s "$tmp/log" ] && { echo "FAIL event: empty event ran bell-pane"; fail=1; }

[ "$fail" = 0 ] && echo "all passed"
exit "$fail"
