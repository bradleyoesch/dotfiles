#!/bin/sh
# Bound to prefix+< and prefix+> (see config.toml). Moves the current workspace
# one place up or down in the sidebar. herdr has no key or CLI command for this,
# only the workspace.move socket method.
# Usage: move-workspace.sh previous|next [workspace_id]
set -eu
sock="${HERDR_SOCKET_PATH:-$HOME/.config/herdr/herdr.sock}"
direction="${1:?usage: move-workspace.sh previous|next [workspace_id]}"

request() { printf '%s\n' "$1" | nc -U -w 2 "$sock"; }

ids=$(request '{"id":"list","method":"workspace.list","params":{}}' \
  | jq -r '.result.workspaces[].workspace_id')
workspace="${2:-${HERDR_ACTIVE_WORKSPACE_ID:-}}"
if [ -z "$workspace" ]; then
  workspace=$(request '{"id":"list","method":"workspace.list","params":{}}' \
    | jq -r '.result.workspaces[] | select(.focused) | .workspace_id')
fi

count=$(printf '%s\n' "$ids" | wc -l | tr -d ' ')
index=$(printf '%s\n' "$ids" | grep -nxF "$workspace" | cut -d: -f1)
index=$((index - 1))

# insert_index places the workspace before the one at that index, so moving
# down one place means skipping past the next workspace.
case "$direction" in
  previous) [ "$index" -gt 0 ] || exit 0; to=$((index - 1)) ;;
  next)     [ "$index" -lt $((count - 1)) ] || exit 0; to=$((index + 2)) ;;
  *)        echo "usage: move-workspace.sh previous|next [workspace_id]" >&2; exit 2 ;;
esac

request "{\"id\":\"move\",\"method\":\"workspace.move\",\"params\":{\"workspace_id\":\"$workspace\",\"insert_index\":$to}}" >/dev/null
