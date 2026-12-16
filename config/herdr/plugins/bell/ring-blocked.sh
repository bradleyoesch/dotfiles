#!/bin/sh
# Rings the pane's bell once when its agent becomes blocked, through
# bell-pane.sh --ring: Submarine plays and the sidebar shows the yellow ♪ until
# the user switches to the pane's workspace. Other statuses do nothing.
set -eu
event="${HERDR_PLUGIN_EVENT_JSON:?no event}"
case "$event" in
  *'"agent_status":"blocked"'*) ;;
  *) exit 0 ;;
esac
pane=$(printf '%s' "$event" | sed -n 's/.*"pane_id":"\([^"]*\)".*/\1/p')
[ -n "$pane" ] || exit 0
exec "${HERDR_PLUGIN_ROOT:-.}/../../bin/bell-pane.sh" --ring "$pane"
