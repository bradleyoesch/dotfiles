# Changelog

## 0.2.0

* The plugin's id is now `bradleyoesch.fastcopy`, so its action is `bradleyoesch.fastcopy.open` and its config
  folder is `~/.config/herdr/plugins/config/bradleyoesch.fastcopy`. Unlink the old `fastcopy`, link the folder
  again, and update the key binding.
* Errors show as a herdr notification and in `herdr plugin log list --plugin bradleyoesch.fastcopy`,
  not as a traceback. A bad `config.toml` names the file and the key, and wrong types
  such as `alphabet = 5` or unbalanced quotes in `action` are caught before the overlay opens.
* The default action on Linux, `xclip` or `xsel`, no longer hangs the overlay. Their
  background child held the output pipe open.
* An action that runs longer than 10 seconds is stopped. An action with `{}` gets empty
  stdin instead of the overlay's terminal.
* With no clipboard command installed and no `action` set, picking a label shows an error
  instead of doing nothing.
* The snapshot of the pane's text is private to the user (mode 600, unguessable name).
  Snapshots left by a crash are deleted after an hour, and a failed open leaves none.
* The overlay no longer spins at full CPU when its terminal closes.
* Resizing the overlay redraws it cleared and clipped to the new size. A resize during a
  redraw no longer crashes it.
* Text that holds tabs or escape characters can't move the cursor or restyle the terminal.
  A narrow character drawn over half of a wide one no longer shifts the rest of the row.
* A regex that can match empty text, like `\d*`, no longer labels empty text. A leading
  `(?U)` compiles.
* An uppercase `alphabet` works: it's lowercased, since uppercase means shift.
* A herdr socket that doesn't answer times out after 5 seconds instead of hanging the action.
* If the pane has nothing to label, a notification says so and no overlay opens.
* Python 3.9 and 3.10 can read `config.toml` with the tomli package.

## 0.1.0

Built up from 2026-12-15 to 2026-12-20, before the version changed.

* 2026-12-15: A port of tmux-fastcopy: a key labels the text in a pane, and typing a label copies
  that text. Licensed under GPL-2.0-or-later, like tmux-fastcopy.
* 2026-12-20: Labels default to tmux-fastcopy's alphabet, a to z.
