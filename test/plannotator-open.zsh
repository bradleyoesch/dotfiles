#!/usr/bin/env zsh
# Tests for bin/plannotator-open. Each case runs the script with fake versions of the
# commands it asks and opens with, so no browser opens and nothing changes focus.
# Run: test/plannotator-open.zsh

DOTFILES_DIR="${0:A:h:h}"
url="http://localhost:1/page"
in_front="open $url"
behind="open -g -n -b com.google.Chrome --args --open-in-background $url"
banner="banner Tab: my page, click: open -n -b com.google.Chrome --args '--focus=http://localhost:1/*' '$url'"
failures=0
sandbox=$(mktemp -d)
trap '/bin/rm -rf "$sandbox"' EXIT

fake() {  # fake <command> <script>
  print -r -- "#!/bin/sh"$'\n'"$2" > "$sandbox/fakebin/$1"
  chmod +x "$sandbox/fakebin/$1"
}

# ttys001 has a client of the default Herdr session, ttys002 one of the session
# "other", and ttys003 only a shell. The variables come from run.
make_fakes() {
  mkdir -p "$sandbox/fakebin"
  fake lsappinfo '[ "$1" = front ] && echo ASN:1 || echo "    bundleID=\"$FRONT_APP\""'
  fake osascript '[ -n "$FRONT_TTY" ] && echo "$FRONT_TTY"'
  fake ps 'case "$*" in
    *"-t ttys001"*) printf "   10\n   11\n" ;;
    *"-t ttys002"*) printf "   20\n   21\n" ;;
    *"-t ttys003"*) printf "   30\n" ;;
  esac'
  # plannotator's server, with a document or a code change open.
  fake curl 'for asked; do :; done
    [ "$asked" = "http://localhost:1/api/$PAGE_API" ] && echo "{\"title\":$PAGE_TITLE}" || exit 22'
  fake lsof 'printf "%s\n" p1 f4 d0xa n/h/herdr.sock f5 d0xb n/h/herdr-client.sock \
    p2 f4 d0xc n/h/sessions/other/herdr-client.sock \
    p11 f3 d0xd "n->0xb" p21 f3 d0xe "n->0xc"'
  fake herdr 'case "$1 $2" in
    "pane get") [ -n "$3" ] || exit 1
      [ "$3" = "$FOCUSED_PANE" ] && f=true || f=false; echo "{\"result\":{\"pane\":{\"focused\":$f}}}" ;;
    "notification show") echo "notify $5" >> "$CALLS" ;;
  esac'
  fake terminal-notifier '[ "$BANNER_EXIT" = 0 ] && echo "banner $4, click: $6" >> "$CALLS"; exit "$BANNER_EXIT"'
  fake open 'echo "open $*" >> "$CALLS"; case "$*" in *Chrome*) exit "$CHROME_EXIT" ;; esac'
}

# You are looking at pane w1:p1 of the default Herdr session, in iTerm2, and that pane
# asks for the page. Each case then changes one thing.
setup() {
  /bin/rm -f "$sandbox/calls"
  front_app=com.googlecode.iterm2 front_tty=/dev/ttys001 focused_pane=w1:p1 chrome_exit=0 banner_exit=0
  page_api=plan page_title='"my page"'
  caller=(HERDR_ENV=1 HERDR_PANE_ID=w1:p1 HERDR_SOCKET_PATH=/h/herdr.sock __CFBundleIdentifier=com.googlecode.iterm2)
}

run() {
  env -i HOME="$HOME" PATH="$sandbox/fakebin:$PATH" CALLS="$sandbox/calls" \
    FRONT_APP=$front_app FRONT_TTY=$front_tty FOCUSED_PANE=$focused_pane CHROME_EXIT=$chrome_exit BANNER_EXIT=$banner_exit \
    PAGE_API=$page_api PAGE_TITLE=$page_title \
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
check_calls "in the pane: in front, no banner" "$in_front"

setup; focused_pane=w1:p2; run
check_calls "in another pane: behind, with a banner that goes to the tab" "$behind" "$banner"

setup; front_app=com.google.Chrome; run
check_calls "in another app: behind" "$behind" "$banner"

setup; front_tty=/dev/ttys002; run
check_calls "in another Herdr session's window: behind" "$behind" "$banner"

setup; front_tty=/dev/ttys003; run
check_calls "in an iTerm2 window without Herdr: behind" "$behind" "$banner"

setup; front_tty=/dev/ttys002; caller+=(HERDR_SOCKET_PATH=/h/sessions/other/herdr.sock); run
check_calls "in the pane of a named Herdr session: in front" "$in_front"

setup; front_tty=; run
check_calls "iTerm2 doesn't answer: the pane's focus decides" "$in_front"

setup; caller+=(__CFBundleIdentifier=dev.zed.Zed); run
check_calls "Herdr started from another app, you in iTerm2: in front" "$in_front"

setup; front_app=dev.zed.Zed; caller+=(__CFBundleIdentifier=dev.zed.Zed); run
check_calls "in the pane in another terminal app: in front" "$in_front"

setup; caller=(); run
check_calls "outside Herdr: in front" "$in_front"

setup; caller=(CODEX_THREAD_ID=1); run
check_calls "from Codex, which hides the pane: behind" "$behind" "$banner"

setup; focused_pane=w1:p2; page_api=diff; run
check_calls "a code change: the banner has its title" "$behind" "$banner"

setup; focused_pane=w1:p2; page_title=null; run
check_calls "no title: the banner has the URL" "$behind" "${banner/my page/$url}"

setup; focused_pane=w1:p2; page_api=none; run
check_calls "the server doesn't answer: the banner has the URL" "$behind" "${banner/my page/$url}"

setup; focused_pane=w1:p2; chrome_exit=1; run
check_calls "Chrome is missing: behind in the default browser" "$behind" "open -g $url" "$banner"

setup; focused_pane=w1:p2; banner_exit=1; run
check_calls "no macOS banner: a Herdr notification" "$behind" "notify Tab: my page"

(( failures == 0 )) && print "\nAll passed" || { print "\n$failures failed"; exit 1; }
