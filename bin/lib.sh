#!/bin/bash
# Shared helpers for the bin/ scripts. Source this, don't execute it.
# printf renders the color escapes in both zsh and bash.

# Emit color only to a real terminal; honor the NO_COLOR convention.
if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
  BOLD=$'\033[1m'; GREEN=$'\033[1;32m'; RED=$'\033[1;31m'; CYAN=$'\033[0;36m'; RESET=$'\033[0m'
else
  BOLD=''; GREEN=''; RED=''; CYAN=''; RESET=''
fi

info()    { printf "${CYAN}>>>>> %s <<<<<${RESET}\n" "$1"; }        # step starting
success() { printf "${GREEN}>>>>> %s <<<<<${RESET}\n" "$1"; }       # step done
error()   { printf "${RED}>>>>> %s <<<<<${RESET}\n" "$1" >&2; }      # error, to stderr

# A running tmux server keeps its old config and plugins until ~/.tmux.conf is
# re-sourced. Does nothing when no server is running.
reload_tmux() {
  tmux has-session 2>/dev/null || return 0
  if tmux source-file ~/.tmux.conf; then
    success "Reloaded tmux config"
  else
    error "Couldn't reload tmux config. Run: tmux source-file ~/.tmux.conf"
  fi
}

# Same for a running herdr server and ~/.config/herdr/config.toml.
reload_herdr() {
  command -v herdr &>/dev/null || return 0
  herdr status server 2>/dev/null | grep -q '^status: running' || return 0
  if herdr server reload-config >/dev/null; then
    success "Reloaded herdr config"
  else
    error "Couldn't reload herdr config. Run: herdr server reload-config"
  fi
}
