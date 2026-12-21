# open-in

A [herdr](https://herdr.dev) plugin that opens file paths from a pane in your editor: [Zed](https://zed.dev)
by default, or Sublime Text, VS Code, Cursor, or any editor with a command line.
Press a key and every path on screen that exists on disk is marked. Click one and it opens in your editor
at that line and column.

```text
src/lib.rs:42        <- underlined; click to open at line 42 in your editor
```

It also opens `file://` and `zed://file/` links when you Ctrl-click them.

## Requirements

* herdr 0.9.5 or newer, on macOS
* Python 3.11 or newer as `python3` on herdr's `PATH`
* Your editor's command on `PATH`: `zed` (in Zed, run `cli: install` from the command palette), `subl`, `code`, `cursor`, or your own

## Install

```sh
herdr plugin link /path/to/open-in
```

Bind the action in herdr's `config.toml`, then run `herdr server reload-config`:

```toml
[[keys.command]]
key = "prefix+shift+z"
type = "plugin_action"
command = "open-in.hint"
description = "mark file paths in the pane and open one in your editor"
```

herdr plugins cannot declare a default key, so the binding lives in herdr's own config, not the
plugin's.

## Use

1. Press the key. The focused pane is redrawn with its own colors, the other panes and their
   borders are greyed out, and each path that exists is underlined.
2. Click a path, or, if `keys` is an input (see below), type the letter shown over it.
3. Press `Esc` to close the overlay without opening anything.

A path is a token like `dir/file.ext`, `./file`, `~/file` or `/abs/file`, with an optional `:line`
or `:line:col`. Relative paths are looked up in the pane's working directory, then in that
directory's git root. Text that is not an existing file or folder (versions, URLs, words) is
ignored. A path that the pane itself wraps over two rows is not matched.

The file opens in the project for its git root, so each worktree stays its own project (for editors that take a folder argument).

## Settings

Put settings in `config.toml` in the plugin's config folder (`herdr plugin config-dir open-in`).
Every key is optional. The values below are the defaults.

```toml
editor = "zed"                 # zed | sublime (subl) | vscode (code) | cursor
# editor_command = ["myeditor", "+{line}", "{file}"]   # overrides editor
input = ["mouse"]              # "keys", "mouse", or both
mark_color = "bright-green"    # unset by default: paths keep their own color
mark_decoration = "underline"  # underline | invert | none
alphabet = "asdfghjklqwertyuiopzxcvbnm"
order = "top-down"             # top-down | bottom-up | alphabetical
```

| Setting | Meaning |
|---|---|
| `editor` | Which editor to open. `zed` runs `zed <root> <file>:<line>:<col>`, `sublime` runs `subl <file>:<line>:<col>`, `vscode` and `cursor` run `code`/`cursor <root> --goto <file>:<line>:<col>`. |
| `editor_command` | A custom command as a list. `{root}` (the file's git root, dropped outside a repo), `{file}`, `{line}`, `{col}` (both default to 1) and `{location}` (`file:line:col`) are replaced in each argument. It overrides `editor`. |
| `input` | How you pick a path. With `"keys"`, a letter is drawn over each path and typing it opens the path. With `"mouse"`, clicking opens it and hovering underlines. Letters show exactly when `"keys"` is listed. |
| `mark_color` | Recolors marked paths. A name (`green`), `bright-green` or `light-green`, a number 0 to 255, or `"#rrggbb"`. Unset keeps each path's own color. |
| `mark_decoration` | `underline`, `invert` (swap foreground and background) or `none`. Independent of `mark_color`. |
| `alphabet`, `order` | The label letters, and how they are handed out. |

Unknown settings and invalid values are rejected, and the error appears in
`herdr plugin log list --plugin open-in`.

## Link clicks

herdr sends Ctrl-click on explicit hyperlinks (OSC 8) to plugins. This plugin handles links that
start with `file://` or `zed://file/`, such as `file:///path/to/a.rs#L12C3`. Plain text paths are not
links, which is what the overlay above is for. herdr uses Ctrl rather than Command because its
captured mouse reports do not carry Command.

Try it:

```sh
printf '\e]8;;file://%s/README.md#L7\e\\Ctrl-click me\e]8;;\e\\\n' "$PWD"
```

## Command line

`open-in TARGET` does the same open from a shell, using the same `editor` setting. `TARGET` is a path, `path:line[:col]`, or a
`file://` or `zed://file/` URL.

Set `OPEN_IN_DRYRUN=1` to print the editor command instead of running it, or to a file path to
append the command there.

## How it works

* The bound key runs `hint.py open`, which reads the focused pane (with colors) and the other
  panes in its tab over herdr's socket, then opens the `ui` overlay pane.
* `hint.py ui` draws that snapshot at the same positions, finds the paths, and listens for
  mouse and key input. A pick runs the editor command.
* The overlay is a zoomed pane over the whole tab, so it redraws every pane in it. Only colors and
  text attributes are redrawn; images, hyperlinks and the cursor are not.

## Tests

```sh
python3 -m unittest -v test_open_in
```

The tests cover path parsing and resolving, the editor commands, path finding, colors, ANSI parsing,
settings validation, the overlay's drawing and hit testing, mouse and key parsing, and the manifest.
They do not start herdr or an editor.

## License and credits

`hint.py` is derived from [fastcopy](https://github.com/abhinav/tmux-fastcopy) by Abhinav Gupta
(ported to herdr by Bradley Oesch), and keeps its GPL-2.0-or-later license: see `LICENSE`. The
overlay geometry, label generation and key handling come from that port.
