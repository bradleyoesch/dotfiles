# ~~~ zsh setup ~~~
# Plain-zsh replacement for oh-my-zsh. Ports the pieces we actually used;
# the prompt lives separately in .zshrc.prompt.

# completion
# brew shellenv prepends to fpath and exports FPATH, and runs in every login
# shell, so nested shells (tmux panes) pile up copies. Keep only the first.
typeset -U fpath
autoload -Uz compinit && compinit
zstyle ':completion:*' matcher-list 'm:{a-zA-Z}={A-Za-z}'   # case-insensitive
zstyle ':completion:*' menu select
zstyle ':completion:*' list-colors ''

# options (curated oh-my-zsh defaults). NO share_history, it pulls other panes'
# commands into running shells. INC_APPEND_HISTORY writes each command as it
# runs, so new shells see it without changing shells that are already open.
setopt AUTO_CD
setopt AUTO_PUSHD PUSHD_IGNORE_DUPS
setopt EXTENDED_HISTORY HIST_IGNORE_DUPS HIST_IGNORE_SPACE HIST_VERIFY HIST_REDUCE_BLANKS INC_APPEND_HISTORY
setopt INTERACTIVE_COMMENTS
HISTFILE=~/.zsh_history
HISTSIZE=50000
SAVEHIST=50000

# autojump (brew): provides `j`
[ -f /opt/homebrew/etc/profile.d/autojump.sh ] && source /opt/homebrew/etc/profile.d/autojump.sh

# per-directory-history: command history scoped to the current directory
source ~/.config/dotfiles/plugins/per-directory-history.zsh

# zsh UX plugins (brew), order matters
source /opt/homebrew/share/zsh-autosuggestions/zsh-autosuggestions.zsh
source /opt/homebrew/share/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh
source /opt/homebrew/share/zsh-history-substring-search/zsh-history-substring-search.zsh
bindkey '^[OA' history-substring-search-up
bindkey '^[OB' history-substring-search-down

# WORDCHARS lists punctuation treated as part of a word (for word movement and
# deletion). This is zsh's default minus _ - . /, so those all break
# (snake_case, kebab-case, file.ext, path/seg all split); = and the rest stay.
WORDCHARS='*?[]~=&;!#$%^(){}<>'

# Option+Left/Right word movement. Needs iTerm2 "Option Key Sends: Esc+", which
# makes ⌥← send ^[^[[D and ⌥→ send ^[^[[C (not bound by default). The ^[[1;3x
# forms cover terminals that send option as a CSI modifier instead.
bindkey '^[^[[C' forward-word
bindkey '^[^[[D' backward-word
bindkey '^[[1;3C' forward-word
bindkey '^[[1;3D' backward-word
