# bell

A herdr plugin that rings a bell whenever an agent in any workspace blocks on an approval or question.
It plays Submarine and shows a yellow `♪` on the agent's sidebar row and its workspace's row.

## Requirements

* herdr 0.9.5 or newer, on macOS
* `bin/bell-pane.sh` from this config, which does the ringing (the plugin runs `../../bin/bell-pane.sh`)

Because of that script, link the plugin from inside this config. `herdr plugin install` from GitHub
would not bring `bin/` along.

## Install

```sh
herdr plugin link /path/to/bell
```

There is nothing to bind. herdr runs the plugin on every `pane.agent_status_changed` event, so
nothing stays running between events.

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

Both are environment variables read by `bell-pane.sh`. Set them in the environment herdr's server
runs in:

* `HERDR_BELL_TERMINAL`: bundle ID of the terminal app that runs herdr. Default `com.googlecode.iterm2`.
* `HERDR_BELL_CMD`: command that plays the sound. Default `afplay`.

## Tests

```sh
sh test_bell.sh
```

They stub `herdr`, `lsappinfo` and the sound command, so nothing plays. One case waits a second.

## Files

* `herdr-plugin.toml`: declares the event hook.
* `ring-blocked.sh`: reads the event, and runs `bell-pane.sh --ring` for a blocked pane.
* `test_bell.sh`: tests for both scripts.
