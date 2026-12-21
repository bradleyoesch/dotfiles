#!/bin/sh
# Turns off the bell of a pane that closed, through bell-pane.sh --off, so that
# its loop ends at once instead of at its next check that the pane still
# exists. Panes without a bell cost no herdr calls.
set -eu
event="${HERDR_PLUGIN_EVENT_JSON:?no event}"
pane=$(printf '%s' "$event" | sed -n 's/.*"pane_id":"\([^"]*\)".*/\1/p')
[ -n "$pane" ] || exit 0
exec sh "${HERDR_PLUGIN_ROOT:-.}/bell-pane.sh" --off "$pane"
