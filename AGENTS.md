# AGENTS.md

Guidance for AI coding agents working in this dotfiles repo.

## Project overview

Personal macOS dotfiles. Symlinks are managed by dotbot via
`install.conf.yaml`. Machine setup runs through `bin/setup`. Package sets are
declared as data (`config/brew/Brewfile`, `config/npm/global-packages`) and
looped over, not hand-installed.

## Layout

* `bin/` — verbs: `bootstrap`, `setup`, `install`, `update`, `doctor`, plus shared `lib.sh`
* `config/` — all tracked configs, one dir per tool/app (zsh, git, iTerm2, Sublime, …) plus package manifests (brew, npm)
* `install.conf.yaml` — dotbot symlink + setup declarations
* `docs/` — planning and design notes

zsh config is split into files under `config/zsh/`, symlinked into
`~/.config/dotfiles/`, and sourced from `~/.zshrc`.

## Setup commands

* Fresh machine (Xcode CLT, brew, git, clone, setup): `bin/bootstrap`
* Full machine setup: `bin/setup`
* Symlinks only: `bin/install`
* Update managed tools: `bin/update`
* Health check: `bin/doctor`

## Conventions

* Everything must be idempotent. Check-before-acting; re-running any script is safe.
* Declare packages as data in `config/` manifests, then loop. Don't hand-write install lines.
* New symlinks go in `install.conf.yaml`, not ad-hoc `ln` calls.
* New tools go in the `Brewfile`, sorted within their section (brews, then casks).
* Track package/extension *lists*, not the files those packages generate. When
  you install one, add it to the matching list:
  * brew — `Brewfile`
  * npm globals — `config/npm/global-packages` (also symlinked as nvm's `default-packages`, so new node versions get them)
  * Sublime — `installed_packages` in Package Control settings
  * Zed — `auto_install_extensions` in `config/zed/settings.json`
* Match the existing shell style in `bin/setup` (`info`/`success` helpers from `bin/lib.sh`, guard clauses).
* `bin/doctor` derives package and symlink checks from the `Brewfile` and
  `install.conf.yaml`. Adding a bespoke `bin/setup` step means adding a matching
  check to the "bespoke steps" section of `bin/doctor` by hand.
* Karabiner doesn't auto-reload `config/karabiner/karabiner.json`. It watches
  `~/.config/karabiner/`, so writing through the dotbot symlink fires no event there and
  the daemon can keep running a stale config for weeks.
  * Restart it after editing: `bin/restart-karabiner`. `bin/install` already runs it.
  * To switch a rule on and off, give it a variable condition and flip the
    variable with `set_variable` or `karabiner_cli --set-variables`, as
    `bin/toggle-arrow-keys` does. Editing the file would leave a change to commit
    after every toggle.
  * Nothing gets logged on reload, so confirm with the restarted process's start time.
  * Lint rules before restarting: `karabiner_cli --lint-complex-modifications` on a file shaped `{"title": ..., "rules": [...]}`. It catches bad key codes, not just bad JSON.

## Commit guidelines

* Scope commits tightly. One concern per commit, don't sweep unrelated changes in.
