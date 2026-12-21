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
* Python 3.9 or newer as `python3` on herdr's `PATH`. Reading `config.toml` needs Python 3.11, or
  the `tomli` package on 3.9 and 3.10. Without either, the file is ignored with a warning in the log.
* `git`, to find each file's project (optional)
* Your editor's command on `PATH`: `zed` (in Zed, run `cli: install` from the command palette), `subl`, `code`, `cursor`, or your own

## Install

From GitHub:

```sh
herdr plugin install bradleyoesch/dotfiles/config/herdr/plugins/open-in
```

Or from a local checkout:

```sh
herdr plugin link /path/to/open-in
```

Bind the action in herdr's `config.toml`, then run `herdr server reload-config`:

```toml
[[keys.command]]
key = "prefix+shift+o"
type = "plugin_action"
command = "bradleyoesch.open-in.hint"
description = "mark file paths in the pane and open one in your editor"
```

herdr plugins cannot declare a default key, so the binding lives in herdr's own config, not the
plugin's.

## Use

1. Press the key. The focused pane is redrawn with its own colors, the other panes and their
   borders are greyed out, and each path that exists is underlined.
2. Click a path, or, if `keys` is an input (see below), type the letter shown over it.
3. Press `Esc` to close the overlay without opening anything.

If no path on screen exists, a notification says so and no overlay opens.

A path is a token like `dir/file.ext`, `./file`, `~/file` or `/abs/file`, with an optional `:line`
or `:line:col`. Relative paths are looked up in the pane's working directory, then in that
directory's git root. Text that is not an existing file or folder (versions, URLs, words) is
ignored. A path that the pane itself wraps over two rows is not matched.

The file opens in the project for its git root, so each worktree stays its own project (for editors that take a folder argument).

## Settings

Put settings in `config.toml` in the plugin's config folder (`herdr plugin config-dir bradleyoesch.open-in`).
Every key is optional. The values below are the defaults.

```toml
editor = "zed"                 # zed | sublime (subl) | vscode (code) | cursor
# editor_command = ["myeditor", "+{line}", "{file}"]   # overrides editor
input = ["mouse"]              # "keys", "mouse", or both
mark_color = "bright-green"    # unset by default: paths keep their own color
mark_decoration = "underline"  # underline | invert | none
alphabet = "abcdefghijklmnopqrstuvwxyz"
order = "alphabetical"         # top-down | bottom-up | alphabetical
```

| Setting | Meaning |
|---|---|
| `editor` | Which editor to open. `zed` runs `zed <root> <file>:<line>:<col>`, `sublime` runs `subl <file>:<line>:<col>`, `vscode` and `cursor` run `code`/`cursor <root> --goto <file>:<line>:<col>`. |
| `editor_command` | A custom command as a list. `{root}` (the file's git root, dropped outside a repo), `{file}`, `{line}`, `{col}` (both default to 1) and `{location}` (`file:line:col`) are replaced in each argument. It overrides `editor`. |
| `input` | How you pick a path. With `"keys"`, a letter is drawn over each path and typing it opens the path. With `"mouse"`, clicking opens it and hovering underlines. Letters show exactly when `"keys"` is listed. |
| `mark_color` | Recolors marked paths. A name (`green`), `bright-green` or `light-green`, a number 0 to 255, or `"#rrggbb"`. Unset keeps each path's own color. |
| `mark_decoration` | `underline`, `invert` (swap foreground and background) or `none`. Independent of `mark_color`. |
| `alphabet`, `order` | The label letters, and how they are handed out. `alphabet` needs two or more different letters; uppercase is lowercased. |

Unknown settings, invalid values and bad TOML are rejected before the overlay opens. The error
names the file and shows as a herdr notification and in `herdr plugin log list --plugin bradleyoesch.open-in`.
An `editor_command` placeholder other than the five above, such as `{column}`, is an error too.

## Link clicks

herdr sends Ctrl-click on explicit hyperlinks (OSC 8) to plugins. This plugin handles links that
start with `file://` or `zed://file/`, such as `file:///path/to/a.rs#L12C3`. Plain text paths are not
links, which is what the overlay above is for. herdr uses Ctrl rather than Command because its
captured mouse reports do not carry Command. Link clicks reach plugins only while herdr's
`ui.mouse_capture` is on.

A link only opens a file in your editor: the editor command is run as an argument list, never
through a shell, so a link printed by a program cannot run a command. A `zed://` link other than
`zed://file/` is refused. If the link names a missing file, or the editor fails, a notification says why.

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
* The snapshot of the pane's text is written to the plugin's state folder, readable only by you,
  and deleted as soon as the overlay reads it. Snapshots left behind by a crash are deleted after an hour.
* An editor command that runs longer than 15 seconds is stopped and reported.

## Troubleshooting

* Nothing happens on the key: run `herdr plugin log list --plugin bradleyoesch.open-in --limit 5`. Each run
  shows its exit code and stderr.
* A path is not marked: it must exist under the pane's working directory or its git root, and
  fit on one row.
* The editor does not open: check that its command is on herdr's `PATH` (`zed`, `subl`, `code`,
  `cursor`). Run `OPEN_IN_DRYRUN=1 open-in path/to/file` to see the command it would run.
* Ctrl-click on a link does nothing: turn on `ui.mouse_capture` in herdr's config.

## Tests

```sh
python3 -m unittest -v test_open_in
```

The tests cover path parsing and resolving, the editor commands and their failures, path finding,
colors, ANSI parsing, settings validation, the herdr socket client, snapshot files, the overlay's
drawing and hit testing, mouse and key parsing, and the manifest. They do not start herdr or an
editor. They use only the standard library; on Python before 3.11 the tests that read TOML are skipped.

## License and credits

`hint.py` is derived from [fastcopy](https://github.com/abhinav/tmux-fastcopy) by Abhinav Gupta
(ported to herdr by Bradley Oesch), and keeps its GPL-2.0-or-later license: see `LICENSE`. The
overlay geometry, label generation and key handling come from that port. Its label algorithm is a
port of [go.abhg.dev/algorithm/huffman](https://github.com/abhinav/huffman-go), under the BSD
3-Clause license in `LICENSE.huffman-go`.
