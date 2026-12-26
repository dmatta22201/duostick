# Troubleshooting

## Inspecting the devices

```bash
systemctl --user status duostick    # active, and "virtual device ... created"
journalctl --user -u duostick -f    # live log
evtest                              # pick "Duostick Virtual Joystick" and move the sticks
jstest-gtk                          # graphical view
duostick --dry-run                  # what the virtual device should contain
```

The physical sticks do not appear in `evtest` or `jstest` while the service runs, because it holds them exclusively. Stop the service or set `grab: false` in `settings.yaml` to see them.

## Problems

- **`Permission denied` on /dev/uinput.** The udev rule gives the logged-in user access. Log out and back in after installing, or check `getfacl /dev/uinput`.
- **`python3-evdev is not installed`.** Run `sudo apt install python3-evdev`.
- **`config error: ...`.** The message names the file and key. Duostick has no built-in defaults, so `settings.yaml` and the default profile must exist and be valid. See [configuration.md](configuration.md).
- **Service says "waiting for stick(s)".** A stick's USB port probably changed. Run `duostick --list-devices` and `duostick --identify`.
- **Left and right are reversed.** Run `duostick --swap-sides`.
- **`--identify` waits and nothing happens.** It stops the service itself while it listens. If it still times out, another Duostick started by hand may be holding the sticks: check `pgrep -af duostick`.
- **The game does not show the device.** Start the service before the game. For Proton games, restart the game (or run `wineserver -k`).
- **The controls are numbered differently than expected.** Run `duostick --dry-run` to see which physical control is on each game axis, hat and button.
- **An axis moves backwards.** Add `invert: true` to it in the profile, or invert it in the game.
- **Axis jitter near the centre.** Add a `deadzone` to that axis.
- **Need the physical sticks back.** `systemctl --user stop duostick`.

## The physical sticks show up in a game (hidraw)

Holding the sticks' evdev devices does not hide their raw `/dev/hidraw*` nodes. Wine/Proton, and SDL in some modes, can open those and list the physical sticks next to the virtual device.

The last rule in `packaging/71-duostick.rules` makes the sticks' hidraw nodes root-only so games cannot open them; `install.sh` asks whether to install it. Unplug and replug the sticks (or reboot) after changing udev rules.

If you declined that rule, or the sticks still appear, add this Steam launch option to the game:

```
SDL_GAMECONTROLLER_IGNORE_DEVICES=0x044f/0xb10a %command%
```

It hides the physical sticks (USB ID 044f:b10a) from SDL. The virtual device (044f:d001) stays visible.
