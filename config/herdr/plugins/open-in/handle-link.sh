#!/bin/sh
# Link-click action: HERDR_PLUGIN_CLICKED_URL is the clicked URL.
exec "$(dirname "$0")/open-in" "$HERDR_PLUGIN_CLICKED_URL"
