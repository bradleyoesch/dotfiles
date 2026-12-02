#!/usr/bin/env zsh
# macOS and app settings that live in local prefs, so iCloud and Chrome sync
# don't carry them. Writes only what differs, then restarts only what changed.
#
#   defaults.sh           apply
#   defaults.sh --check   change nothing, list what differs, exit 1 if anything does

check_only=false
[[ "$1" == "--check" ]] && check_only=true
typeset -A changed   # domains written this run
drift=false

# apply DOMAIN KEY CMD...: run CMD to fix DOMAIN KEY, or just report it under --check.
apply() {
  local domain=$1 key=$2; shift 2
  if $check_only; then
    echo "differs: $domain $key"
    drift=true
    return
  fi
  echo "setting $domain $key"
  "$@"
  changed[$domain]=1
}

# pref DOMAIN KEY TYPE VALUE: write a top-level setting if it differs.
pref() {
  local want=$4
  # `defaults read` prints booleans as 1/0
  [[ $3 == -bool ]] && { [[ $4 == true ]] && want=1 || want=0; }
  [[ "$(defaults read "$1" "$2" 2>/dev/null)" == "$want" ]] && return
  apply "$1" "$2" defaults write "$@"
}

# nested DOMAIN KEYPATH FORMAT: print a nested value, KEYPATH as plutil reads it.
nested() {
  defaults export "$1" - 2>/dev/null | plutil -extract "$2" "$3" -o - - 2>/dev/null
}

pref NSGlobalDomain AppleShowAllExtensions -bool true
pref NSGlobalDomain com.apple.swipescrolldirection -bool false

[[ "$(defaults read NSGlobalDomain AppleInterfaceStyle 2>/dev/null)" == Dark ]] ||
  apply NSGlobalDomain AppleInterfaceStyle \
    osascript -e 'tell application "System Events" to tell appearance preferences to set dark mode to true'

pref com.apple.dock autohide -bool true
pref com.apple.dock mru-spaces -bool false
# Hot corners: 4 Desktop, 13 Lock Screen, 1 off (bottom-right defaults to Quick Note)
for corner action in tr 4 bl 13 br 1; do
  pref com.apple.dock wvous-$corner-corner -int $action
  pref com.apple.dock wvous-$corner-modifier -int 0
done

# Press 🌐 key to: 0 Do Nothing, 1 Change Input Source, 2 Show Emoji & Symbols, 3 Start Dictation
pref com.apple.HIToolbox AppleFnUsageType -int 0

pref com.apple.finder FXPreferredViewStyle -string Nlsv
pref com.apple.finder NewWindowTarget -string PfLo
pref com.apple.finder NewWindowTargetPath -string "file://$HOME/Downloads/"
pref com.apple.finder _FXSortFoldersFirst -bool true

$check_only || mkdir -p "$HOME/Pictures/screenshots"
pref com.apple.screencapture location -string "$HOME/Pictures/screenshots"

# Tap to click: built-in trackpad, Magic Trackpad, and the per-host setting
pref com.apple.AppleMultitouchTrackpad Clicking -bool true
pref com.apple.driver.AppleBluetoothMultitouch.trackpad Clicking -bool true
[[ "$(defaults -currentHost read NSGlobalDomain com.apple.mouse.tapBehavior 2>/dev/null)" == 1 ]] ||
  apply NSGlobalDomain com.apple.mouse.tapBehavior \
    defaults -currentHost write NSGlobalDomain com.apple.mouse.tapBehavior -int 1

# ctrl + 1..4 switch to Desktops 1-4. Hotkey ids 118-121, key codes 18-21 are
# the 1-4 keys, 262144 is ctrl.
for i in 1 2 3 4; do
  id=$((117 + i)) params="[65535,$((17 + i)),262144]"
  [[ "$(nested com.apple.symbolichotkeys AppleSymbolicHotKeys.$id.enabled raw)" == true &&
     "$(nested com.apple.symbolichotkeys AppleSymbolicHotKeys.$id.value.parameters json)" == "$params" ]] && continue
  apply com.apple.symbolichotkeys "AppleSymbolicHotKeys $id" \
    defaults write com.apple.symbolichotkeys AppleSymbolicHotKeys -dict-add $id \
      "<dict><key>enabled</key><true/><key>value</key><dict><key>parameters</key><array><integer>65535</integer><integer>$((17 + i))</integer><integer>262144</integer></array><key>type</key><string>standard</string></dict></dict>"
done

# Night Shift: always on, via a custom 4:00 AM to 3:59 AM schedule. Warmth isn't
# managed since it gets adjusted by hand. See night-shift.swift for why it's Swift.
night_shift="${0:A:h}/night-shift.swift"
[[ "$(swift "$night_shift" 2>/dev/null)" == "2 04:00 03:59" ]] ||
  apply nightshift schedule swift "$night_shift" 4:00 3:59

# Chrome: cmd + t opens new tabs to the right, plain New Tab moves to cmd + opt + t
for name shortcut in "New Tab to the Right" "@t" "New Tab" "@~t"; do
  [[ "$(nested com.google.Chrome "NSUserKeyEquivalents.$name" raw)" == "$shortcut" ]] && continue
  apply com.google.Chrome "NSUserKeyEquivalents $name" \
    defaults write com.google.Chrome NSUserKeyEquivalents -dict-add "$name" "$shortcut"
done

if $check_only; then
  $drift && exit 1
  exit 0
fi

if (( ${#changed} == 0 )); then
  echo "All macOS settings already set, skipping"
  exit 0
fi

(( $+changed[com.apple.dock] )) && killall Dock
(( $+changed[com.apple.finder] || $+changed[NSGlobalDomain] )) && killall Finder
(( $+changed[com.apple.screencapture] )) && killall SystemUIServer
(( $+changed[com.apple.symbolichotkeys] )) &&
  /System/Library/PrivateFrameworks/SystemAdministration.framework/Resources/activateSettings -u
(( $+changed[com.google.Chrome] )) && echo "Restart Chrome to pick up its shortcuts"
(( $+changed[NSGlobalDomain] || $+changed[com.apple.AppleMultitouchTrackpad] ||
   $+changed[com.apple.driver.AppleBluetoothMultitouch.trackpad] )) &&
  echo "Log out and back in to finish applying scroll direction and tap to click"
(( $+changed[com.apple.HIToolbox] )) && echo "Log out and back in to finish applying the 🌐 key setting"
exit 0
