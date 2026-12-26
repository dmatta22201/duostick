"""Merger daemon: waits for both sticks, creates the virtual device, forwards events."""

import asyncio
import logging
import signal

from . import devices
from .config import stick_matches
from .mapping import EV_ABS, EV_KEY, SIDES, SRC_HAT, build_layout, hat_button_events, map_event

log = logging.getLogger("duostick")

POLL_SECONDS = 2.0
VIRTUAL_VENDOR = 0x044F
VIRTUAL_PRODUCT = 0xD001  # fake; differs from the real b10a on purpose
VIRTUAL_VERSION = 1


def _open_sticks(evdev, paths):
    opened = {}
    try:
        for side in SIDES:
            opened[side] = evdev.InputDevice(paths[side])
    except Exception:
        for d in opened.values():
            d.close()
        raise
    return opened


def _create_uinput(evdev, layout, name):
    from evdev import AbsInfo, UInput, ecodes
    abs_caps = [(code, AbsInfo(0, lo, hi, fuzz, flat, 0)) for code, lo, hi, fuzz, flat in layout.abs_codes()]
    events = {ecodes.EV_ABS: abs_caps, ecodes.EV_KEY: layout.key_codes()}
    return UInput(events, name=name, vendor=VIRTUAL_VENDOR, product=VIRTUAL_PRODUCT,
                  version=VIRTUAL_VERSION, bustype=ecodes.BUS_USB)


def _sync_state(layout, side, dev, ui):
    """Push the current physical state of ``dev`` to the virtual device."""
    pressed = set(dev.active_keys())
    for b in layout.buttons:
        if b.side == side and b.src_type == EV_KEY:  # hat-direction buttons are set below
            ui.write(EV_KEY, b.target_code, 1 if b.src_code in pressed else 0)
    codes = {code for (s, etype, code) in layout.route if s == side and etype == EV_ABS}
    if side in layout.hat_buttons:
        codes |= {SRC_HAT["x"], SRC_HAT["y"]}
    for code in sorted(codes):
        try:
            value = dev.absinfo(code).value
        except Exception:
            continue
        for t, c, v in map_event(layout, side, EV_ABS, code, value):
            ui.write(t, c, v)
    for t, c, v in hat_button_events(layout, side):
        ui.write(t, c, v)
    ui.syn()


async def _forward(layout, side, dev, ui):
    from evdev import ecodes
    dropped = False
    async for ev in dev.async_read_loop():
        if ev.type == ecodes.EV_SYN:
            if ev.code == ecodes.SYN_DROPPED:
                dropped = True
            elif ev.code == ecodes.SYN_REPORT:
                if dropped:
                    dropped = False
                    _sync_state(layout, side, dev, ui)
                else:
                    for t, c, v in hat_button_events(layout, side):
                        ui.write(t, c, v)
                    ui.syn()
        elif not dropped and ev.type in (EV_ABS, EV_KEY):
            for t, c, v in map_event(layout, side, ev.type, ev.code, ev.value):
                ui.write(t, c, v)


async def _session(cfg, paths, grab, stop):
    evdev = devices.require_evdev()
    physical = _open_sticks(evdev, paths)
    ui = None
    grabbed = []
    try:
        caps = {side: devices.read_caps(d) for side, d in physical.items()}
        layout = build_layout(cfg, caps)
        if grab:
            for side, d in physical.items():
                d.grab()
                grabbed.append(d)
        ui = _create_uinput(evdev, layout, cfg["device_name"])
        for side, d in physical.items():
            _sync_state(layout, side, d, ui)
        log.info("virtual device '%s' created at %s (left=%s right=%s, grab=%s)",
                 cfg["device_name"], ui.device.path, paths["left"], paths["right"], grab)
        tasks = [asyncio.ensure_future(_forward(layout, s, d, ui)) for s, d in physical.items()]
        stop_task = asyncio.ensure_future(stop.wait())
        done, pending = await asyncio.wait(tasks + [stop_task], return_when=asyncio.FIRST_COMPLETED)
        for t in pending:
            t.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for t in done:
            if t is not stop_task and t.exception():
                log.warning("stick disconnected or read failed: %s", t.exception())
    finally:
        if ui is not None:
            try:  # release everything so nothing stays stuck in games
                for b in layout.buttons:
                    ui.write(EV_KEY, b.target_code, 0)
                ui.syn()
            except Exception:
                pass
            ui.close()
            log.info("virtual device removed")
        for d in grabbed:
            try:
                d.ungrab()
            except OSError:
                pass
        for d in physical.values():
            d.close()


async def _main(cfg, grab):
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    matches = stick_matches(cfg)
    waiting_logged = False
    while not stop.is_set():
        paths = devices.find_sticks(matches)
        if paths["left"] and paths["right"]:
            waiting_logged = False
            try:
                await _session(cfg, paths, grab, stop)
            except PermissionError as e:
                log.error("permission denied (%s). Is /dev/uinput writable? See docs/troubleshooting.md.", e)
            except OSError as e:
                log.error("session failed: %s", e)
            if stop.is_set():
                break
        elif not waiting_logged:
            missing = [s for s in SIDES if not paths[s]]
            log.info("waiting for stick(s): %s", ", ".join(missing))
            waiting_logged = True
        try:
            await asyncio.wait_for(stop.wait(), POLL_SECONDS)
        except asyncio.TimeoutError:
            pass


def run(cfg, grab):
    asyncio.run(_main(cfg, grab))
