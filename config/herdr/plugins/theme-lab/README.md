# theme-lab

A herdr plugin that edits theme colors in a browser preview of herdr, then saves them to `config.toml`.

## Requirements

* herdr 0.9.5 or newer, on macOS or Linux
* Python 3.11 or newer as `python3` on herdr's `PATH`

## Install

```sh
herdr plugin link /path/to/theme-lab
```

Bind the action in herdr's `config.toml`, then run `herdr server reload-config`:

```toml
[[keys.command]]
key = "prefix+t"
type = "plugin_action"
command = "theme-lab.open"
description = "edit theme colors in the browser"
```

## Use

1. Press the key. A popup opens, and the editor opens in your browser on `localhost` (port 8765,
   or any free port if that one is taken).
2. Pick a base theme, then change colors. Click anything in the preview to jump to its color. Hover
   a color row to outline where it is used. A `•` marks a color that differs from the base.
3. Choose what to do with it:
   * Try it in Herdr: writes the theme to `config.toml` and reloads the running herdr.
   * Undo tries: puts back the theme the config had when the lab opened.
   * Copy TOML: copies the `[theme]` tables to the clipboard.
   * Save and close: writes `[theme]` and `[theme.custom]` to `config.toml` and closes the popup.
   * Close without saving: undoes any tries and closes.
4. In the popup, `q` or `Esc` also closes and undoes anything tried but not saved.

Base themes: `catppuccin`, `catppuccin-latte`, `terminal`, `tokyo-night`, `tokyo-night-day`,
`dracula`, `nord`, `gruvbox`, `gruvbox-light`, `one-dark`, `one-light`, `solarized`,
`solarized-light`, `kanagawa`, `kanagawa-lotus`, `rose-pine`, `rose-pine-dawn`, `vesper`.

A color is `#rrggbb`, or `reset` to use the terminal's own color.

The "Preview only" controls (mode, popup, status icons, tab bar, right status, terminal colors) change
the preview and are not saved.

## What it changes

Only the `[theme]` and `[theme.custom]` tables of `config.toml`. Everything else stays as it was.
Before each write the plugin runs `herdr config check`, and puts the old file back if the check
fails.

The config is `$HERDR_CONFIG_PATH`, or `$XDG_CONFIG_HOME/herdr/config.toml`, or
`~/.config/herdr/config.toml`.

## Safety

The editor's server listens on `127.0.0.1` only, and it refuses POST requests whose `Origin` is not
its own address, so other sites open in your browser cannot change your config.

## Tests

```sh
cd /path/to/theme-lab
python3 -m unittest test_theme_lab
```

## Files

* `herdr-plugin.toml`: declares the `open` action and the `ui` popup pane.
* `theme_lab.py`: the `open` and `ui` entrypoints, the web server, and the `config.toml` edits.
* `index.html`: the editor page and preview.
* `palettes.json`: the colors of each base theme.
* `test_theme_lab.py`: tests for the config edits, validation, and terminal color parsing.
