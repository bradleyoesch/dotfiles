# Sourced by every zsh, also the non-interactive shells that coding agents
# start. Keep it to environment variables that those shells need.

# plannotator: no share uploads, no usage pings, no update checks (bin/update updates it)
export PLANNOTATOR_SHARE=disabled NO_ANON_PING=1 PLANNOTATOR_UPDATE_CHECK=0

# plannotator: open pages behind the current window, unless you are in the pane that
# asked. Only when the script is linked: with a missing one, no page opens at all.
if [[ -x ~/.local/bin/plannotator-open ]]; then
  export PLANNOTATOR_BROWSER=~/.local/bin/plannotator-open
fi
