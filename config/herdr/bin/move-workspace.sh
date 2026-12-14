#!/bin/sh
# Bound to prefix+< and prefix+> (see config.toml). Moves the current workspace
# one place up or down in the sidebar. herdr has no key or CLI command for this,
# only the workspace.move and workspace.move_block socket methods.
#
# A repo's workspace and the worktree workspaces grouped under it move as one
# block, and a worktree workspace only moves among its siblings, so groups
# stay together.
# Usage: move-workspace.sh previous|next [workspace_id]
set -eu
sock="${HERDR_SOCKET_PATH:-$HOME/.config/herdr/herdr.sock}"
direction="${1:?usage: move-workspace.sh previous|next [workspace_id]}"
case "$direction" in previous|next) ;; *) echo "usage: move-workspace.sh previous|next [workspace_id]" >&2; exit 2 ;; esac

request() { printf '%s\n' "$1" | nc -U -w 2 "$sock"; }

list=$(request '{"id":"list","method":"workspace.list","params":{}}')
workspace="${2:-${HERDR_ACTIVE_WORKSPACE_ID:-}}"
[ -n "$workspace" ] || workspace=$(printf '%s' "$list" | jq -r '.result.workspaces[] | select(.focused) | .workspace_id')

# Work out the one request to send, or nothing when already at the edge.
move=$(printf '%s' "$list" | jq -c --arg ws "$workspace" --arg dir "$direction" '
  [.result.workspaces[] | {id: .workspace_id, repo: .worktree.repo_key, linked: (.worktree.is_linked_worktree // false)}]
  # Group into blocks: a workspace plus the linked worktrees of its repo after it.
  | reduce .[] as $w ([];
      if $w.linked and length > 0 and .[-1][0].repo == $w.repo
      then .[-1] += [$w] else . + [[$w]] end)
  | . as $blocks
  | (map(map(.id) | index($ws) != null) | index(true)) as $b
  | if $b == null then empty else
    ($blocks[$b] | map(.id)) as $ids
    | ($ids | index($ws)) as $i
    | if $i > 0 then
        # A worktree: swap with a sibling, never past the repo workspace.
        ([$blocks[:$b][] | length] | add // 0) as $start
        | if $dir == "previous" then
            (if $i > 1 then {method: "workspace.move", params: {workspace_id: $ws, insert_index: ($start + $i - 1)}} else empty end)
          else
            (if $i < ($ids | length) - 1 then {method: "workspace.move", params: {workspace_id: $ws, insert_index: ($start + $i + 2)}} else empty end)
          end
      else
        # A repo or standalone workspace: move its whole block past the next one.
        if $dir == "previous" then
          (if $b > 0 then {method: "workspace.move_block", params: {workspace_ids: $ids, before_workspace_id: $blocks[$b - 1][0].id}} else empty end)
        else
          (if $b < ($blocks | length) - 1 then {method: "workspace.move_block", params: {workspace_ids: $ids, before_workspace_id: ($blocks[$b + 2][0].id // null)}} else empty end)
        end
      end
    end')

[ -n "$move" ] || exit 0
request "$(printf '%s' "$move" | jq -c '{id: "move"} + .')" >/dev/null
