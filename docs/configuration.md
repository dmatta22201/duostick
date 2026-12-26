# Configuration

Duostick reads two kinds of file from `~/.config/duostick/`:

- `settings.yaml`: everything that is the same for every game (the virtual device, the stick ports, which profile loads at startup).
- Profiles (`config.yaml`, `x4.yaml`, ...): one game's mapping of physical controls to game controls.

There are no built-in defaults. If `settings.yaml` or the default profile is missing or invalid, Duostick stops with an error that names the file and key.

`./install.sh` copies every `.yaml` file in the project's `config/` folder into `~/.config/duostick/`, skipping files that already exist there.

## settings.yaml

Every key is required.

```yaml
default_profile: config.yaml      # profile used at startup; bare name = in ~/.config/duostick/, or a path
startup_profile: default          # default | last (see "Which profile loads at startup")

device_name: "Duostick Virtual Joystick"   # games store bindings per device name; keep it stable
grab: true                        # hide the physical sticks from games; false for debugging
swap_sides: false                 # true = exchange left and right below
sticks:
  left:  { phys: "usb-0000:0e:00.3-4.3/" }
  right: { phys: "usb-0000:0e:00.3-4.4/" }
```

`sticks` identifies each stick by its USB port path (the evdev `phys` value, matched as a substring), because both sticks report the same name and no serial number. `duostick --identify` shows a stick's port and can set the sides; `duostick --swap-sides` exchanges them. Both edit `settings.yaml` (keeping comments, saving a `.bak`) and restart the service. Port paths differ between machines and between USB ports, so check `duostick --list-devices` after moving a stick or installing on another machine.

## Profiles

A profile maps each physical control (left of the colon) to the game control it appears as (right of the colon). The game numbers are what the game's binding screen shows: `axis2` is "Axis 2", `button5` is "Button 5". They say nothing about what the control does; you choose that in the game.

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
  right.hat.up: button33
```

### Physical controls

Per stick, prefixed `left.` or `right.`:

| Control | Meaning |
|---|---|
| `x` | stick left/right |
| `y` | stick forward/back |
| `twist` | stick twist |
| `slider` | the slider on the base |
| `hat` | the hat switch, as a hat |
| `btn.1` .. `btn.16` | the buttons |
| `hat.up`, `hat.down`, `hat.left`, `hat.right`, `hat.upleft`, `hat.upright`, `hat.downleft`, `hat.downright` | one hat position, as a button |

A hat-position button is pressed only while the hat is exactly at that position, so at most one of a hat's position buttons is pressed at a time: up-right presses `hat.upright`, not `hat.up` or `hat.right`. A hat mapped as a hat (`left.hat: hat1`) passes all eight positions to the game unchanged. One hat can be used both ways at once.

### Game controls

`axis1` .. `axis11`, `hat1` .. `hat4`, `button1` .. `button56`. Each can be used once; using one twice is an error that names both controls.

Numbers never shift. Games number a device's controls in order, so a gap would move every later control down by one. Duostick therefore creates every slot below the highest one you use: with `axis1`, `axis2` and `axis5`, axes 3 and 4 also exist (they stay centred), and `axis5` is Axis 5 in the game. Unused hats stay centred and unused buttons stay released.

### Axis options

```yaml
  left.twist: { to: axis3, invert: true, deadzone: 0.05, centered: true }
```

- `invert`: reverse the direction. Off unless set.
- `deadzone`: fraction of travel around the centre that reads as centre (0 to below 1). Off unless set.
- `centered`: whether the axis has a centre (affects the deadzone). Defaults to false for sliders and true for everything else.

### Rules

- The `axes:`, `hats:` and `buttons:` sections are all required, so a missing mapping is always visible. To map nothing in a section, write it empty: `hats: {}`.
- Within a section, a control that is not listed is not sent to the game.
- `device_name`, `grab`, `swap_sides` and `sticks` belong in `settings.yaml`; in a profile they are an error.

Check a profile with `duostick --config NAME --dry-run`. It lists every game axis, hat and button with the physical control on it.

## Switching profiles

```bash
duostick --config x4
```

This validates the profile first. If it is invalid or not found, it prints the error (and the available profiles) and changes nothing. If it is valid, it becomes the active profile and the service restarts, recreating the virtual device. Start or restart the game afterwards. If the service is not running, the profile applies the next time it starts.

How the argument is resolved:

- A value containing `/` or starting with `~` is a path; it must exist.
- A bare name is looked up in `~/.config/duostick/` as `NAME`, then `NAME.yaml`, then `NAME.yml`, then as a file `NAME` in the current directory.
- `settings.yaml` is never a profile.
- Only a profile in `~/.config/duostick/` given with `--config` alone is activated. With `--dry-run`, `--list-devices` or `--identify`, `--config` only selects the file for that command. A file elsewhere (`duostick -c /tmp/test.yaml`), or any profile with `--foreground`, runs the merger in the terminal without activating it; stop the service first, since it holds the sticks.

## Which profile loads at startup

When the service starts (login, restart, stick plugged in), it uses the first of these:

1. The profile chosen with `--config` earlier in this login session. It is recorded in `$XDG_RUNTIME_DIR/duostick/session-profile`, which is cleared at logout, so a service restart keeps your game profile.
2. Only with `startup_profile: last`: the last profile chosen with `--config`, recorded in `~/.local/state/duostick/active`. It survives logout and reboot.
3. `default_profile` from `settings.yaml`.

If the profile from step 1 or 2 is missing or invalid, it is skipped with a warning in the journal. If the default profile is missing or invalid, the service stops with an error.
