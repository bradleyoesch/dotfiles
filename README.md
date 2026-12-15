# dotfiles

These them there them dotfiles.

1. [Run setup](#setup)
2. [Restart](#restart)
3. [Set up applications](#applications)
4. [Set up work stuff](#work)

## Setup

Fresh machine, one command. Installs Xcode Command Line Tools, Homebrew, and
git, clones this repo, then runs setup:

```bash
curl -fsSL https://raw.githubusercontent.com/bradleyoesch/dotfiles/main/bin/bootstrap | bash
```

Or clone it yourself and run bootstrap, e.g. to read it first. Keep the clone
at `~/bradleyoesch/dotfiles`, since bootstrap expects it there:

```bash
git clone https://github.com/bradleyoesch/dotfiles.git ~/bradleyoesch/dotfiles
cd ~/bradleyoesch/dotfiles
./bin/bootstrap
```

After the first run, use `bin/setup` to re-apply everything.

### Scripts

* `bin/bootstrap` — fresh-machine entry: Xcode CLT, Homebrew, git, clone, then setup
* `bin/setup` — full machine setup: packages, symlinks, app config. Idempotent
* `bin/install` — symlinks only (dotbot)
* `bin/update` — update brew, node, npm globals, editor plugins
* `bin/doctor` — read-only health check

### macOS settings

`bin/setup` applies Dock, Finder, screenshot, trackpad, keyboard shortcut, app
shortcut, and Night Shift schedule settings from
[`config/macos/defaults.sh`](config/macos/defaults.sh).
To see which settings differ without changing anything:

```bash
./config/macos/defaults.sh --check
```

## Restart

Log out and back in, or restart, so the new shell config, scroll direction, and
tap to click take effect.

## Applications

`bin/setup` installs apps and loads the settings it can. The rest needs manual
steps, like logging in, importing settings, or setting hotkeys.

Open the Applications folder and launch every newly installed app once. The
first launch lets each app finish installing and ask for macOS permissions
like Accessibility, Screen Recording, Microphone, and Notifications. Grant them
as each app asks.

```bash
open /Applications
```

Then follow each app's section below.

### Claude Code

Run `/tui default` once to switch to the classic renderer. It saves
`"tui": "default"` to `~/.claude/settings.json`, which this repo doesn't track.

Fullscreen mode draws on the terminal's alternate screen, which has no tmux
scrollback. Copy mode then stops at one screen of text, so scrolling up in tmux
can't reach earlier parts of the session. The classic renderer writes into
normal scrollback, which the tmux wheel bindings in
[`config/tmux/.tmux.conf`](config/tmux/.tmux.conf) scroll through.

### Codex

Codex doesn't support including a separate TOML snippet. The app also writes
other settings to `~/.codex/config.toml`, so keep that file outside this repo.

To restore the tracked status line:

* Open `config/codex/tui.toml` and `~/.codex/config.toml`.
* If `[tui]` exists, copy the two settings under that heading and replace matching settings.
* Otherwise, append the complete contents of `config/codex/tui.toml`.
* Restart Codex.

### FileZilla

Download and set up: https://filezilla-project.org/download.php?platform=osx

Add ssh key:
1. `ssh-keygen`
1. [Copy the key manually](https://www.digitalocean.com/community/tutorials/how-to-set-up-ssh-keys-on-ubuntu-20-04#copying-the-public-key-manually) into your droplet
1. Add ssh key manually, since filezilla expects a specific format

### Google Chrome

Deliberately not in the Brewfile. MDM and Chrome's own updater relocate the app,
so brew ends up tracking a path that no longer exists. Install it by hand if you
want brew to manage it anyway:

```bash
brew install --cask google-chrome
```

Add `--force` when Chrome is already in `/Applications`, since brew won't
overwrite an app it didn't put there. To hand it back to MDM later, drop the
Caskroom entry rather than running `brew uninstall --cask`, which deletes the app
itself:

```bash
rm -rf "$(brew --caskroom)/google-chrome"
```

Set up google account

#### Extensions

- Hover Zoom+ - import settings from [`config/chrome/hoverzoom.json`](config/chrome/hoverzoom.json)
  - To export: Extension Icon > Options > Advanced > Export
  - `pbpaste | jq -S '.' > config/chrome/hoverzoom.json`
- LastPass - log in
- RedditEnhancementSuite - import settings from Google Drive
- Stylebot - import settings from [`config/chrome/stylebot.json`](config/chrome/stylebot.json)
  - To export: Extension Icon > Sync > Export
  - `jq -S '.' ~/Downloads/stylebot_backup.json > config/chrome/stylebot.json`
- uBlock Origin Lite - import settings from [`config/chrome/ublock.json`](config/chrome/ublock.json)
  - `jq -S '.' ~/Downloads/my-ubol-settings.json > config/chrome/ublock.json`

#### Apps

- Postman - log in with Google

### iTerm2

Settings load automatically, `bin/setup` points iTerm2 at the custom prefs
folder ([`config/iterm2/`](config/iterm2/)).

iTerm2 reads [`com.googlecode.iterm2.plist`](config/iterm2/com.googlecode.iterm2.plist)
when it starts. To change a setting, either:

* change it in iTerm2, then save it to the folder with
  `Settings > General > Settings > Save Now`, or
* edit the plist, then quit and reopen iTerm2.

Commit the plist after either one.

The plist holds these settings that the rest of the setup depends on:

* `EnableAPIServer` turns on the Python API, which the Control Center sidebar
  uses. Its script lives in the work repository (`upkeep-agent`, `bin/sidebar`),
  not here.
* `ToolbeltTools` shows the `Control Center` tool in the toolbelt.
* `NSUserKeyEquivalents` moves `View > Toolbelt > Show Toolbelt` from
  `cmd + shift + b` to `cmd + shift + c`, which opens the sidebar. This
  replaces the menu item's own shortcut, and takes Copy Mode's. Copy Mode stays in
  the Edit menu.

Set global hotkey:
``Preferences > Keys > Hotkey > cmd + opt + ` ``

### Rectangle

Import settings from [`config/rectangle/config.json`](config/rectangle/config.json)
- `cmd + space > Rectangle > App Settings > Import Config`

### Shortcuts

`bin/setup` imports each shortcut in [`config/shortcuts/`](config/shortcuts/)
when you're signed into iCloud, which signing needs. Click Add Shortcut when
each one opens. Without iCloud, create them by hand:

- Toggle Night Shift: one Set Night Shift action, set to Toggle. The Karabiner
  chord `] + \` pressed twice runs it, so the name must match exactly.

`bin/doctor` checks that each shortcut is installed.

### Spokenly

Settings don't sync, so set them by hand:

- Recording Display: Notch
- Shortcuts
  - Recording Shortcut: Double Tap Right Option
- Text Handling
  - Smart paragraphs: on
- General
  - Launch at login: on
  - Show in Dock: off
  - Show in Status Bar: on

### Spotify

Log in with Facebook, double check settings

### Sublime Text

Settings and the `subl` command are set up automatically. Packages need
Package Control, which you install by hand:

1. `cmd + shift + P > Install Package Control`
1. Restart Sublime. Package Control installs every package listed in
   `installed_packages` in
   [`config/sublime/Package Control.sublime-settings`](config/sublime/Package%20Control.sublime-settings)

If the theme looks broken, reinstall it:

- `cmd + ,` for preferences
- visit https://monokai.pro/sublime-text to install (may be under `Monokai+`)
- `cmd + shift + P > Monokai Pro: select theme` to apply

### Transmission

Download and set up: https://transmissionbt.com/download.html

### VLC

Settings load automatically, `bin/setup` runs the import. To capture changes you make in VLC back into the repo:

* `./config/vlc/sync.sh export`

## Work

This repo doesn't track work config. Carry these over from the old machine by
hand:

* Env vars
* Local gitignored files
* Repos with unpushed branches
* Migrate agents from `~/Library/LaunchAgents`
* AI agent installs, key setup, plugins, disable unused skills
* `.agents` — set up and track agents config
* `agent-zero` — set up agent-zero
* `vli` - set up cli

## Contents

To view all relevant files and directories in this repo, run `tree`:

```bash
tree -aI 'dotbot*|.git|.gitmodules'
```

## Credits

Many thanks to the [dotfiles community](https://dotfiles.github.io).
