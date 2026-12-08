#!/usr/bin/env zsh
# Tests for bin/toggle-arrow-keys. Each case runs the script with a fake
# karabiner_cli on PATH, so the real Karabiner is untouched.
# Run: test/toggle-arrow-keys.zsh

DOTFILES_DIR="${0:A:h:h}"
config="$DOTFILES_DIR/config/karabiner/karabiner.json"
failures=0

# Fresh sandbox with a fake karabiner_cli that logs its arguments and exits
# with $FAKE_CLI_EXIT.
setup() {
  sandbox=$(mktemp -d)
  mkdir -p "$sandbox/fakebin"
  cat > "$sandbox/fakebin/karabiner_cli" <<'EOF'
#!/bin/sh
echo "$@" >> "$(dirname "$0")/calls"
exit "${FAKE_CLI_EXIT:-0}"
EOF
  chmod +x "$sandbox/fakebin/karabiner_cli"
  /bin/cp "$config" "$sandbox/original.json"
}

run() {  # run [args...]
  PATH="$sandbox/fakebin:$PATH" NO_COLOR=1 FAKE_CLI_EXIT=${FAKE_CLI_EXIT:-0} "$DOTFILES_DIR/bin/toggle-arrow-keys" "$@" > "$sandbox/out" 2>&1
  code=$?
}

check() {  # check <description> <condition...>
  local desc=$1; shift
  if "$@"; then
    print "ok    $desc"
  else
    print "FAIL  $desc"
    sed 's/^/      | /' "$sandbox/out"
    (( failures++ ))
  fi
}

output_has()     { grep -qF -- "$1" "$sandbox/out"; }
cli_called()     { grep -qxF -- "$1" "$sandbox/fakebin/calls" 2>/dev/null; }
cli_not_called() { [[ ! -e "$sandbox/fakebin/calls" ]]; }
config_intact()  { cmp -s "$config" "$sandbox/original.json"; }

setup
run on
check "on: exits 0"                  test $code -eq 0
check "on: sets variable to 1"       cli_called '--set-variables {"arrow_keys_enabled": 1}'
check "on: says on"                  output_has "Arrow keys: on"
check "on: leaves config alone"      config_intact

setup
run off
check "off: exits 0"                 test $code -eq 0
check "off: sets variable to 0"      cli_called '--set-variables {"arrow_keys_enabled": 0}'
check "off: says off"                output_has "Arrow keys: off"

setup
run
check "no argument: exits 1"         test $code -eq 1
check "no argument: shows usage"     output_has "Usage:"
check "no argument: no cli call"     cli_not_called

setup
run sideways
check "bad argument: exits 1"        test $code -eq 1
check "bad argument: no cli call"    cli_not_called

setup
FAKE_CLI_EXIT=1 run on
check "cli fails: exits 1"           test $code -eq 1
check "cli fails: explains"          output_has "Couldn't set arrow_keys_enabled"
check "cli fails: doesn't say on"    eval '! output_has "Arrow keys: on"'

(( failures == 0 )) && print "\nAll passed" || { print "\n$failures failed"; exit 1; }
