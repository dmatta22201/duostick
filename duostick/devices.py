"""Discover physical sticks. evdev is imported lazily so --dry-run works without it."""

import glob
import os
import sys

THRUSTMASTER_VID = 0x044F
T16000M_PID = 0xB10A

EVDEV_HINT = ("python3-evdev is not installed. Install it with:\n"
              "    sudo apt install python3-evdev\n"
              "or use a venv: python3 -m venv --system-site-packages .venv && .venv/bin/pip install evdev")


def require_evdev():
    try:
        import evdev
    except ImportError:
        sys.exit(EVDEV_HINT)
    return evdev


def by_path_links():
    """Map real event node path -> list of /dev/input/by-path names."""
    out = {}
    for link in sorted(glob.glob("/dev/input/by-path/*event-joystick")):
        out.setdefault(os.path.realpath(link), []).append(os.path.basename(link))
    return out


def list_all():
    """Return info dicts for every readable evdev device."""
    evdev = require_evdev()
    links = by_path_links()
    infos = []
    for path in evdev.list_devices():
        try:
            dev = evdev.InputDevice(path)
        except OSError:
            continue
        infos.append({
            "path": path, "name": dev.name, "phys": dev.phys or "", "uniq": dev.uniq or "",
            "vid": dev.info.vendor, "pid": dev.info.product,
            "by_path": links.get(os.path.realpath(path), []),
            "is_t16000m": dev.info.vendor == THRUSTMASTER_VID and dev.info.product == T16000M_PID,
        })
        dev.close()
    return sorted(infos, key=lambda i: i["path"])


def matches(info, match):
    if match.get("phys") and match["phys"] not in info["phys"]:
        return False
    if match.get("uniq") and match["uniq"] != info["uniq"]:
        return False
    return True


def find_sticks(cfg_matches, infos=None):
    """Return ({'left': path|None, 'right': path|None}); only T.16000M devices are candidates.

    A device matching both sides, or one side matching several devices, is
    reported as missing for the ambiguous side (ambiguity is never guessed).
    """
    infos = list_all() if infos is None else infos
    cands = [i for i in infos if i["is_t16000m"]]
    found = {}
    for side, m in cfg_matches.items():
        hits = [i for i in cands if matches(i, m)]
        found[side] = hits[0]["path"] if len(hits) == 1 else None
    if found["left"] and found["left"] == found["right"]:
        return {"left": None, "right": None}
    return found


def read_caps(dev):
    """Return {abs_code: (min, max)} for a physical device."""
    from evdev import ecodes
    return {code: (ai.min, ai.max) for code, ai in dev.capabilities().get(ecodes.EV_ABS, [])}
