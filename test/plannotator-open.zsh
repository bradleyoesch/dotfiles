#!/usr/bin/env zsh
# Tests for bin/plannotator-open. Each case runs the script with fake versions of the
# commands it asks and opens with, so no browser opens and nothing changes focus.
# Run: test/plannotator-open.zsh

DOTFILES_DIR="${0:A:h:h}"
url="http://localhost:1/page"
in_front="open $url"
behind="open -g -n -b com.google.Chrome --args --open-in-background $url"
failures=0
sandbox=$(mktemp -d)
trap '/bin/rm -rf "$sandbox"' EXIT

fake() {  # fake <command> <script>
  print -r -- "#!/bin/sh"$'\n'"$2" > "$sandbox/fakebin/$1"
  chmod +x "$sandbox/fakebin/$1"
}

# The variables come from run.
make_fakes() {
  mkdir -p "$sandbox/fakebin"
  fake lsappinfo '[ "$1" = front ] && echo ASN:1 || echo "    bundleID=\"$FRONT_APP\""'
  fake ps 'echo "plannotator annotate page.md --title my page --gate"'
  fake herdr 'case "$1 $2" in
    "pane get") [ -n "$3" ] || exit 1
      [ "$3" = "$FOCUSED_PANE" ] && f=true || f=false; echo "{\"result\":{\"pane\":{\"focused\":$f}}}" ;;
    "notification show") echo "notify $5" >> "$CALLS" ;;
  esac'
  fake open 'echo "open $*" >> "$CALLS"; case "$*" in *Chrome*) exit "$CHROME_EXIT" ;; esac'
}

# You are looking at pane w1:p1 of the default Herdr session, in iTerm2, and that pane
# asks for the page. Each case then changes one thing.
setup() {
  /bin/rm -f "$sandbox/calls"
  front_app=com.googlecode.iterm2 focused_pane=w1:p1 chrome_exit=0
  caller=(HERDR_ENV=1 HERDR_PANE_ID=w1:p1 HERDR_SOCKET_PATH=/h/herdr.sock __CFBundleIdentifier=com.googlecode.iterm2)
}

run() {
  env -i HOME="$HOME" PATH="$sandbox/fakebin:$PATH" CALLS="$sandbox/calls" \
    FRONT_APP=$front_app FOCUSED_PANE=$focused_pane CHROME_EXIT=$chrome_exit \
    $caller "$DOTFILES_DIR/bin/plannotator-open" "$url" > "$sandbox/out" 2>&1
  code=$?
}

check_calls() {  # check_calls <description> <expected call...>
  local desc=$1; shift
  if [[ $code -eq 0 && "$(cat "$sandbox/calls" 2>/dev/null)" == "${(F)@}" ]]; then
    print "ok    $desc"
  else
    print "FAIL  $desc (exit $code)"
    sed 's/^/      | /' "$sandbox/calls" "$sandbox/out"
    (( failures++ ))
  fi
}

make_fakes

setup; run
check_calls "in the pane: in front, no notification" "$in_front"

setup; focused_pane=w1:p2; run
check_calls "in another pane: behind, with a notification" "$behind" "notify my page"

setup; front_app=com.google.Chrome; run
check_calls "in another app: behind" "$behind" "notify my page"

setup; front_app=dev.zed.Zed; caller+=(__CFBundleIdentifier=dev.zed.Zed); run
check_calls "in the pane in another terminal app: in front" "$in_front"

setup; caller=(); run
check_calls "outside Herdr: in front" "$in_front"

setup; focused_pane=w1:p2; chrome_exit=1; run
check_calls "Chrome is missing: behind in the default browser" "$behind" "open -g $url" "notify my page"

(( failures == 0 )) && print "\nAll passed" || { print "\n$failures failed"; exit 1; }
