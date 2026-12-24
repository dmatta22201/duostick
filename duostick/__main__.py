"""Command line entry point."""

import argparse
import asyncio
import logging
import os
import subprocess
import sys
import time

from . import __version__, config, devices
from .mapping import build_layout, describe_layout


def cmd_list_devices(cfg):
    infos = devices.list_all()
    matches = config.stick_matches(cfg)
    print("Input devices readable by this user:")
    for i in infos:
        tags = []
        if i["is_t16000m"]:
            tags.append("THRUSTMASTER T.16000M")
            for side, m in matches.items():
                if devices.matches(i, m):
                    tags.append("config: %s" % side)
        print("%s  %s  [%04x:%04x]%s" % (i["path"], i["name"], i["vid"], i["pid"],
                                         ("  <- " + ", ".join(tags)) if tags else ""))
        print("    phys=%r uniq=%r" % (i["phys"], i["uniq"]))
        for b in i["by_path"]:
            print("    by-path: /dev/input/by-path/%s" % b)
    sticks = [i for i in infos if i["is_t16000m"]]
    print("\nFound %d T.16000M stick(s)." % len(sticks))
    found = devices.find_sticks(matches, infos)
    for side in ("left", "right"):
        print("  %-5s -> %s" % (side, found[side] or "NOT FOUND (check sticks.%s.phys in config)" % side))


def cmd_dry_run(cfg):
    caps = {}
    note = []
    try:
        evdev = devices.require_evdev()
        found = devices.find_sticks(config.stick_matches(cfg))
        for side, path in found.items():
            if path:
                dev = evdev.InputDevice(path)
                caps[side] = devices.read_caps(dev)
                dev.close()
            else:
                note.append(side)
    except SystemExit:
        note = ["left", "right"]
        print("(python-evdev missing: using assumed source ranges)")
    except OSError as e:
        note = ["left", "right"]
        print("(cannot read sticks: %s)" % e)
    if note:
        print("(stick not available for: %s; using assumed source ranges)" % ", ".join(note))
    layout = build_layout(cfg, caps)
    print("Virtual device: %r (BUS_USB %04x:%04x)" % (cfg["device_name"], 0x044F, 0xD001))
    print("Grab physical sticks: %s" % cfg["grab"])
    print(describe_layout(layout))


def _service_active():
    """True if the duostick systemd user service is running (it grabs the sticks)."""
    try:
        r = subprocess.run(["systemctl", "--user", "is-active", "--quiet", "duostick.service"], timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


def _service(action):
    try:
        return subprocess.run(["systemctl", "--user", action, "duostick.service"], timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _restart_if_running():
    if _service_active():
        print("Restarting duostick service so the change takes effect...")
        if not _service("restart"):
            print("WARNING: could not restart; run: systemctl --user restart duostick")
    else:
        print("duostick service is not running; the change applies next time it starts.")
def _config_path(path):
    path = path or config.USER_CONFIG
    if not os.path.exists(path):
        sys.exit("No config file at %s to edit. Run ./install.sh or copy config/duostick.yaml there." % path)
    return path
def _print_sides(label, sides):
    print("%s: left = %s, right = %s" % (label, sides["left"], sides["right"]))
def cmd_swap_sides(path):
    path = _config_path(path)
    try:
        old, new = config.rewrite_file(path, config.swap_stick_text)
        before, after = config.sticks_summary(old), config.sticks_summary(new)
    except config.ConfigError as e:
        sys.exit("config error: %s" % e)
    _print_sides("Before", before)
    _print_sides("After ", after)
    print("Config updated: %s (backup: %s.bak)" % (path, path))
    _restart_if_running()
def _assign(path, port_by_side):
    """Write ``port_by_side`` ({'left': phys, 'right': phys}) into the config."""
    values = {s: '{ phys: "%s" }' % p for s, p in port_by_side.items()}
    try:
        old, new = config.rewrite_file(path, lambda t: config.set_stick_values(t, values, clear_swap_flag=True))
        before = config.sticks_summary(old)
    except config.ConfigError as e:
        sys.exit("config error: %s" % e)
    _print_sides("Before", before)
    _print_sides("After ", port_by_side)
    print("Config updated: %s (backup: %s.bak)" % (path, path))
def cmd_identify(cfg, timeout=30.0, path=None):
    evdev = devices.require_evdev()
    restart = False
    if _service_active():
        print("The duostick service is running and has exclusive (EVIOCGRAB) access to the sticks,")
        print("so no events can be read from them. Stopping it for now; it will be restarted afterwards.")
        if not _service("stop"):
            sys.exit("Could not stop duostick.service. Run: systemctl --user stop duostick")
        restart = True
        time.sleep(0.5)
    try:
        _identify(cfg, evdev, timeout, path)
    finally:
        if restart:
            print("Restarting duostick service...")
            if not _service("start"):
                print("WARNING: could not restart; run: systemctl --user start duostick")


def _identify(cfg, evdev, timeout, path=None):
    infos = [i for i in devices.list_all() if i["is_t16000m"]]
    if not infos:
        sys.exit("No T.16000M sticks found.")
    matches = config.stick_matches(cfg)
    by_path = {i["path"]: i for i in infos}
    print("Listening on:")
    for p, i in by_path.items():
        print("  %s  phys=%s" % (p, i["phys"]))
    print("Press a button (or pull the trigger) on one stick. Waiting up to %ds; Ctrl-C to quit." % timeout)
    found = []

    async def watch(path):
        dev = evdev.InputDevice(path)
        async for ev in dev.async_read_loop():
            if ev.type == evdev.ecodes.EV_KEY and ev.value == 1:
                i = by_path[path]
                sides = [s for s, m in matches.items() if devices.matches(i, m)]
                print("\nThis is %s (config currently says: %s)" % (path, ", ".join(sides) or "neither"))
                print("  phys: %s" % i["phys"])
                print("  YAML: { phys: \"%s\" }" % i["phys"].split("input")[0])
                for b in i["by_path"]:
                    print("  by-path: %s" % b)
                found.append(path)
                return

    async def main():
        tasks = [asyncio.ensure_future(watch(p)) for p in by_path]
        await asyncio.wait(tasks, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        for t in tasks:
            t.cancel()

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        return
    if not found:
        print("\nNo button events within %ds. Possible causes:" % timeout)
        print("  - another program or a duostick started by hand is grabbing the sticks (check: pgrep -af duostick)")
        print("  - the stick is not on the listed device: compare with `duostick --list-devices`")
        print("  - try again with --identify-timeout 120 to allow more time")
        return
    pressed = by_path[found[0]]
    phys = pressed["phys"].split("input")[0]
    others = sorted({i["phys"].split("input")[0] for i in infos} - {phys})
    sides = [s for s, m in matches.items() if devices.matches(pressed, m)]
    current = sides[0] if sides else None
    print("\nThis stick is currently assigned as: %s" % (current.upper() if current else "neither side"))
    if not sys.stdin.isatty():
        print("Not a terminal: config unchanged. To reverse the sides run: duostick --swap-sides")
        return
    if len(others) != 1:
        print("Cannot assign sides: expected exactly two sticks on different ports (found %d other)." % len(others))
        return
    try:
        ans = input("Is this the LEFT or RIGHT stick? [l/r/Enter=keep] ").strip().lower()
    except EOFError:
        ans = ""
    if ans not in ("l", "r", "left", "right"):
        print("Config unchanged.")
        return
    side = "left" if ans.startswith("l") else "right"
    other = "right" if side == "left" else "left"
    _assign(_config_path(path), {side: phys, other: others[0]})


def main(argv=None):
    p = argparse.ArgumentParser(prog="duostick", description=
"Merge two Thrustmaster T.16000M joysticks into one virtual joystick.")
    p.add_argument("-c", "--config", help="config file (default: ~/.config/duostick/config.yaml, else built-in defaults)")
    p.add_argument("--list-devices", action="store_true", help="list input devices and which ones match left/right")
    p.add_argument("--dry-run", action="store_true", help="print the virtual device layout and exit")
    p.add_argument("--identify", action="store_true", help="press a button on a stick to see which one it is")
    p.add_argument("--identify-timeout", type=float, default=30.0, help="seconds --identify waits for a press (default 30)")
    p.add_argument("--swap-sides", action="store_true", help="exchange the left and right stick ports in the config file and restart the service")
    p.add_argument("--no-grab", action="store_true", help="do not grab the physical sticks (debugging)")
    p.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    p.add_argument("--version", action="version", version="duostick " + __version__)
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(message)s")
    if args.swap_sides:
        cmd_swap_sides(args.config)
        return
    try:
        cfg = config.load(args.config)
    except config.ConfigError as e:
        sys.exit("config error: %s" % e)

    if args.list_devices:
        cmd_list_devices(cfg)
    elif args.dry_run:
        cmd_dry_run(cfg)
    elif args.identify:
        cmd_identify(cfg, args.identify_timeout, args.config)
    else:
        devices.require_evdev()
        from . import daemon
        daemon.run(cfg, cfg["grab"] and not args.no_grab)


if __name__ == "__main__":
    main()
