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
    """File to edit: ``path`` if given, else the active profile, else the user's config.yaml."""
    path = path or config.active_path() or os.path.join(config.config_dir(), config.DEFAULT_PROFILE)
    if not os.path.exists(path):
        sys.exit("No config file at %s to edit. Run ./install.sh or copy config/config.yaml there." % path)
    return path
def _is_active(path):
    active = config.active_path()
    return bool(active) and os.path.abspath(path) == os.path.abspath(active)
def cmd_profiles():
    active, default = config.active_path(), config.default_profile_path()
    print("Profiles in %s:" % config.config_dir())
    names = config.list_profiles()
    for n in names:
        path = os.path.join(config.config_dir(), n)
        tags = []
        if active and os.path.abspath(path) == os.path.abspath(active):
            tags.append("active")
        if os.path.abspath(path) == os.path.abspath(default):
            tags.append("default")
        print("  %s %s%s" % ("*" if "active" in tags else " ", n, "  (%s)" % ", ".join(tags) if tags else ""))
    if not names:
        print("  (none)")
    if active and not config.in_config_dir(active):
        print("  * %s  (active, outside the config dir)" % active)
    print("* = active. Switch with: duostick --config NAME")
def cmd_status():
    path, why = config.resolve_startup()
    print("Active profile : %s" % (path or "(built-in defaults)"))
    print("Chosen by      : %s" % why)
    try:
        st = config.load_settings()
        print("Default profile: %s" % config.default_profile_path())
        print("startup_profile: %s" % st["startup_profile"])
    except config.ConfigError as e:
        print("Settings       : error: %s" % e)
    print("Service        : %s" % ("active" if _service_active() else "not running"))
    try:
        cfg = config.load(path)
        found = devices.find_sticks(config.stick_matches(cfg))
        print("Sticks         : left=%s right=%s" % (found["left"] or "NOT FOUND", found["right"] or "NOT FOUND"))
    except (config.ConfigError, SystemExit, OSError) as e:
        print("Sticks         : unknown (%s)" % (e if str(e) else type(e).__name__))
def cmd_activate(path):
    """Validate ``path`` (a profile file), make it the active profile, restart the service."""
    try:
        config.load(path)
    except config.ConfigError as e:
        sys.exit("config error: %s\nNothing changed; the current profile keeps running." % e)
    config.set_active(path)
    print("Active profile: %s" % path)
    _restart_if_running()
def _print_sides(label, sides):
    print("%s: left = %s, right = %s" % (label, sides["left"], sides["right"]))
def _sticks_file(path):
    """(file holding the stick ports, applies_to_all_profiles). settings.yaml when it has a
    ``sticks:`` section; otherwise the profile (files written before the ports moved)."""
    if config.settings_has_sticks():
        return config.settings_path(), True
    return _config_path(path), False
def cmd_swap_sides(path):
    path, shared = _sticks_file(path)
    restart = shared or _is_active(path)
    try:
        old, new = config.rewrite_file(path, config.swap_stick_text)
        before, after = config.sticks_summary(old), config.sticks_summary(new)
    except config.ConfigError as e:
        sys.exit("config error: %s" % e)
    _print_sides("Before", before)
    _print_sides("After ", after)
    print("Config updated: %s (backup: %s.bak)" % (path, path))
    if restart:
        _restart_if_running()
    else:
        print("This is not the active profile, so the service was not restarted.")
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
    _assign(_sticks_file(path)[0], {side: phys, other: others[0]})


def main(argv=None):
    p = argparse.ArgumentParser(prog="duostick", description=
"Merge two Thrustmaster T.16000M joysticks into one virtual joystick.")
    p.add_argument("-c", "--config", metavar="PROFILE",
                   help="profile name in ~/.config/duostick (x4, x4.yaml) or a path. Alone, a profile in that "
                        "directory becomes the active one and the service restarts; with --dry-run, "
                        "--list-devices, --identify or --swap-sides it only selects the file to use")
    p.add_argument("--profiles", action="store_true", help="list profiles, marking the active and default one")
    p.add_argument("--status", action="store_true", help="show the active profile, settings and service state")
    p.add_argument("--foreground", action="store_true", help="run the merger in this process with the selected profile (no activation)")
    p.add_argument("--list-devices", action="store_true", help="list input devices and which ones match left/right")
    p.add_argument("--dry-run", action="store_true", help="print the virtual device layout and exit")
    p.add_argument("--identify", action="store_true", help="press a button on a stick to see which one it is")
    p.add_argument("--identify-timeout", type=float, default=30.0, help="seconds --identify waits for a press (default 30)")
    p.add_argument("--swap-sides", action="store_true", help="exchange the left and right stick ports in settings.yaml (all profiles) and restart the service")
    p.add_argument("--no-grab", action="store_true", help="do not grab the physical sticks (debugging)")
    p.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    p.add_argument("--version", action="version", version="duostick " + __version__)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(message)s")
    try:
        config.ensure_settings()
    except OSError as e:
        logging.warning("cannot create settings file: %s", e)
    if args.profiles:
        cmd_profiles()
        return
    if args.status:
        cmd_status()
        return
    path = None
    if args.config:
        try:
            path = config.resolve_profile(args.config)
        except config.ConfigError as e:
            sys.exit("config error: %s" % e)
    if args.swap_sides:
        cmd_swap_sides(path)
        return
    other = (args.list_devices or args.dry_run or args.identify or args.foreground or args.no_grab)
    if path and not other and config.in_config_dir(path):
        cmd_activate(path)
        return
    try:
        cfg = config.load(path)
    except config.ConfigError as e:
        sys.exit("config error: %s" % e)
    if args.list_devices:
        cmd_list_devices(cfg)
    elif args.dry_run:
        cmd_dry_run(cfg)
    elif args.identify:
        cmd_identify(cfg, args.identify_timeout, path)
    else:
        if path:
            logging.info("running in the foreground with %s (not activated)", path)
        devices.require_evdev()
        from . import daemon
        daemon.run(cfg, cfg["grab"] and not args.no_grab)
if __name__ == "__main__":
    main()
