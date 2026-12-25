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

Every physical control has its own virtual control. Run `python3 -m duostick --dry-run` to print the full layout.

## Install

**You run the installer; nothing here is applied automatically.** It uses `sudo` for the udev rules, the `modules-load.d` file and (if you agree) `apt`.

```bash
cd ~/projects/duostick
./install.sh
```

It installs `python3-evdev`, `python3-yaml` and the test tools (`evtest`, `joystick`, `jstest-gtk`) after asking, copies the app to `~/.local/share/duostick`, creates `~/.config/duostick/config.yaml` (an existing file is never overwritten), installs the user service and starts it. `./install.sh --uninstall` reverses this and keeps your config.

If you do not want system-wide Python packages: `python3 -m venv --system-site-packages .venv && .venv/bin/pip install evdev`, then run `.venv/bin/python -m duostick`. The udev rules and service still need the installer.

## Which stick is left?

Both sticks have the same name, VID:PID (044f:b10a) and no serial number, so they are told apart by USB port. The default config assumes the port ending `-4.4` is left and `-4.3` is right. That is a guess.

```bash
python3 -m duostick --list-devices     # shows both sticks, their ports and which side the config gives them
python3 -m duostick --identify         # press a button on one stick; it says which one it is
```
While the service is running it holds the sticks exclusively, so `--identify` stops the service, listens (30 s by default, change with `--identify-timeout SECONDS`), then restarts it.

If the sides are reversed, run `python3 -m duostick --swap-sides`. It exchanges the left and right ports in your config (keeping comments and layout, saving the original as `config.yaml.bak`), prints the before and after, and restarts the service if it is running. `--identify` can also set the sides: after you press a button it says which side that stick has now and asks `Is this the LEFT or RIGHT stick? [l/r/Enter=keep]`. The other stick gets the other side. When stdin is not a terminal it only reports and changes nothing. If you plug a stick into a different USB port, update `sticks.left.phys` / `sticks.right.phys` (use the value `--identify` prints).

(Run these as `PYTHONPATH=~/.local/share/duostick python3 -m duostick ...` after install, or from the project directory.)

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

X4 runs natively (no Proton) and reads joysticks through its bundled SDL 3.2.28 (`X4 Foundations/lib/libSDL3.so.0`). Tested against that library: it sees the virtual device as a plain joystick (not a gamepad) with 8 axes, 2 hats and 32 buttons, and it receives axis, hat and button events from it.

The same library also lists the two **grabbed** physical sticks as two "Thrustmaster T.16000M" joysticks. They are silent while Duostick runs, and both have the same SDL GUID. X4 keys its joystick list (`~/.config/EgoSoft/X4/<id>/config.xml`, `<joysticks>`) by GUID, so it can end up reading a silent physical stick in place of the virtual one. When that happens the device is listed but nothing moves while binding.

1. Start the Duostick service before X4.
2. In Steam, open X4's Properties > General > Launch Options and enter:
   ```
   SDL_GAMECONTROLLER_IGNORE_DEVICES=0x044f/0xb10a %command%
   ```
   This hides the physical sticks (044f:b10a) from SDL. Despite the name, SDL 3.2 applies it to joysticks too. The virtual device (044f:d001) stays visible. The hint `SDL_JOYSTICK_IGNORE_DEVICES` does **not** exist in X4's SDL version, so do not use it.
3. In Steam, open X4's Properties > Controller and disable Steam Input for the game.
4. Start X4. Under Settings > Controls > Manage Controllers / Joysticks, only **Duostick Virtual Joystick** should be listed (your keyboard's "System Control" device may also be listed). Make sure it is enabled and assigned to a joystick slot.
5. Before binding an axis, move both sliders to the middle. They are throttle-style axes, so at the end stop they report full deflection. Some binding screens treat an axis held at full deflection as active and stop listening. Then click the control and move the axis you want.

X4 has eight joystick axis names: X, Y, Z, RX, RY, RZ, SLIDER1, SLIDER2. With the default layout they should correspond to left X, left Y, left slider, right X, right Y, left twist, right slider, right twist (SDL numbers the axes in that order; X4's naming of the last two is inferred, not tested).

The steps above assume an X11 session (Ubuntu's default "Ubuntu on Xorg" or a GNOME X11 login). Under Wayland, X4's start script (`testandlaunch`) unsets `SDL_GAMECONTROLLER_IGNORE_DEVICES` unless SDL is told to use X11, and SDL 3.2 has a reported bug on Wayland where devices are listed but send no input ([libsdl-org/SDL#15227](https://github.com/libsdl-org/SDL/issues/15227)). On Wayland use:

```
SDL_VIDEODRIVER=x11 SDL_GAMECONTROLLER_IGNORE_DEVICES=0x044f/0xb10a %command%
```

If axes still do not register, add `-logfile x4.log` after `%command%`. X4 should then write `x4.log` to `~/.config/EgoSoft/X4/<id>/`, which may list the input devices it opened.

## Changing the mapping

Edit `~/.config/duostick/config.yaml` (commented example: `config/duostick.yaml`), then `systemctl --user restart duostick`. You can reassign any physical control to any virtual one, invert an axis (`invert: true`), set a centre deadzone (`deadzone: 0.05`), leave a control unmapped (delete it, or `null` for buttons), and swap sides. Listing an `axes`, `hats` or `buttons` section replaces that whole default section. Errors name the offending key. Check with `python3 -m duostick --dry-run`.

## Command line

```
python3 -m duostick                 run the merger (what the service does)
python3 -m duostick --list-devices  list input devices, ports, config matches
python3 -m duostick --dry-run       print the virtual layout and exit
python3 -m duostick --identify      press a button to identify a stick, then assign it left/right
python3 -m duostick --swap-sides    swap left/right ports in the config and restart the service
python3 -m duostick --no-grab -v    run without grabbing, with debug logging
python3 -m duostick -c FILE         use another config file
```

Unit tests: `python3 -m unittest discover -s tests`.

## Hot-plug

The service waits until both sticks are present, then creates the virtual device. If either stick is unplugged, the virtual device is removed (all buttons are released first) and the service waits again. The udev rule starts the user service when a stick is plugged in.

## Troubleshooting

- **`Permission denied` on /dev/uinput**: the udev rule gives the logged-in seat user access (`uaccess`). Log out and in after installing, or check `getfacl /dev/uinput`. Alternative: `sudo usermod -aG input $USER` plus a rule giving group `input` access to uinput, then log in again.
- **`python3-evdev is not installed`**: `sudo apt install python3-evdev`.
- **Service says "waiting for stick(s)"**: run `--list-devices`; the `phys` of a stick probably changed (different USB port). Fix `sticks:` in the config.
- **`--identify` prints "Press a button" and nothing happens**: the running service grabs the sticks so nothing else can read them. Current versions stop and restart the service automatically. If it still times out, check `pgrep -af duostick` for a hand-started instance and stop it, and compare the listed devices with `--list-devices`.
- **Left and right are swapped / sides are reversed**: run `python3 -m duostick --swap-sides`.
- **Game does not show the device**: start the service before the game; for Proton, restart the game (or `wineserver -k`).
- **Two extra "T.16000M" devices in game**: hidraw note above.
- **An axis moves backwards**: `invert: true` for that axis, or invert it in the game.
- **Axis jitter near centre**: raise `deadzone` for that axis.
- **Need the raw sticks back**: `systemctl --user stop duostick`.
