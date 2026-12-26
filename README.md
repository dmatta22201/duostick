# Duostick

Duostick merges two Thrustmaster T.16000M FCS joysticks (the Space Sim Duo) into one virtual joystick on Linux, so games that accept only one joystick can use both sticks. It replaces the merged device that Thrustmaster's Windows software provides.

Duostick reads both sticks with python-evdev and creates a combined device through `/dev/uinput`. Each game can have its own profile, which says which physical control (left stick twist, right hat, and so on) appears as which game axis, hat or button. Duostick holds the physical sticks exclusively, so games see only the merged device.

## Scope: what this was built and tested for

Duostick was written for one specific setup, and has only been tested on it:

- **Hardware:** two Thrustmaster T.16000M FCS joysticks (the Space Sim Duo pair), both connected directly by USB.
- **System:** Ubuntu 24.04.5 with GNOME on X11, Python 3.12, Steam.
- **Games:** Elite Dangerous (Steam, Proton) and X4: Foundations (Steam, native Linux build in the Steam Linux Runtime 3.0 container).

The code recognises only the T.16000M (USB ID 044f:b10a) and expects exactly two of them. Other joysticks, a single stick, other distributions, Wayland sessions, other games and other Steam or Proton versions have not been tested; some will not work without code changes. The per-game notes in [docs/](docs/) describe what was observed on the setup above, not general guarantees.

If you use Duostick with anything else, it is up to you to test and validate it for your hardware, system and games. It is provided as is, without warranty (see [LICENSE](LICENSE)).

## Installation

The installer uses `sudo` for the udev rules and the `uinput` module-load file, and asks before installing packages with `apt`.

```bash
git clone <this repository's URL> duostick
cd duostick
./install.sh
```

It installs `python3-evdev`, `python3-yaml` and the test tools (`evtest`, `joystick`, `jstest-gtk`), copies the app to `~/.local/share/duostick`, copies the `.yaml` files from `config/` to `~/.config/duostick/` (existing files are never overwritten), installs the `duostick` command in `~/.local/bin`, and installs and starts the `duostick` user service. Log out and back in once so the udev permissions apply.

To uninstall (your files in `~/.config/duostick/` are kept):

```bash
./install.sh --uninstall
```

## Usage

### Set up the sticks

Both sticks report the same name and ID, so Duostick tells them apart by USB port. Check which stick is which:

```bash
duostick --list-devices     # both sticks, their USB ports, and which side each is assigned
duostick --identify         # press a button on one stick; it tells you which side it is and lets you reassign
duostick --swap-sides       # exchange left and right
```

The ports are stored in `~/.config/duostick/settings.yaml` and apply to every profile. If you move a stick to another USB port, run `--identify` again.

### Choose a profile

A profile is a `.yaml` file in `~/.config/duostick/` that maps the physical controls to game controls:

```yaml
axes:
  left.x:      axis1
  left.y:      axis2
  left.twist:  { to: axis3, invert: true }
hats:
  left.hat:    hat1
buttons:
  left.btn.1:  button1
  right.hat.upright: button37
```

`axis2` is what the game's binding screen shows as Axis 2. You decide in the game what each axis does.

```bash
duostick --profiles                 # list profiles; * marks the active one
duostick --config x4                # switch to x4.yaml (restarts the service)
duostick --config x4 --dry-run      # show what a profile produces, without switching
duostick --status                   # active profile, service state, sticks
```

Start or restart the game after switching. The full file format, `settings.yaml` and the startup rules are in [docs/configuration.md](docs/configuration.md).

### Check that it works

```bash
systemctl --user status duostick    # should be active, with "virtual device ... created"
jstest-gtk                          # pick "Duostick Virtual Joystick" and move both sticks
```

The service waits until both sticks are plugged in, and removes the virtual device (releasing all buttons) when one is unplugged. While it runs, the physical sticks are hidden from other programs; `systemctl --user stop duostick` gives them back.

### All commands

```
duostick --config NAME        switch to profile NAME and restart the service
duostick --profiles           list profiles
duostick --status             show the active profile and service state
duostick --dry-run            print the virtual device layout (add --config NAME to preview a profile)
duostick --list-devices       list input devices, ports and side assignments
duostick --identify           identify a stick by pressing a button, then assign it left or right
duostick --swap-sides         exchange left and right in settings.yaml and restart the service
duostick --foreground         run the merger in this terminal (stop the service first)
duostick -c PATH              run in this terminal with a profile file outside ~/.config/duostick
duostick --no-grab -v         run without hiding the physical sticks, with debug logging
```

## More documentation

- [docs/configuration.md](docs/configuration.md): profiles, the mapping format, `settings.yaml`, which profile loads at startup
- [docs/troubleshooting.md](docs/troubleshooting.md): common problems
- [docs/elite-dangerous.md](docs/elite-dangerous.md): Elite Dangerous (Steam, Proton)
- [docs/x4-foundations.md](docs/x4-foundations.md): X4: Foundations (Steam, native Linux)

## Contributing

Contributions are welcome, especially reports and fixes for hardware, systems and games beyond the tested setup above.

- **Bug reports:** open an issue with your joysticks, distribution and desktop session (X11 or Wayland), the game and how it runs (native, Proton version), what you expected, and what happened. Include the output of `duostick --status`, `duostick --dry-run` and `journalctl --user -u duostick -n 50`.
- **A game that works:** a profile in `config/` and a short page in `docs/` describing the setup steps are welcome. Say what you tested and what you did not.
- **Pull requests:** keep each one to a single change, follow the existing code style, and run the unit tests before submitting:
  ```bash
  python3 -m unittest discover -s tests
  ```
  Add or update tests for changes to the mapping or configuration logic. Changes that affect the physical sticks or a game cannot be covered by the unit tests, so describe how you tested them.
- **Support for other joysticks:** the T.16000M's USB ID and controls are currently fixed in `duostick/devices.py` and `duostick/mapping.py`. Supporting other devices is a larger change; please open an issue to discuss it first.

By contributing, you agree that your contributions are licensed under the MIT License.

## License

MIT. See [LICENSE](LICENSE).
