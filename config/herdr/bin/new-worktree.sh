#!/bin/sh
# Bound to prefix+shift+g (see config.toml), replacing herdr's new worktree,
# which can only put checkouts under one global folder. Asks for a branch and
# opens a worktree workspace at <repo root>/.worktrees/<branch>, like:
#   git fetch origin && git worktree add .worktrees/<branch> -b <branch> origin/main
# A new branch starts from origin's default branch; an existing one is checked out.
# Usage: new-worktree.sh [branch]; with no branch it prompts.
# HERDR_WORKTREE_FOCUS=--no-focus keeps the current workspace focused, e.g. for testing.
set -eu
herdr="${HERDR_BIN_PATH:-herdr}"
cwd="${HERDR_ACTIVE_PANE_CWD:-$PWD}"

fail() { printf '%s\nPress enter to close.' "$1"; read -r _; exit 1; }

# The common git dir is the main checkout's .git, even from inside a worktree.
common=$(git -C "$cwd" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) \
  || fail "Not in a git repo: $cwd"
root=$(dirname "$common")

branch="${1:-}"
if [ -z "$branch" ]; then
  printf 'New worktree in %s/.worktrees\nBranch: ' "$root"
  read -r branch
fi
[ -n "$branch" ] || exit 0
path="$root/.worktrees/$branch"

if git -C "$root" show-ref --verify --quiet "refs/heads/$branch"; then
  set --
else
  git -C "$root" fetch --quiet origin 2>/dev/null || true
  base=$(git -C "$root" symbolic-ref --quiet --short refs/remotes/origin/HEAD 2>/dev/null || echo HEAD)
  set -- --base "$base"
fi

"$herdr" worktree create --cwd "$root" --branch "$branch" --path "$path" "$@" "${HERDR_WORKTREE_FOCUS:---focus}" >/dev/null \
  || fail "herdr couldn't create the worktree at $path"
