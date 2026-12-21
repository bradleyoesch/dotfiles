# Changelog

## 0.2.0

* The plugin's id is now `bradleyoesch.bell`, so its action is `bradleyoesch.bell.toggle` and its config
  folder is `~/.config/herdr/plugins/config/bradleyoesch.bell`. Unlink the old `bell`, link the folder
  again, and update the key binding.
* Licensed under MIT.
* A pane's bell turns off when the pane closes. Before, its loop waited on the closed pane forever.
* A sound command that fails, or a missing sound file, no longer turns the bell off after its first ring.
* A PID file left by a loop that was killed outright no longer counts as a bell that's on. Toggling
  the bell could kill the unrelated process that got the PID.
* `bell-pane.sh --on` and `--off` set the bell's state instead of toggling it. `--help` prints the usage.
* `bell-pane.sh` rejects unknown options and pane IDs that aren't safe in a file name, with exit 2.
* Toggling a pane with no agent shows a notification instead of doing nothing.
* Without `TMPDIR`, the state folder is per user: `/tmp/herdr-bell-<uid>`.
* The sound plays in the background, so a long sound doesn't miss the next turn.

## 0.1.0

Built up from 2026-12-14 to 2026-12-20, before the version changed.

* 2026-12-14: A key toggles a bell for one pane. It plays a sound each time the pane's agent finishes a
  turn or needs input, and shows a note on the agent's sidebar row.
* 2026-12-15: The workspace's sidebar row shows the note too, while any of its panes has a bell.
* 2026-12-16: The note turns yellow when the bell rings, and stays yellow until you switch to the
  workspace. The bell stays quiet while you're already watching the workspace.
* 2026-12-16: The plugin rings once for any agent that blocks on an approval or question, through
  the `pane.agent_status_changed` event.
* 2026-12-20: Settings for the sound, the command that plays it, the icon, how long the yellow note
  lasts, and the terminal app, in the plugin's `config.toml`. A README, and tests.
* 2026-12-20: `bell-pane.sh` moved into the plugin's folder.
