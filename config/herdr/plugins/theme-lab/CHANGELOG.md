# Changelog

## 0.2.0

* The plugin's id is now `bradleyoesch.theme-lab`, so its action is `bradleyoesch.theme-lab.open` and its config
  folder is `~/.config/herdr/plugins/config/bradleyoesch.theme-lab`. Unlink the old `theme-lab`, link the folder
  again, and update the key binding.
* Licensed under MIT.
* The editor's link has a per-session token, and the server refuses requests without it or with
  another `Host`. The link uses `127.0.0.1` instead of `localhost`, so saved preview settings reset
  once.
* Writes replace `config.toml` in one step, keep its mode, and follow a symlink to the real file.
* Keeps `dark_name`, `light_name`, `[theme.custom.light]` and `[theme.custom.dark]` when it writes.
  Before, saving deleted them, and a config with those tables could not be tried or saved.
* Accepts `rgb(r,g,b)` and named colors already in `config.toml`.
* Backs up `config.toml` to the plugin's state directory before the first write.
* Works without `config.toml`: trying a theme creates it, undoing removes it.
* Puts the file back when `herdr` is missing or times out during `herdr config check`.
* Writes one theme at a time when the page sends requests quickly.
* Explains a config that sets `theme.name = ...` outside a `[theme]` table, or is not valid TOML,
  instead of failing.
* The popup exits when its terminal closes, undoes tries even when Herdr signals twice, and shows
  the link when no browser can open.
* Runs on Python 3.9 and newer.

## 0.1.0

Built up from 2026-12-17 to 2026-12-20, before the version changed.

* 2026-12-17: A key opens a browser preview of Herdr's sidebar and panes. You can edit the theme's
  colors there, try them in Herdr, and save them to `config.toml`.
* 2026-12-17: The preview draws the bell plugin's sidebar notes in the theme's colors.
* 2026-12-20: A README.
