# Changelog

## 0.2.0

* The plugin's id is now `bradleyoesch.open-in`, so its action is `bradleyoesch.open-in.hint` and its config
  folder is `~/.config/herdr/plugins/config/bradleyoesch.open-in`. Unlink the old `open-in`, link the folder
  again, and update the key binding.
* Errors show as a herdr notification and in `herdr plugin log list --plugin bradleyoesch.open-in`,
  not as a traceback. This covers link clicks, the hint key, and the overlay, whose own
  output is lost when it closes. A bad `config.toml` names the file.
* A link click with no URL no longer opens the working directory in the editor.
* An editor command that fails shows its exit status and last line of output. One that
  hangs is stopped after 15 seconds. An editor that leaves its app running no longer
  holds the overlay open.
* `editor_command` placeholders are checked when the settings load: `{column}` or a stray
  `{` is an error up front, not a crash on the first click.
* An `alphabet` with fewer than two different letters is an error instead of a crash.
  Uppercase letters are lowercased.
* Moving the mouse no longer dismisses an error in the overlay before you can read it.
* The overlay restores the terminal when herdr closes it (SIGTERM, SIGHUP). Resizing it
  redraws at the new size, and a resize during a redraw can no longer crash it.
* The snapshot of the pane's text is private to the user (mode 600, unguessable name), and
  a failed open leaves none behind. Snapshots left by a crash are deleted after an hour.
* A herdr socket that doesn't answer times out after 5 seconds. A missing pane working
  directory falls back instead of failing.
* `git` runs once per folder rather than once per word on screen, and a missing or hung
  `git` no longer breaks resolving.
* Paths with non-ASCII names, such as `docs/café.md`, are marked.
* Balanced parentheses stay part of a target: `open-in 'logs(1)'` opens `logs(1)`.
* Control characters in pane text can't move the cursor, and a narrow character drawn over
  half of a wide one no longer shifts the rest of the row.
* If no path on screen exists, a notification says so and no overlay opens.
* `OPEN_IN_DRYRUN` quotes arguments, so paths with spaces are unambiguous.
* Python 3.9 and 3.10 work; they read `config.toml` with the `tomli` package, or ignore it with a warning.

## 0.1.0

Built up on 2026-12-20, before the version changed.

* A key marks the file paths in a pane, and clicking or typing a label opens that file in your
  editor, Zed by default.
* Ctrl-clicking a `file://` or `zed://` link opens it in your editor too.
* Labels default to tmux-fastcopy's alphabet, a to z.
