#!/usr/bin/env python3
"""Show what an SDL3 game sees: joysticks, gamepad classification and live axis events.

Uses X4's bundled libSDL3 by default and sets the same hint X4 sets
(SDL_JOYSTICK_HIDAPI=0). Run it on the host, inside the Steam Linux Runtime:

  ~/.steam/steam/steamapps/common/SteamLinuxRuntime_sniper/run -- python3 tools/sdl_probe.py

or from X4's Steam launch options to capture the exact environment Steam gives X4:

  python3 ~/.local/share/duostick/tools/sdl_probe.py --seconds 20 > /tmp/duostick-probe.txt 2>&1; %command%

Move every axis while it runs.
"""

import argparse
import collections
import ctypes
import os
import sys
import time

X4_SDL = os.path.expanduser("~/.steam/steam/steamapps/common/X4 Foundations/lib/libSDL3.so.0")
EV_AXIS, EV_HAT, EV_BTN_DOWN = 0x600, 0x602, 0x603
EV_ADDED, EV_REMOVED = 0x605, 0x606
EV_GP_AXIS = 0x650


class GUID(ctypes.Structure):
    _fields_ = [("data", ctypes.c_uint8 * 16)]


def load(path):
    lib = ctypes.CDLL(path)
    sig = {
        "SDL_Init": (ctypes.c_bool, [ctypes.c_uint32]),
        "SDL_SetHint": (ctypes.c_bool, [ctypes.c_char_p, ctypes.c_char_p]),
        "SDL_GetVersion": (ctypes.c_int, []),
        "SDL_GetError": (ctypes.c_char_p, []),
        "SDL_GetJoysticks": (ctypes.POINTER(ctypes.c_uint32), [ctypes.POINTER(ctypes.c_int)]),
        "SDL_GetJoystickNameForID": (ctypes.c_char_p, [ctypes.c_uint32]),
        "SDL_GetJoystickPathForID": (ctypes.c_char_p, [ctypes.c_uint32]),
        "SDL_GetJoystickGUIDForID": (GUID, [ctypes.c_uint32]),
        "SDL_GUIDToString": (None, [GUID, ctypes.c_char_p, ctypes.c_int]),
        "SDL_IsGamepad": (ctypes.c_bool, [ctypes.c_uint32]),
        "SDL_GetGamepadMappingForID": (ctypes.c_char_p, [ctypes.c_uint32]),
        "SDL_OpenJoystick": (ctypes.c_void_p, [ctypes.c_uint32]),
        "SDL_GetNumJoystickAxes": (ctypes.c_int, [ctypes.c_void_p]),
        "SDL_GetNumJoystickButtons": (ctypes.c_int, [ctypes.c_void_p]),
        "SDL_GetNumJoystickHats": (ctypes.c_int, [ctypes.c_void_p]),
        "SDL_SetJoystickEventsEnabled": (None, [ctypes.c_bool]),
        "SDL_PumpEvents": (None, []),
        "SDL_PeepEvents": (ctypes.c_int, [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_uint32, ctypes.c_uint32]),
    }
    for name, (res, args) in sig.items():
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = res, args
    return lib


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--lib", default=os.environ.get("DUOSTICK_SDL_LIB", X4_SDL), help="libSDL3 to use (default: X4's)")
    p.add_argument("--seconds", type=float, default=10.0, help="how long to collect events (default 10)")
    p.add_argument("--no-x4-hints", action="store_true", help="do not set SDL_JOYSTICK_HIDAPI=0 like X4 does")
    args = p.parse_args()
    sys.stdout.reconfigure(line_buffering=True)  # keep output if killed

    print("in container: %s" % os.path.exists("/run/pressure-vessel"))
    print("/run/udev present: %s" % os.path.isdir("/run/udev/data"))
    for k in sorted(os.environ):
        if k.startswith(("SDL_", "STEAM_INPUT", "SteamVirtualGamepad", "XDG_SESSION_TYPE")) or "GAMECONTROLLER" in k:
            v = os.environ[k]
            print("env %s=%s" % (k, v if len(v) < 300 else v[:300] + "...(%d chars)" % len(v)))

    lib = load(args.lib)
    v = lib.SDL_GetVersion()
    print("SDL %d.%d.%d from %s" % (v // 1000000, v // 1000 % 1000, v % 1000, args.lib))
    if not args.no_x4_hints:
        lib.SDL_SetHint(b"SDL_JOYSTICK_HIDAPI", b"0")
    if not lib.SDL_Init(0x200 | 0x2000 | 0x4000):  # JOYSTICK | GAMEPAD | EVENTS
        sys.exit("SDL_Init failed: %s" % lib.SDL_GetError())
    lib.SDL_SetJoystickEventsEnabled(True)

    n = ctypes.c_int(0)
    ids = lib.SDL_GetJoysticks(ctypes.byref(n))
    names = {}
    print("%d joystick(s):" % n.value)
    for i in range(n.value):
        jid = ids[i]
        guid = ctypes.create_string_buffer(33)
        lib.SDL_GUIDToString(lib.SDL_GetJoystickGUIDForID(jid), guid, 33)
        name = (lib.SDL_GetJoystickNameForID(jid) or b"?").decode(errors="replace")
        names[jid] = "%d:%s" % (jid, name)
        gp = lib.SDL_IsGamepad(jid)
        print("  id=%d %r path=%s guid=%s gamepad=%s" % (
            jid, name, (lib.SDL_GetJoystickPathForID(jid) or b"").decode(), guid.value.decode(), gp))
        if gp:
            print("    mapping: %s" % (lib.SDL_GetGamepadMappingForID(jid) or b"").decode())
        j = lib.SDL_OpenJoystick(jid)
        if not j:
            print("    open FAILED: %s" % lib.SDL_GetError().decode())
            continue
        print("    axes=%d buttons=%d hats=%d" % (
            lib.SDL_GetNumJoystickAxes(j), lib.SDL_GetNumJoystickButtons(j), lib.SDL_GetNumJoystickHats(j)))

    print("Collecting events for %gs: move every axis, press a button..." % args.seconds, flush=True)
    buf = (ctypes.c_uint8 * 128 * 64)()
    counts = collections.Counter()
    ranges = {}
    end = time.time() + args.seconds
    while time.time() < end:
        lib.SDL_PumpEvents()
        while True:
            got = lib.SDL_PeepEvents(buf, 64, 2, 0, 0xFFFFFFFF)  # SDL_GETEVENT, all types
            if got <= 0:
                break
            for k in range(got):
                ev = bytes(buf[k])
                etype = int.from_bytes(ev[0:4], "little")
                which = names.get(int.from_bytes(ev[16:20], "little"), "?")
                if etype in (EV_AXIS, EV_GP_AXIS):
                    kind = "axis" if etype == EV_AXIS else "gamepad-axis"
                    key = (which, kind, ev[20])
                    val = int.from_bytes(ev[24:26], "little", signed=True)
                    lo, hi = ranges.get(key, (val, val))
                    ranges[key] = (min(lo, val), max(hi, val))
                    counts[key] += 1
                elif etype == EV_HAT:
                    counts[(which, "hat", ev[20])] += 1
                elif etype == EV_BTN_DOWN:
                    counts[(which, "button", ev[20])] += 1
        time.sleep(0.01)
    if not counts:
        print("No joystick events received.")
    for key in sorted(counts, key=str):
        r = ranges.get(key)
        print("  %s %s %d: %d events%s" % (key[0], key[1], key[2], counts[key],
                                         "  range %d..%d" % r if r else ""))


if __name__ == "__main__":
    main()
