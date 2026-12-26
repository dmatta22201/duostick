# Duostick

Merges two Thrustmaster T.16000M FCS sticks (Space Sim Duo) into one virtual joystick, **Duostick Virtual Joystick**, on Ubuntu 24.04. This replaces the merged device that Thrustmaster's Windows software created, so games that accept only one joystick (Elite Dangerous under Proton, for example) see both sticks.

It reads the two sticks with python-evdev and writes a combined device through `/dev/uinput`. The physical sticks are grabbed so games see only the merged one.

## Default layout

| Virtual control | Source |
|---|---|
| X, Y, Z, Rz | left stick X, Y, slider, twist |
| Rx, Ry, Throttle, Rudder | right stick X, Y, slider, twist |
| Hat 0 / Hat 1 | left hat / right hat |
| Buttons 1-16 | left buttons 1-16 |
| Buttons 17-32 | right buttons 1-16 |

Every physical control has its own virtual control. Run `duostick --dry-run` to print the full layout.

## Install

**You run the installer; nothing here is applied automatically.** It uses `sudo` for the udev rules, the `modules-load.d` file and (if you agree) `apt`.

```bash
cd ~/projects/duostick
./install.sh
```

It installs `python3-evdev`, `python3-yaml` and the test tools (`evtest`, `joystick`, `jstest-gtk`) after asking, copies the app to `~/.local/share/duostick`, creates `~/.config/duostick/config.yaml`, and `settings.yaml` (existing files are never overwritten), installs the `duostick` launcher in `~/.local/bin`, installs the user service and starts it. `./install.sh --uninstall` reverses this and keeps your config.

If you do not want system-wide Python packages: `python3 -m venv --system-site-packages .venv && .venv/bin/pip install evdev`, then run `.venv/bin/python -m duostick`. The udev rules and service still need the installer.

## Which stick is left?

Both sticks have the same name, VID:PID (044f:b10a) and no serial number, so they are told apart by USB port. The default config assumes the port ending `-4.4` is left and `-4.3` is right. That is a guess.

```bash
duostick --list-devices     # shows both sticks, their ports and which side the config gives them
duostick --identify         # press a button on one stick; it says which one it is
```
While the service is running it holds the sticks exclusively, so `--identify` stops the service, listens (30 s by default, change with `--identify-timeout SECONDS`), then restarts it.

If the sides are reversed, run `duostick --swap-sides`. It exchanges the left and right ports in `~/.config/duostick/settings.yaml`, so the change applies to every profile (keeping comments and layout, saving the original as `settings.yaml.bak`), prints the before and after, and restarts the service if it is running. `--identify` can also set the sides: after you press a button it says which side that stick has now and asks `Is this the LEFT or RIGHT stick? [l/r/Enter=keep]`. The other stick gets the other side. When stdin is not a terminal it only reports and changes nothing. If you plug a stick into a different USB port, update `sticks.left.phys` / `sticks.right.phys` (use the value `--identify` prints).

(`duostick` is the launcher installed by `./install.sh`; see Command line.)

## Verify

```bash
systemctl --user status duostick            # active, and "virtual device ... created" in the journal
journalctl --user -u duostick -f
evtest                                      # pick "Duostick Virtual Joystick", move both sticks
jstest /dev/input/js*                       # find the js node for the virtual device; 12 axes, 32 buttons
jstest-gtk                                  # graphical view
```

The two physical sticks disappear from `evtest`/`jstest` while the service runs (they are grabbed). Stop the service or set `grab: false` to see them again.

## Elite Dangerous (Steam / Proton)

1. Make sure the service is running **before** you start Steam's game. A device created after the game starts is not seen.
2. In Steam, open Elite's properties > Controller and disable Steam Input for the game, so Steam does not wrap the virtual device.
3. In Elite: Options > Controls. Pick **Duostick Virtual Joystick** as the device for flight controls. Bind roll, pitch, yaw, throttle and buttons to its axes and buttons. Bindings are stored by device name and ID, so keep `device_name` unchanged.
4. If the game only shows the virtual device once, good. If it also lists two "T.16000M" entries, see the hidraw note below.

### The hidraw gotcha

Grabbing the evdev nodes does not hide `/dev/hidraw*`. Wine/Proton can read the raw sticks through hidraw and list them next to the virtual device. The udev rule (`packaging/71-duostick.rules`, last rule) makes the sticks' hidraw nodes root-only so games cannot open them. The installer asks whether to install it. If you declined, or still see the raw sticks, add this Steam launch option for Elite:

```
SDL_GAMECONTROLLER_IGNORE_DEVICES=0x044f/0xb10a %command%
```

This hides the real sticks from SDL, and the virtual device (product 0xd001) stays visible. Replug the sticks or reboot after changing udev rules.

## X4: Foundations (Steam, native Linux build)

X4 runs natively (no Proton) inside Steam's "Steam Linux Runtime 3.0 (sniper)" container and reads joysticks through its bundled SDL 3.2.28 (`X4 Foundations/lib/libSDL3.so.0`).

What has been tested, inside that same container (`SteamLinuxRuntime_sniper/run`) with X4's own libSDL3 and the hint X4 sets (`SDL_JOYSTICK_HIDAPI=0`):

- `/dev/input` and `/run/udev` are visible in the container, and the virtual event node can be opened.
- SDL lists **Duostick Virtual Joystick** as a plain joystick (not a gamepad) with 8 axes, 2 hats and 32 buttons, and delivers axis events over the full range on all 8 axes. This holds with and without udev (`SDL_JOYSTICK_DISABLE_UDEV=1`).
- X4's executable handles joystick axis events for axes 0-15 of any device it opened as a plain joystick, with no check on the device layout. It ignores joystick axis events from a device it opened as a **gamepad** (it uses the gamepad mapping instead), and from a device that is not assigned to one of its joystick slots (`<joysticks>` in `~/.config/EgoSoft/X4/<id>/config.xml`).

In the game, with the launch option from step 2 below, all axes and buttons of the virtual device work (confirmed by the user; no change to the merger was needed). The two grabbed physical sticks are also listed by SDL (silent while Duostick runs); the launch option hides them:

1. Start the Duostick service before X4.
2. In Steam, open X4's Properties > General > Launch Options and enter:
   ```
   SDL_GAMECONTROLLER_IGNORE_DEVICES=0x044f/0xb10a %command%
   ```
   This hides the physical sticks (044f:b10a) from SDL. Despite the name, SDL 3.2 applies it to joysticks too. The virtual device (044f:d001) stays visible. The hint `SDL_JOYSTICK_IGNORE_DEVICES` does **not** exist in X4's SDL version, so do not use it.
3. In Steam, open X4's Properties > Controller and disable Steam Input for the game.
4. Start X4. Under Settings > Controls > Manage Controllers / Joysticks, only **Duostick Virtual Joystick** should be listed (your keyboard's "System Control" device may also be listed). Make sure it is enabled and assigned to a joystick slot.
5. Before binding an axis, move both sliders to the middle. They are throttle-style axes, so at the end stop they report full deflection. Some binding screens treat an axis held at full deflection as active and stop listening. Then click the control and move the axis you want.

### Both hats act as the same hat in X4

X4 turns every hat of a joystick into the same D-pad inputs (`INPUT_XBUTTON_DPAD_UP` and so on, found in X4's executable). It drops the hat number, so the left and right hats trigger the same bindings. Elite Dangerous keeps them apart.

Fix: map the right hat to buttons. Each of the hat's eight positions can be a button: `right.hat.up`, `.down`, `.left`, `.right`, `.upleft`, `.upright`, `.downleft`, `.downright`. A position's button is pressed only while the hat is exactly there, so up-right presses only `hat.upright`; with just the four below mapped, a diagonal presses nothing. In the profile, delete the `right.hat:` line under `hats:` and add under `buttons:`:

```yaml
  right.hat.up:    button33
  right.hat.right: button34
  right.hat.down:  button35
  right.hat.left:  button36
```

Or use the ready-made profile `config/x4.yaml` with `duostick --config x4`, then restart X4. The virtual device then has 1 hat (left stick, X4's D-pad) and 36 buttons; bind the right hat in X4 as joystick buttons 33-36. X4 accepts up to 64 buttons per joystick; Duostick allows buttons 1-56.

This is off by default because it changes the device for every game. In Elite Dangerous the right hat then shows up as buttons 33-36 instead of the second hat, so existing right-hat bindings need to be rebound to those buttons once. After that the same config works for both games. If you prefer separate layouts, keep one profile per game (`x4.yaml` with the change above, `config.yaml` or `elite.yaml` with the original) and switch with `duostick --config x4` / `duostick --config config` before starting a game (see Profiles).

Tested inside the sniper container with X4's libSDL3 using fake sticks: the virtual device had 1 hat and 36 buttons, and moving the fake right hat up, right, down, left pressed buttons 33, 34, 35, 36 (SDL indices 32-35), with no hat events. The left hat still produced hat 0 events. Not tested: binding them in X4.

### Axis names

X4 names its joystick axes X, Y, Z, RX, RY, RZ, SLIDER1, SLIDER2, which are simply game axes 1-8 in order (X4's naming of the last two is inferred, not tested). `duostick --dry-run` lists which physical control is on each game axis.

The steps above assume an X11 session (Ubuntu's default "Ubuntu on Xorg" or a GNOME X11 login). Under Wayland, X4's start script (`testandlaunch`) unsets `SDL_GAMECONTROLLER_IGNORE_DEVICES` unless SDL is told to use X11, and SDL 3.2 has a reported bug on Wayland where devices are listed but send no input ([libsdl-org/SDL#15227](https://github.com/libsdl-org/SDL/issues/15227)). On Wayland use:

```
SDL_VIDEODRIVER=x11 SDL_GAMECONTROLLER_IGNORE_DEVICES=0x044f/0xb10a %command%
```

### If axes still do not register: run the SDL probe with X4's environment

`tools/sdl_probe.py` uses X4's libSDL3 and the hint X4 sets, prints the `SDL_*` / Steam Input environment, whether each device is classified as a gamepad (with its mapping), and counts the axis, hat and button events it receives. To run it with exactly the environment Steam gives X4, set X4's launch options temporarily to:

```
SDL_GAMECONTROLLER_IGNORE_DEVICES=0x044f/0xb10a python3 /home/dave/projects/duostick/tools/sdl_probe.py --seconds 20 > /tmp/duostick-probe.txt 2>&1; SDL_GAMECONTROLLER_IGNORE_DEVICES=0x044f/0xb10a %command%
```

Start X4 from Steam and move every axis on both sticks for the first 20 seconds (before the game window appears). Then look at `/tmp/duostick-probe.txt`:

- `gamepad=True` on the Duostick line: Steam or a mapping file is making SDL treat it as a gamepad, and X4 drops its joystick axes. The `mapping:` line and the `env SDL_GAMECONTROLLERCONFIG=` line show where the mapping comes from. Check that Steam Input is off for X4 and under Steam > Settings > Controller ("Enable Steam Input for generic controllers" off).
- `axis` lines with events and full ranges, `gamepad=False`: SDL works in X4's environment and the problem is inside X4 (slot assignment or the binding screen). In X4, under Manage Controllers / Joysticks, make sure Duostick is enabled and is joystick 1.
- `No joystick events received`: the device is not readable in X4's environment; include the file when reporting.

Restore the normal launch option afterwards. To run the same probe by hand inside the runtime: `~/.steam/steam/steamapps/common/SteamLinuxRuntime_sniper/run -- python3 tools/sdl_probe.py`.

You can also add `-logfile x4.log` after `%command%`. X4 then writes `x4.log` to `~/.config/EgoSoft/X4/<id>/`, which may list the input devices it opened.

## Profiles (one config per game)
A profile is a normal config file in `~/.config/duostick/` (`config.yaml`, `x4.yaml`, `elite.yaml`, ...). Switch the running service to one with:
```bash
duostick --config x4          # or x4.yaml; searches ~/.config/duostick/
duostick --profiles           # list profiles, * marks the active one, (default) the startup one
duostick --status             # active profile, how it was chosen, settings, service state, sticks
```
`--config NAME` validates the profile first (bad YAML or an invalid mapping prints the error and changes nothing; the current profile keeps running). If it is valid, it is recorded as active and `duostick.service` is restarted, which recreates the virtual device with the new mapping. Start or restart the game afterwards. If the service is not running, the profile is only recorded and applies the next time it starts (the command says so). An unknown name prints the available profiles and changes nothing. The active profile stays active until the next `--config`.

**How `--config` resolves its argument**
- A value containing `/` or starting with `~` is a path (relative to the current directory); it must exist.
- A bare name is looked up in `~/.config/duostick/` as `NAME`, then `NAME.yaml`, then `NAME.yml`; if none exists, a file called `NAME` in the current directory is used.
- `settings.yaml` is never a profile.
- A profile in `~/.config/duostick/` is activated when `--config` is the only action. Any other file (a path elsewhere) is not activated: `python3 -m duostick -c /tmp/t/test.yaml` runs the merger in the foreground with that file, as before (stop the service first, since it holds the sticks). `--foreground` does the same for a profile in the config directory.
- With `--dry-run`, `--list-devices` or `--identify`, `--config X` only selects the file for that run and activates nothing.
- `--swap-sides` and `--identify` edit the stick ports in `settings.yaml` (shared by all profiles) and restart the service. Only for an old `settings.yaml` without a `sticks:` section do they edit the active profile instead.

### settings.yaml
`~/.config/duostick/settings.yaml` holds everything that is the same for every game: which profile loads at startup (`default_profile`, `startup_profile`) and the device settings `device_name`, `grab`, `swap_sides` and `sticks`. Every key is required. Profiles hold only `axes`, `hats` and `buttons`; a device key in a profile is an error.

`install.sh` installs it from `config/settings.yaml` if missing and never overwrites it. Duostick never creates it; if it is missing, every command reports an error. The startup keys:
```yaml
default_profile: config.yaml   # used when the service starts; bare name = in ~/.config/duostick/, or a path
startup_profile: default       # default | last
```
`./install.sh` copies every `.yaml` file in the project's `config/` folder (profiles and `settings.yaml`) into `~/.config/duostick/`, skipping any file that already exists there; it never overwrites. So to carry your profiles to a new machine, keep them in `config/` (e.g. `cp ~/.config/duostick/*.yaml config/` and commit). Example profile: `config/x4.yaml` (default mapping, right hat as buttons 33-36; see the X4 section). The stick ports are in `settings.yaml`, not in profiles. USB port paths differ between machines, so after installing on a new machine run `duostick --list-devices`; if the sides are reversed, run `duostick --swap-sides` once and every profile follows. For other games, copy your `config.yaml` to `elite.yaml` and edit.

### Which profile is used at startup
The service (login, crash restart, stick plug-in) picks the first of these that exists and validates:
1. The profile chosen with `--config` earlier in this login session (kept in `$XDG_RUNTIME_DIR/duostick/session-profile`, which the system clears at logout). So a crash restart or `systemctl --user restart duostick` keeps your game profile.
2. With `startup_profile: last` only: the last profile chosen with `--config`, recorded in `$XDG_STATE_HOME/duostick/active` (default `~/.local/state/duostick/active`). It survives logout and reboot.
3. `default_profile` from `settings.yaml` (initially `config.yaml`).
If the session or last-active profile is missing or invalid, it is skipped with a warning in the journal and `default_profile` is used. If `settings.yaml` or the default profile is missing or invalid, Duostick stops with an error naming the file and key; there are no built-in defaults.

With the default `startup_profile: default`, every new login starts with `config.yaml` even if you ended the last session with the X4 profile. Set `startup_profile: last` to keep the last one.

## Changing the mapping
A profile maps each physical control (left of the colon) to the game control it appears as (right of the colon). The game numbers are what the game's binding screen shows: `axis2` is "Axis 2", `button5` is "Button 5". They say nothing about what the axis does; you choose that in the game.

```yaml
axes:
  left.x:       axis1
  left.y:       axis2
  left.twist:   { to: axis3, invert: true, deadzone: 0.05 }
  left.slider:  axis4
hats:
  left.hat:     hat1
buttons:
  left.btn.1:   button1
  right.hat.up: button33      # a hat direction as a button
```

- Physical controls, per stick (`left.` / `right.`): `x` (left/right), `y` (forward/back), `twist`, `slider`, `hat`, `btn.1` .. `btn.16`, and the eight hat positions as buttons: `hat.up`, `hat.down`, `hat.left`, `hat.right`, `hat.upleft`, `hat.upright`, `hat.downleft`, `hat.downright`. A hat-position button is pressed only while the hat is exactly at that position (one at a time). A hat mapped as a hat (`left.hat: hat1`) passes all eight positions through unchanged.
- Game controls: `axis1`..`axis11`, `hat1`..`hat4`, `button1`..`button56`. Each can be used once; using one twice is an error naming both controls.
- Axis options: `invert` and `deadzone` (fraction of travel around the centre) are off unless set; `centered` defaults to false for sliders and true otherwise.
- The `axes:`, `hats:` and `buttons:` sections are all required, so a missing mapping is always visible. To map nothing in a section, write it empty (`hats: {}`). Within a section, a control that is not listed is not sent to the game.
- Numbers never shift: if you use `axis1`, `axis2` and `axis5`, axes 3 and 4 still exist on the device (they stay centred), so `axis5` is Axis 5 in the game. The same holds for hats and buttons.

Check a profile with `duostick --config NAME --dry-run`: it lists every game axis, hat and button and the physical control on it. Errors name the file and key.
## Command line
`install.sh` installs a `duostick` launcher in `~/.local/bin` (no sudo; an existing file that it did not write is left alone). Without the installer, use `PYTHONPATH=~/.local/share/duostick python3 -m duostick ...` or run from the project directory.
```
duostick                      run the merger in the foreground (what the service does)
duostick --config NAME        activate profile NAME and restart the service
duostick --profiles           list profiles
duostick --status             show active profile and service state
duostick --list-devices       list input devices, ports, config matches
duostick --dry-run            print the virtual layout and exit (add --config NAME to preview a profile)
duostick --identify           press a button to identify a stick, then assign it left/right
duostick --swap-sides         swap left/right ports in settings.yaml and restart the service
duostick --no-grab -v         run without grabbing, with debug logging
duostick -c PATH              run in the foreground with another file (not activated)
```
Unit tests: `python3 -m unittest discover -s tests`.

## Hot-plug

The service waits until both sticks are present, then creates the virtual device. If either stick is unplugged, the virtual device is removed (all buttons are released first) and the service waits again. The udev rule starts the user service when a stick is plugged in.

## Troubleshooting

- **`Permission denied` on /dev/uinput**: the udev rule gives the logged-in seat user access (`uaccess`). Log out and in after installing, or check `getfacl /dev/uinput`. Alternative: `sudo usermod -aG input $USER` plus a rule giving group `input` access to uinput, then log in again.
- **`python3-evdev is not installed`**: `sudo apt install python3-evdev`.
- **Service says "waiting for stick(s)"**: run `--list-devices`; the `phys` of a stick probably changed (different USB port). Fix `sticks:` in `settings.yaml`.
- **`--identify` prints "Press a button" and nothing happens**: the running service grabs the sticks so nothing else can read them. Current versions stop and restart the service automatically. If it still times out, check `pgrep -af duostick` for a hand-started instance and stop it, and compare the listed devices with `--list-devices`.
- **Left and right are swapped / sides are reversed**: run `duostick --swap-sides`.
- **Game does not show the device**: start the service before the game; for Proton, restart the game (or `wineserver -k`).
- **Two extra "T.16000M" devices in game**: hidraw note above.
- **An axis moves backwards**: `invert: true` for that axis, or invert it in the game.
- **Axis jitter near centre**: raise `deadzone` for that axis.
- **Need the raw sticks back**: `systemctl --user stop duostick`.
