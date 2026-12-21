# fastcopy

A herdr plugin that ports [tmux-fastcopy](https://github.com/abhinav/tmux-fastcopy).
Press the key and it labels the git hashes, paths, IP addresses, and other text
you might copy in the focused pane. Type a label to copy that text.

## Use

1. Press `prefix+f`.
2. Type the red label next to the text you want.
   * Typing the label in uppercase runs `shift_action` instead of `action`.
3. To pick several items, press `Tab`, type each label, then press `Tab` or `Enter`.
   * Typing a picked label again unpicks it.
   * The picks are joined with spaces.
4. Press `Esc` or `ctrl+c` to quit without copying.

If the pane has nothing to label, a notification says so and no overlay opens.

## Requirements

* herdr 0.9.5 or newer, on macOS or Linux.
* `python3` on herdr's `PATH`: Python 3.11 or newer, or Python 3.9 or 3.10 with
  the [tomli](https://pypi.org/project/tomli/) package. Without one of those,
  the plugin runs with the default settings and can't read `config.toml`.
  The plugin uses only the standard library otherwise.
* A clipboard command for the default action: `pbcopy` (macOS), or `wl-copy`,
  `xclip`, or `xsel` (Linux).

## Install

From GitHub:

```sh
herdr plugin install bradleyoesch/dotfiles/config/herdr/plugins/fastcopy
```

Or from a local checkout:

```sh
herdr plugin link /path/to/fastcopy
```

Then bind the action in herdr's `config.toml`:

```toml
[[keys.command]]
key = "prefix+f"
type = "plugin_action"
command = "bradleyoesch.fastcopy.open"
```

## Configure

Put settings in `config.toml` in the plugin's config folder. Run
`herdr plugin config-dir bradleyoesch.fastcopy` to print that folder. Every key is optional.

| Key | Default | What it does |
| --- | --- | --- |
| `action` | `pbcopy`, else `wl-copy`, `xclip`, or `xsel` | Command that gets the selection |
| `shift_action` | none | Command for a label typed in uppercase |
| `alphabet` | `abcdefghijklmnopqrstuvwxyz` | Letters used for labels |
| `order` | `"alphabetical"` | Which text gets which label |
| `[regex]` | tmux-fastcopy's regexes | Regexes that pick the text to label |

```toml
# Command that gets the selection. {} is replaced by the selection; without {},
# the selection goes to the command's stdin. Default: pbcopy, else wl-copy,
# xclip, or xsel, whichever is installed.
action = "pbcopy"

# Command for a label typed in uppercase. Default: none.
# Commands don't run in a shell, so start one to use environment variables.
# This one types the selection into the pane:
shift_action = '''sh -c 'herdr pane send-text "$FASTCOPY_TARGET_PANE_ID" "$1"' sh {}'''

# Letters used for labels. Default: a to z.
alphabet = "asdfghjkl"

# Which text gets which label. Default: "alphabetical", tmux-fastcopy's order.
#   "top-down": a, b, c, ... in reading order, by each text's first appearance.
#   "bottom-up": the same from the bottom right, by each text's last appearance.
#   "alphabetical": tmux-fastcopy's order. Sort the texts, then give the
#   shortest labels to the texts that appear most often.
order = "top-down"

[regex]
# Add a regex, or override a default by its name. A capturing group copies
# only the first group. An empty string removes a default.
phab-diff = '\bD\d{3,}\b'
isodate = ''
```

The defaults are tmux-fastcopy's: `ipv4`, `gitsha`, `hexaddr`, `hexcolor`,
`int`, `path`, `uuid`, and `isodate`. Write regexes in TOML literal strings
(`'...'`) so backslashes stay single. Python's `re` runs them, and the plugin
translates Go's mid-pattern flags such as `\b(?i)0x` into a form Python accepts.

Actions run in the target pane's folder. An action that runs longer than 10
seconds is stopped. Its stdin is the selection when it has no `{}`, and empty
when it has one. Actions get these environment variables:

* `FASTCOPY_REGEX_NAME`: the names of the regexes that matched, separated by spaces.
* `FASTCOPY_TARGET_PANE_ID`: the herdr ID of the pane the text came from.

## Behavior shared with tmux-fastcopy

* The same default regexes, and the same rule for overlapping matches: the
  match that starts first wins, then the longest.
* Repeated text shares one label, and no label is the start of another.
* With `order = "alphabetical"`, the same labels as tmux-fastcopy for the same
  screen (the same Huffman code and tie order).
* The same colors: green matches, red labels, a yellow typed prefix, and gray
  matches that no longer fit what you typed.
* The same `action` and `shift_action` format, with `{}` or stdin.

## Differences from tmux-fastcopy

* tmux-fastcopy swaps its own pane into the target pane's place. herdr can't
  swap panes across tabs, so this plugin opens a zoomed overlay over the whole
  tab instead. It redraws the other panes dimmed, with herdr's borders, so the
  target pane's text stays where it was.
  * In a tab with only one pane, the overlay's border takes one row and column
    on each side, so the text moves by one cell and the oldest rows are dropped.
* It reads herdr's `[ui]` border settings to work out where each pane's text
  sits. A herdr version that draws borders differently can misplace the text.
* It shows plain text without the pane's colors, like tmux-fastcopy.
* Labels go in reading order by default. tmux-fastcopy has no setting for
  this; set `order = "alphabetical"` for its order.
* Settings come from a TOML file, not tmux options.

## How it works

`fastcopy.py open` is the plugin action. Before the overlay opens, it:

1. Reads the tab layout. Opening the overlay splits the target pane, and herdr
   reports the split rects until the overlay closes.
2. Reads the visible text of the target pane and the other panes in the tab.
   It sends these requests over herdr's socket API, where each one takes well
   under a millisecond; each `herdr` CLI call takes about 25 ms.
3. Renders the overlay's first frame and saves it, with the snapshot, in the
   plugin's state folder.
4. Opens the `ui` overlay.

The overlay's command prints the saved frame with `cat` before Python starts,
so the overlay doesn't appear blank. `fastcopy.py ui` then loads the snapshot,
deletes the saved files, draws the same frame, and handles the keys. The split
doesn't resize the target pane's terminal, so its text stays the same.

## Troubleshooting

* **Nothing happens on `prefix+f`.** Check the action's last runs. Each one
  shows its exit code and stderr:

  ```sh
  herdr plugin log list --plugin bradleyoesch.fastcopy --limit 5
  ```

  A bad setting in `config.toml` also shows up as a notification that names
  the file and the key.
* **The overlay shows an error at the bottom.** The action failed or isn't set.
  The message has the command's exit code and its first output. Press any key to
  close the overlay. On Linux, install `wl-copy`, `xclip`, or `xsel`, or set
  `action`.
* **The labels sit one cell off from the text.** The plugin reads herdr's
  `[ui]` border settings. If herdr's `config.toml` can't be read, it assumes the
  defaults and says why in the log above.

## Test

```sh
python3 -m unittest -v test_fastcopy
```

The tests use only the standard library. The label tests use the expected
labels from the upstream Huffman and tmux-fastcopy tests. On Python 3.9 and
3.10 without tomli, the tests that read TOML are skipped.

## License

This plugin is a Python translation of
[tmux-fastcopy](https://github.com/abhinav/tmux-fastcopy), Copyright (C) 2023
Abhinav Gupta, so it uses the same license: GPL-2.0-or-later. `LICENSE` has
the full text. The license covers this folder only, not the rest of the
dotfiles repo.

The label generation is a port of
[huffman-go](https://github.com/abhinav/huffman-go), Copyright (c) 2024 Abhinav
Gupta, under the BSD 3-Clause License. `LICENSE.huffman-go` has its notice.
