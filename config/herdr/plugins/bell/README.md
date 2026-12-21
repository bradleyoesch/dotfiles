# bell

A herdr plugin that rings a bell whenever an agent in any workspace blocks on an approval or question.
It plays Submarine and shows a yellow `♪` on the agent's sidebar row and its workspace's row.
It also has an action that turns a bell on for one pane, which then rings when that pane's agent
finishes a turn too.

## Requirements

* herdr 0.9.5 or newer, on macOS

## Install

```sh
herdr plugin link /path/to/bell
```

Ringing for blocked agents needs no key. herdr runs the plugin on every
`pane.agent_status_changed` event, so nothing stays running between events. The per-pane bell
needs a key: see [Toggle a bell per pane](#toggle-a-bell-per-pane).

## Behavior

* Only the `blocked` status rings. Other status changes do nothing.
* The yellow `♪` stays until you switch to that workspace in your terminal app, or 600 seconds pass.
* It stays quiet while you are already watching: your terminal app is the front app and the pane's
  workspace is focused.
* A pane whose own bell is on (`prefix+shift+b`) rings through its own loop, so the plugin skips it.
* A newer ring for the same pane replaces the older one.

The sidebar shows the `♪` through the `$rang` token in the `[ui.sidebar.agents]` and
`[ui.sidebar.spaces]` rows of `config.toml`.

## Settings

Settings are optional, and live in `config.toml` in the plugin's config directory
(`herdr plugin config-dir bell`, `~/.config/herdr/plugins/config/bell/` by default). In these
dotfiles it is linked to `config/herdr/bell.toml`.

| Key | Default | What it does |
| --- | --- | --- |
| `sound` | `/System/Library/Sounds/Submarine.aiff` | Sound file to play. `~/` works. |
| `command` | `afplay` | Command that plays it, run as `command sound-file`. |
| `icon` | `♪` | Sidebar icon, for both the grey bell and the yellow one. |
| `rang_seconds` | `600` | How long the yellow bell lasts if you never look. |
| `terminal` | `com.googlecode.iterm2` | Bundle ID of the terminal app that runs herdr. |

```toml
sound = "~/sounds/ping.aiff"
icon = "!"
rang_seconds = 120
```

A missing, empty or invalid value (such as a non-numeric `rang_seconds`) uses the default. Values
are single-line `key = "text"` or `key = 120`, with `#` comments allowed. Nothing else in TOML is
parsed, because `bell-pane.sh` reads the file with `sed`.

The environment variables `HERDR_BELL_CMD` and `HERDR_BELL_TERMINAL` override `command` and
`terminal`, for testing. Set them in the environment herdr's server runs in. `HERDR_BELL_CONFIG`
points at a different config file.

## Sidebar icon

The `♪` shows only if a row in herdr's `config.toml` names the tokens. Without them the sound still
plays, and there is no icon. `bell-pane.sh` sets two tokens:

* `$bell`: the grey icon, while a pane's bell is on.
* `$rang`: the yellow icon, for `rang_seconds` after it rings.

Add them to the agent rows, and to the workspace rows if you want the icon there too:

```toml
[ui.sidebar.agents]
rows = [["state_icon", "workspace", "tab"], ["$rang", "$bell", "terminal_title_stripped"]]

[ui.sidebar.spaces]
rows = [["$rang", "$bell", "state_icon", "workspace"], ["branch"]]
```

These tables are herdr's, so they can't live in the plugin's `config.toml`. The grey `$bell` token
has no color, so it takes the theme's muted text color. To color `$rang`, give it an `fg` in `#rrggbb`
form:

```toml
{ token = "$rang", fg = "#d4c58c", bold = true }
```

## Toggle a bell per pane

By itself, the plugin only rings when an agent blocks. To also ring when a pane's agent finishes a
turn, bind the `bell.toggle` action to a key in herdr's `config.toml`. Pressing it turns the bell on
for the focused pane, and pressing it again turns it off. A pane with its bell on shows a grey `♪` in the sidebar,
and the workspace's row shows one while any of its panes has the bell on.

```toml
# Bell for one pane, toggled on and off: rings when its agent finishes or needs
# input, and shows a bold yellow ♪ in the sidebar. herdr's own sound below can't be turned
# on per pane or mid-session. The bell plugin (plugins/bell) also rings once for
# any agent that blocks on an approval or question, with the pane's bell on or off.
[[keys.command]]
key = "prefix+shift+b"
type = "plugin_action"
command = "bell.toggle"
description = "toggle a bell for this pane's agent"
```

To toggle the bell for a pane other than the focused one, such as from a script, run
`bell-pane.sh` from the plugin's folder with the pane's ID:

```sh
"$(herdr plugin list | sed -n 's/^- bell .*\[local:\(.*\)\]$/\1/p')/bell-pane.sh" w1:p2
```

## Tests

```sh
sh test_bell.sh
```

They stub `herdr`, `lsappinfo` and the sound command, so nothing plays. One case waits a second.

## Files

* `herdr-plugin.toml`: declares the event hook and the toggle action.
* `bell-pane.sh`: toggles a pane's bell, and with `--ring` rings once.
* `ring-blocked.sh`: reads the event, and runs `bell-pane.sh --ring` for a blocked pane.
* `test_bell.sh`: tests for both scripts.
