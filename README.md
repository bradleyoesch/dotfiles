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

## Colors

Three settings color the terminal: the iTerm2 profile, the Herdr theme, and the
Claude Code theme. Each lives in its own file, and none of them reads the
others. To change a color everywhere, change it in each place the table below
lists.

How the colors reach the screen:

* The iTerm2 profile sets the background, the text color, and the 16 ANSI colors.
* Herdr asks iTerm2 for those colors and passes them to the programs in its panes.
  * Herdr asks again only when a client attaches or the window resizes.
* The Herdr theme colors only Herdr's own sidebar, tab bar, pane borders, and popups.
* The Claude Code theme sets its own colors and ignores the ANSI colors.
  * Its base preset, `dark`, has fixed colors for everything the theme doesn't set.

The current palette is One Dark with these changes:

| Color | Hex | Herdr `[theme.custom]` | Claude `overrides` | Elsewhere |
|---|---|---|---|---|
| Blue | `#64aae3` | `accent`, `mauve`, `blue` | `planMode`, `permission`, `suggestion`, `remember`, `autoAccept`, `merged`, and the shimmer pairs | iTerm2 bright blue (ANSI 12) |
| Grey | `#788191` | `overlay0`, `green` | `claude`, `claudeShimmer`, `inactive`, `promptBorder` | |
| Text | `#abb2bf` | One Dark's own `text` | `text` | |
| Yellow | `#d4c58c` | `yellow` | `warning` | `$rang` in Herdr's `[ui.sidebar]` rows |
| Red | `#d36f77` | `red` | `error` | |
| Green | `#6fc388` | `teal` | `success` | |
| Panel | `#313640` | `panel_bg`, `selection_bg` | `userMessageBackground` | |

### Herdr

The theme is the `[theme]` and `[theme.custom]` tables in
[`config/herdr/config.toml`](config/herdr/config.toml). `name` picks a built-in
theme, and `[theme.custom]` overrides its colors.

To change it, either:

* press `prefix+t` to open the theme lab plugin
  (`herdr-plugins/theme-lab` in the prototypes repo). It
  previews Herdr in the browser, can try a theme in the running Herdr, and
  saves to `config.toml`. Closing without saving undoes what it tried, or
* edit `config.toml`, then run `herdr server reload-config` (`prefix+shift+r`).

Colors in the `[ui.sidebar]` rows must be hex values, so they can't name a theme
color:

* `$bell` sets no color, so it uses the row's muted theme color.
* `$rang` copies the theme's yellow. Update it when you change `yellow`.

### iTerm2

The colors are the `Ansi 0 Color` to `Ansi 15 Color`, `Background Color`, and
`Foreground Color` entries of the `Bradley` profile in
[`config/iterm2/com.googlecode.iterm2.plist`](config/iterm2/com.googlecode.iterm2.plist).
The profile doesn't use the `monokai-bradley` color preset in the same file or
[`config/iterm2/monokai-bradley.itermcolors`](config/iterm2/monokai-bradley.itermcolors).

To change a color, either:

* change it in `Settings > Profiles > Bradley > Colors`, which applies right
  away, then save it to the folder with `Settings > General > Settings > Save Now`, or
* edit the plist, then quit and reopen iTerm2. If iTerm2 asks to save settings
  when it quits, say no, or it writes the old value back.

Resize the window or reattach Herdr afterward so Herdr picks up the new colors.

### Claude Code

The theme is `~/.agents/claude/themes/herdr-one-dark.json`, in the `~/.agents`
repo, which links `~/.claude/themes` to that folder. Pick it with `/theme`.

* Claude Code reloads the file when it changes. Text it already printed keeps
  its old colors.
* The theme sets the six `diff*` colors. They are the green and red above,
  mixed into the `#171717` terminal background.
* The color names are in the
  [color token reference](https://code.claude.com/docs/en/terminal-config.md).
  The `/theme` editor (`Ctrl+E` on a custom theme) previews each one.
* Inline code ignores the theme file because of a Claude Code bug
  ([#73837](https://github.com/anthropics/claude-code/issues/73837)). It uses
  the base preset's `permission` color, which for `dark` is lavender `#b1b9f9`.
  * With the `dark-ansi` base, inline code uses iTerm2's bright blue (ANSI 12)
    instead. Every other color the theme doesn't set then also comes from
    iTerm2's ANSI colors.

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
* `vli` - clone prototypes and follow `cli/vli/README.md`
* herdr plugins - clone prototypes and follow `herdr-plugins/README.md`

## Contents

To view all relevant files and directories in this repo, run `tree`:

```bash
tree -aI 'dotbot*|.git|.gitmodules'
```

## Credits

Many thanks to the [dotfiles community](https://dotfiles.github.io).
