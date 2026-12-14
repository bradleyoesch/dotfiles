#!/bin/sh
# Bound to prefix+' (see config.toml). Ports this tmux binding:
#   bind \' if <claude/codex> "send-keys / ; send-keys clear Space" "send-keys C-u C-l"
# Claude Code / Codex pane: submit /clear. Any other pane: clear the line and screen.
# DRY_RUN=1 prints the action instead of sending it.
set -eu
herdr="${HERDR_BIN_PATH:-herdr}"
pane="${1:-${HERDR_ACTIVE_PANE_ID:?no active pane}}"
info=$("$herdr" pane get "$pane")
agent=$(printf "%s" "$info" | jq -r '.result.pane.agent // empty')
run() { if [ -n "${DRY_RUN:-}" ]; then echo "$pane ($agent): $*"; else "$@"; fi; }
case "$agent" in
  claude|codex) run "$herdr" agent prompt "$pane" "/clear" ;;
  *)            run "$herdr" pane send-keys "$pane" ctrl+u ctrl+l ;;
esac
