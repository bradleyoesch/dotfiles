# theme-lab

A herdr plugin that edits theme colors in a browser preview of herdr, then saves them to `config.toml`.

## Requirements

* herdr 0.9.5 or newer, on macOS or Linux
* Python 3.9 or newer as `python3` on herdr's `PATH`. With 3.11 or newer, the page also warns when
  `config.toml` is not valid TOML.
* A web browser on the same machine

## Install

From GitHub:

```sh
herdr plugin install bradleyoesch/dotfiles/config/herdr/plugins/theme-lab
```

Or from a local checkout:

```sh
herdr plugin link /path/to/theme-lab
```

Bind the action in herdr's `config.toml`, then run `herdr server reload-config`:

```toml
[[keys.command]]
key = "prefix+t"
type = "plugin_action"
command = "bradleyoesch.theme-lab.open"
description = "edit theme colors in the browser"
```

## Use

1. Press the key. A popup opens, and the editor opens in your browser on `127.0.0.1` (port 8765,
   or any free port if that one is taken). If no browser opens, open the link the popup shows.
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

A color is `#rrggbb`, or `reset` to use the terminal's own color. Colors already in `config.toml` as
`rgb(r,g,b)` or a color name are kept as they are.

The "Preview only" controls (mode, popup, status icons, tab bar, right status, terminal colors) change
the preview and are not saved.

## What it changes

Only the `[theme]` and `[theme.custom]` tables of `config.toml`. Everything else stays as it was.

* It sets `name`, sets `auto_switch = false` so the chosen theme shows, and replaces the colors in
  `[theme.custom]`.
* It keeps `dark_name`, `light_name`, and the `[theme.custom.light]` and `[theme.custom.dark]`
  tables, so you can turn `auto_switch` back on later.
* Comments inside the `[theme]` tables are not kept.
* Before each write it runs `herdr config check`, and puts the old file back if the check fails.
* It writes a new file and renames it over the old one, so a crash cannot leave half a file. If
  `config.toml` is a symlink, the file it points to is replaced and the link stays.
* Before its first write, it copies `config.toml` to `config.toml.bak` in the plugin's state
  directory (`$HERDR_PLUGIN_STATE_DIR`).
* If there was no `config.toml`, trying a theme creates one, and undoing removes it again.

The config is `$HERDR_CONFIG_PATH`, or `$XDG_CONFIG_HOME/herdr/config.toml`, or
`~/.config/herdr/config.toml`.

## Safety

The editor's server listens on `127.0.0.1` only, and runs only while the popup is open.

* The popup's link has a random token after `#`. The page sends it with each request, and the
  server refuses requests without it. Opening the bare address shows an error.
* The server refuses POST requests whose `Origin` is not its own address, and any request whose
  `Host` is not `127.0.0.1` or `localhost`. Other sites open in your browser cannot change your
  config, even by pointing their own domain at `127.0.0.1`.
* It serves only the editor page, and refuses request bodies over 64 KB.

## Troubleshooting

* Nothing happens when you press the key: see the plugin's runs and errors with
  `herdr plugin log list --plugin bradleyoesch.theme-lab`.
* "close the open Herdr popup or dialog": another popup is open. Close it and press the key again.
* "bad or missing token": open the link the popup shows, with its `#token=...` part.
* "config.toml sets theme outside a [theme] table": the config uses `theme.name = ...` or
  `theme = { ... }`. Move those keys into a `[theme]` table.
* "config check failed, nothing changed": `herdr config check` found a problem. The message shows
  it. Your file is as it was.
* To get back the config from before the lab's first write, copy `config.toml.bak` from the
  plugin's state directory, usually `~/.local/state/herdr/plugins/theme-lab/`. Each session that
  writes replaces the backup.

## Uninstall

```sh
herdr plugin uninstall bradleyoesch.theme-lab
```

Then remove the `[[keys.command]]` binding from `config.toml`. The theme you saved stays in
`config.toml`; delete the `[theme]` tables to go back to herdr's default.

## Tests

```sh
cd /path/to/theme-lab
python3 -m unittest -v test_theme_lab
```

The tests cover the `config.toml` edits, color and payload checks, file writes through symlinks,
rollback when `herdr config check` fails, the web server's token, host, origin and size checks,
and the popup's close keys. They use temporary files and a fake `herdr`, so they never touch your
config or the running herdr.

## Files

* `herdr-plugin.toml`: declares the `open` action and the `ui` popup pane.
* `theme_lab.py`: the `open` and `ui` entrypoints, the web server, and the `config.toml` edits.
* `index.html`: the editor page and preview.
* `palettes.json`: the colors of each base theme.
* `test_theme_lab.py`: the tests.
* `CHANGELOG.md`: changes by version.

## License

MIT. `LICENSE` has the full text. The license covers this folder only, not the rest of the
dotfiles repo it lives in.
