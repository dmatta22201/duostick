"""Command line entry point."""

import argparse
import asyncio
import logging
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


def cmd_identify(cfg, timeout=30.0):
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
        _identify(cfg, evdev, timeout)
    finally:
        if restart:
            print("Restarting duostick service...")
            if not _service("start"):
                print("WARNING: could not restart; run: systemctl --user start duostick")


def _identify(cfg, evdev, timeout):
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


def main():
        await asyncio.wait([asyncio.ensure_future(watch(p)) for p in by_path],
                           return_when=asyncio.FIRST_COMPLETED)

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass


def main(argv=None):
    p = argparse.ArgumentParser(prog="duostick", description=
"Merge two Thrustmaster T.16000M joysticks into one virtual joystick.")
    p.add_argument("-c", "--config", help="config file (default: ~/.config/duostick/config.yaml, else built-in defaults)")
    p.add_argument("--list-devices", action="store_true", help="list input devices and which ones match left/right")
    p.add_argument("--dry-run", action="store_true", help="print the virtual device layout and exit")
    p.add_argument("--identify", action="store_true", help="press a button on a stick to see which one it is")
    p.add_argument("--identify-timeout", type=float, default=30.0, help="seconds --identify waits for a press (default 30)")
    p.add_argument("--no-grab", action="store_true", help="do not grab the physical sticks (debugging)")
    p.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    p.add_argument("--version", action="version", version="duostick " + __version__)
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(message)s")
    try:
        cfg = config.load(args.config)
    except config.ConfigError as e:
        sys.exit("config error: %s" % e)

    if args.list_devices:
        cmd_list_devices(cfg)
    elif args.dry_run:
        cmd_dry_run(cfg)
    elif args.identify:
        cmd_identify(cfg, args.identify_timeout)
    else:
        devices.require_evdev()
        from . import daemon
        daemon.run(cfg, cfg["grab"] and not args.no_grab)


if __name__ == "__main__":
    main()
