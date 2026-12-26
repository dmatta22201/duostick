# X4: Foundations (Steam, native Linux)

Profile: `config/x4.yaml` (`duostick --config x4`).

X4 runs natively (no Proton) inside Steam's "Steam Linux Runtime 3.0 (sniper)" container and reads joysticks through its bundled SDL 3.2 (`X4 Foundations/lib/libSDL3.so.0`).

## Setup

1. Start the Duostick service before X4.
2. In Steam, open X4's Properties > General > Launch Options and enter:
   ```
   SDL_GAMECONTROLLER_IGNORE_DEVICES=0x044f/0xb10a %command%
   ```
   This hides the physical sticks (044f:b10a) from SDL; despite the name, SDL 3.2 applies it to joysticks too. The virtual device (044f:d001) stays visible. `SDL_JOYSTICK_IGNORE_DEVICES` does not exist in X4's SDL version.
3. In Steam, open X4's Properties > Controller and disable Steam Input.
4. In X4, under Settings > Controls > Manage Controllers / Joysticks, only **Duostick Virtual Joystick** should be listed (a keyboard's "System Control" device may also appear). Make sure it is enabled and assigned to a joystick slot.
5. Before binding an axis, move both sliders to the middle. At an end stop a slider reports full deflection, and the binding screen may treat it as already moving. Then click the control and move the axis you want.

With these steps, all axes and buttons work in the game.

### Wayland

The steps assume an X11 session (Ubuntu's "Ubuntu on Xorg"). Under Wayland, X4's start script (`testandlaunch`) unsets `SDL_GAMECONTROLLER_IGNORE_DEVICES` unless SDL uses X11, and SDL 3.2 has a reported Wayland bug where devices are listed but send no input ([libsdl-org/SDL#15227](https://github.com/libsdl-org/SDL/issues/15227)). On Wayland use:

```
SDL_VIDEODRIVER=x11 SDL_GAMECONTROLLER_IGNORE_DEVICES=0x044f/0xb10a %command%
```

## Both hats act as the same hat

X4 turns every hat on a joystick into the same D-pad inputs (`INPUT_XBUTTON_DPAD_UP` and so on, found in X4's executable) and drops the hat number, so the left and right hats trigger the same bindings.

`config/x4.yaml` therefore keeps the left hat as `hat1` and maps the right hat to buttons:

```yaml
buttons:
  right.hat.up:    button33
  right.hat.right: button34
  right.hat.down:  button35
  right.hat.left:  button36
```

Bind the right hat in X4 as joystick buttons 33-36. A diagonal presses none of these; to use the diagonals, add `right.hat.upleft`, `.upright`, `.downleft` and `.downright` as further buttons (X4 accepts up to 64 buttons per joystick). Tested in the sniper container with X4's SDL and fake sticks, not by binding in the game.

## Axis names

X4 names joystick axes X, Y, Z, RX, RY, RZ, SLIDER1, SLIDER2. These are game axes 1-8 in order (the naming of the last two is inferred, not tested). `duostick --dry-run` shows which physical control is on each.

## If axes do not register

`tools/sdl_probe.py` uses X4's own SDL library and the hint X4 sets (`SDL_JOYSTICK_HIDAPI=0`). It prints the SDL and Steam Input environment, whether each device is treated as a gamepad, and counts the axis, hat and button events it receives. To run it with the exact environment Steam gives X4, temporarily set X4's launch options to:

```
SDL_GAMECONTROLLER_IGNORE_DEVICES=0x044f/0xb10a python3 /path/to/duostick/tools/sdl_probe.py --seconds 20 > /tmp/duostick-probe.txt 2>&1; SDL_GAMECONTROLLER_IGNORE_DEVICES=0x044f/0xb10a %command%
```

Replace `/path/to/duostick` with the absolute path of your clone.

Start X4 from Steam and move every axis on both sticks for the first 20 seconds, before the game window appears. Then read `/tmp/duostick-probe.txt`:

- `gamepad=True` on the Duostick line: something (usually Steam Input) makes SDL treat the device as a gamepad, and X4 then ignores its joystick axes. The `mapping:` and `env SDL_GAMECONTROLLERCONFIG=` lines show where it comes from. Turn off Steam Input for X4 and Steam > Settings > Controller > "Enable Steam Input for generic controllers".
- Axis events over the full range and `gamepad=False`: SDL works, and the problem is in X4 (joystick slot or binding screen). Check Manage Controllers / Joysticks.
- `No joystick events received`: the device cannot be read in X4's environment.

Restore the normal launch option afterwards. To run the probe by hand inside the runtime: `~/.steam/steam/steamapps/common/SteamLinuxRuntime_sniper/run -- python3 tools/sdl_probe.py`. Adding `-logfile x4.log` after `%command%` makes X4 write `~/.config/EgoSoft/X4/<id>/x4.log`, which may list the devices it opened.

## What was checked

Inside the sniper container with X4's libSDL3 and `SDL_JOYSTICK_HIDAPI=0`: `/dev/input` and `/run/udev` are visible, SDL lists the virtual device as a plain joystick (not a gamepad), and it delivers full-range events on all axes, with and without udev (`SDL_JOYSTICK_DISABLE_UDEV=1`). X4's executable reads joystick axes 0-15 from a device opened as a plain joystick, and ignores joystick axis events from a device opened as a gamepad or not assigned to one of its joystick slots (`<joysticks>` in `~/.config/EgoSoft/X4/<id>/config.xml`).
