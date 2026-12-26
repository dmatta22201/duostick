"""Pure mapping logic (no I/O, no evdev import).

Physical sticks are addressed by logical side ("left" / "right"). A layout
describes which physical control feeds which virtual control, and
``map_event`` translates one physical event into virtual events.
"""

import re
from dataclasses import dataclass, field

EV_KEY = 1
EV_ABS = 3

SIDES = ("left", "right")

# Physical T.16000M controls (evdev codes).
SRC_AXES = {"x": 0x00, "y": 0x01, "twist": 0x05, "slider": 0x06}  # ABS_X, ABS_Y, ABS_RZ, ABS_THROTTLE
SRC_HAT = {"x": 0x10, "y": 0x11}  # ABS_HAT0X, ABS_HAT0Y
SRC_BTN_BASE = 0x120  # BTN_TRIGGER
SRC_BTN_COUNT = 16

# Virtual axes a user may target.
AXIS_TARGETS = {
    "ABS_X": 0x00, "ABS_Y": 0x01, "ABS_Z": 0x02, "ABS_RX": 0x03, "ABS_RY": 0x04,
    "ABS_RZ": 0x05, "ABS_THROTTLE": 0x06, "ABS_RUDDER": 0x07, "ABS_WHEEL": 0x08,
    "ABS_GAS": 0x09, "ABS_BRAKE": 0x0A,
}
AXIS_NAMES = {code: name for name, code in AXIS_TARGETS.items()}
# Game axis N (1-based, as SDL games number them) is evdev code N-1.
AXIS_COUNT = len(AXIS_TARGETS)
# Virtual hats: ABS_HATn -> (x code, y code). Game hat N is ABS_HAT(N-1).
HAT_TARGETS = {"ABS_HAT%d" % n: (0x10 + 2 * n, 0x11 + 2 * n) for n in range(4)}
HAT_COUNT = len(HAT_TARGETS)

# Virtual buttons are numbered 1..56. 1-16 use BTN_JOYSTICK.. (0x120), 17-56 use
# BTN_TRIGGER_HAPPY1..40 (0x2c0..0x2e7). Both are >= BTN_MISC, so SDL/Wine see a joystick.
# Only the buttons listed in the config exist on the virtual device (default 1-32).
VIRTUAL_BUTTON_COUNT = 56

# Hat positions usable as button sources (<side>.hat.<position>): (x, y) of the hat.
# A hat-position button is pressed only while the hat is at exactly that position, so at
# most one of a hat's eight buttons is down at a time (up-right presses only hat.upright).
HAT_POSITIONS = {
    "up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0),
    "upleft": (-1, -1), "upright": (1, -1), "downleft": (-1, 1), "downright": (1, 1),
}


def virtual_button_code(number):
    if 1 <= number <= 16:
        return 0x120 + number - 1
    if 17 <= number <= VIRTUAL_BUTTON_COUNT:
        return 0x2C0 + number - 17
    raise ValueError("virtual button number must be 1..%d, got %r" % (VIRTUAL_BUTTON_COUNT, number))


OUT_MIN, OUT_MAX = -32767, 32767
HAT_MIN, HAT_MAX = -1, 1
AXIS_FUZZ = 16

# Used only when a physical stick is not connected (dry-run) or lacks the axis.
FALLBACK_RANGES = {0x00: (0, 16383), 0x01: (0, 16383), 0x05: (0, 255), 0x06: (0, 255)}

_SRC_RE = re.compile(r"^(left|right)\.(?:(x|y|twist|slider|hat)|btn\.(\d+)|hat\.(%s))$"
                     % "|".join(HAT_POSITIONS))


class MappingError(ValueError):
    pass


def parse_source(text, where):
    """Return (side, kind, arg): kind is 'axis' (arg=name), 'hat', 'button' (arg=1..16)
    or 'hatdir' (arg=a HAT_POSITIONS name, e.g. 'up' or 'upright')."""
    m = _SRC_RE.match(text) if isinstance(text, str) else None
    if not m:
        raise MappingError("%s: invalid control %r (expected e.g. left.x, right.hat, left.btn.3, right.hat.up, "
                           "right.hat.upright)" % (where, text))
    side, ctrl, btn, hatdir = m.groups()
    if hatdir is not None:
        return side, "hatdir", hatdir
    if btn is not None:
        n = int(btn)
        if not 1 <= n <= SRC_BTN_COUNT:
            raise MappingError("%s: button number in %r must be 1..%d" % (where, text, SRC_BTN_COUNT))
        return side, "button", n
    if ctrl == "hat":
        return side, "hat", None
    return side, "axis", ctrl


def scale_axis(value, src_min, src_max, out_min=OUT_MIN, out_max=OUT_MAX,
               invert=False, deadzone=0.0, centered=True):
    """Scale ``value`` from the source range to the output range."""
    if src_max == src_min:
        return (out_min + out_max) // 2
    n = (value - src_min) / (src_max - src_min) * 2.0 - 1.0
    n = max(-1.0, min(1.0, n))
    if invert:
        n = -n
    if centered and deadzone > 0.0:
        a = abs(n)
        n = 0.0 if a <= deadzone else (1.0 if n > 0 else -1.0) * (a - deadzone) / (1.0 - deadzone)
    return int(round(out_min + (n + 1.0) / 2.0 * (out_max - out_min)))


@dataclass
class AxisMap:
    target: str
    target_code: int
    side: str
    source: str
    src_code: int
    src_min: int
    src_max: int
    invert: bool
    deadzone: float
    centered: bool
    assumed_range: bool = False


@dataclass
class HatMap:
    target: str
    side: str
    source: str
    x_code: int
    y_code: int


@dataclass
class ButtonMap:
    number: int
    target_code: int
    side: str
    source: str
    src_code: int = None       # physical button code (src_type EV_KEY)
    src_type: int = EV_KEY     # EV_ABS: a hat position; pressed while the hat is at hat_pos
    hat_pos: tuple = None


@dataclass
class Layout:
    axes: list = field(default_factory=list)
    hats: list = field(default_factory=list)
    buttons: list = field(default_factory=list)
    route: dict = field(default_factory=dict)  # (side, etype, src_code) -> [action, ...]
    # Hat-position buttons, per side. Their state is decided from the hat's (x, y) once per
    # physical report (hat_button_events), because x and y arrive as separate events: moving
    # from up to right passes through (1, -1) between them, which must not press upright.
    hat_buttons: dict = field(default_factory=dict)   # side -> [ButtonMap, ...]
    hat_state: dict = field(default_factory=dict)     # side -> [x, y]
    hat_sent: dict = field(default_factory=dict)      # virtual code -> last value written

    # Games number axes, hats and buttons by their order among the codes the device has, so a
    # gap (e.g. axis1, axis2, axis4) would make axis4 show up as "Axis 3". To keep game numbers
    # equal to the numbers in the profile, every slot below the highest one used is created;
    # unused slots never change (axes rest at centre, hats at 0, buttons released).
    def filler_axes(self):
        used = {a.target_code for a in self.axes}
        top = max(used, default=-1)
        return [c for c in range(top + 1) if c not in used]

    def filler_hats(self):
        used = {(h.x_code - 0x10) // 2 for h in self.hats}
        top = max(used, default=-1)
        return [n for n in range(top + 1) if n not in used]

    def filler_buttons(self):
        used = {b.number for b in self.buttons}
        top = max(used, default=0)
        return [n for n in range(1, top + 1) if n not in used]

    def abs_codes(self):
        """Sorted list of (virtual code, min, max, fuzz, flat), including filler slots."""
        out = [(a.target_code, OUT_MIN, OUT_MAX, AXIS_FUZZ, 0) for a in self.axes]
        out += [(c, OUT_MIN, OUT_MAX, AXIS_FUZZ, 0) for c in self.filler_axes()]
        hat_idx = [(h.x_code - 0x10) // 2 for h in self.hats] + self.filler_hats()
        for n in hat_idx:
            out.append((0x10 + 2 * n, HAT_MIN, HAT_MAX, 0, 0))
            out.append((0x11 + 2 * n, HAT_MIN, HAT_MAX, 0, 0))
        return sorted(out)

    def key_codes(self):
        """Sorted button codes, including filler buttons."""
        return sorted([b.target_code for b in self.buttons] +
                      [virtual_button_code(n) for n in self.filler_buttons()])


def build_layout(cfg, caps=None):
    """Build a Layout from a validated config dict (see config.py).

    ``caps`` maps side -> {abs_code: (min, max)} read from the physical sticks.
    """
    caps = caps or {}
    layout = Layout()
    targets = set()

    def claim(code_key, name):
        if code_key in targets:
            raise MappingError("%s: virtual target used twice" % name)
        targets.add(code_key)

    for target, spec in cfg["axes"].items():
        where = "axes.%s" % target
        side, kind, arg = parse_source(spec["source"], where + ".source")
        if kind != "axis":
            raise MappingError("%s.source: %r is not an axis" % (where, spec["source"]))
        claim(("abs", AXIS_TARGETS[target]), where)
        src_code = SRC_AXES[arg]
        rng = caps.get(side, {}).get(src_code)
        assumed = rng is None
        if assumed:
            rng = FALLBACK_RANGES[src_code]
        layout.axes.append(AxisMap(
            target, AXIS_TARGETS[target], side, spec["source"], src_code, rng[0], rng[1],
            spec["invert"], spec["deadzone"],
            spec["centered"] if spec["centered"] is not None else arg != "slider", assumed))

    for target, spec in cfg["hats"].items():
        where = "hats.%s" % target
        side, kind, _ = parse_source(spec["source"], where + ".source")
        if kind != "hat":
            raise MappingError("%s.source: %r is not a hat" % (where, spec["source"]))
        xc, yc = HAT_TARGETS[target]
        claim(("abs", xc), where)
        layout.hats.append(HatMap(target, side, spec["source"], xc, yc))

    for number, source in cfg["buttons"].items():
        where = "buttons.%d" % number
        if source is None:
            continue
        side, kind, arg = parse_source(source, where)
        code = virtual_button_code(number)
        if kind == "button":
            claim(("key", code), where)
            layout.buttons.append(ButtonMap(number, code, side, source, SRC_BTN_BASE + arg - 1))
        elif kind == "hatdir":
            claim(("key", code), where)
            b = ButtonMap(number, code, side, source, None, EV_ABS, HAT_POSITIONS[arg])
            layout.buttons.append(b)
            layout.hat_buttons.setdefault(side, []).append(b)
        else:
            raise MappingError("%s: %r is not a button or hat direction" % (where, source))
    layout.buttons.sort(key=lambda b: b.number)

    # A virtual ABS code may not be shared between an axis and a hat.
    abs_seen = {}
    for code, *_ in layout.abs_codes():
        if code in abs_seen:
            raise MappingError("virtual ABS code 0x%02x is used by both an axis and a hat" % code)
        abs_seen[code] = True

    for a in layout.axes:
        layout.route.setdefault((a.side, EV_ABS, a.src_code), []).append(a)
    for h in layout.hats:
        layout.route.setdefault((h.side, EV_ABS, SRC_HAT["x"]), []).append((h, h.x_code))
        layout.route.setdefault((h.side, EV_ABS, SRC_HAT["y"]), []).append((h, h.y_code))
    for b in layout.buttons:
        if b.src_type == EV_KEY:
            layout.route.setdefault((b.side, EV_KEY, b.src_code), []).append(b)
    return layout


def map_event(layout, side, etype, code, value):
    """Translate one physical event into a list of (type, code, value) virtual events.
    Hat-position buttons are not emitted here; see hat_button_events."""
    if etype == EV_ABS and side in layout.hat_buttons and code in (SRC_HAT["x"], SRC_HAT["y"]):
        st = layout.hat_state.setdefault(side, [0, 0])
        st[0 if code == SRC_HAT["x"] else 1] = max(HAT_MIN, min(HAT_MAX, value))
    out = []
    for m in layout.route.get((side, etype, code), ()):
        if isinstance(m, AxisMap):
            out.append((EV_ABS, m.target_code,
                        scale_axis(value, m.src_min, m.src_max, OUT_MIN, OUT_MAX,
                                   m.invert, m.deadzone, m.centered)))
        elif isinstance(m, ButtonMap):
            out.append((EV_KEY, m.target_code, 1 if value else 0))
        else:  # (HatMap, virtual code): a hat mapped as a hat passes every position through
            out.append((EV_ABS, m[1], max(HAT_MIN, min(HAT_MAX, value))))
    return out


def hat_button_events(layout, side):
    """Virtual button events for ``side``'s hat-position buttons, from the hat position seen so
    far. Call at the end of each physical report (SYN_REPORT). Only changes are returned."""
    out = []
    pos = tuple(layout.hat_state.get(side, (0, 0)))
    for b in layout.hat_buttons.get(side, ()):
        v = 1 if pos == b.hat_pos else 0
        if layout.hat_sent.get(b.target_code) != v:
            layout.hat_sent[b.target_code] = v
            out.append((EV_KEY, b.target_code, v))
    return out


def describe_layout(layout):
    """Human-readable layout (used by --dry-run), numbered the way games show it."""
    by_code = {a.target_code: a for a in layout.axes}
    n_axes = len(layout.axes) + len(layout.filler_axes())
    lines = ["Axes (%d; virtual range %d..%d):" % (n_axes, OUT_MIN, OUT_MAX)]
    for code in range(n_axes):
        a = by_code.get(code)
        if a is None:
            lines.append("  axis%-2d %-14s (unused, stays centred)  [evdev %s]" % (code + 1, "", AXIS_NAMES[code]))
            continue
        extra = ["src range %d..%d" % (a.src_min, a.src_max)]
        if a.invert:
            extra.append("inverted")
        if a.deadzone:
            extra.append("deadzone %.0f%%" % (a.deadzone * 100))
        if not a.centered:
            extra.append("uncentered")
        if a.assumed_range:
            extra.append("source range ASSUMED")
        lines.append("  axis%-2d <- %-13s %s  [evdev %s]" % (code + 1, a.source, ", ".join(extra), a.target))
    by_hat = {(h.x_code - 0x10) // 2: h for h in layout.hats}
    n_hats = len(layout.hats) + len(layout.filler_hats())
    lines.append("Hats (%d):" % n_hats)
    for n in range(n_hats):
        h = by_hat.get(n)
        lines.append("  hat%-3d <- %s" % (n + 1, h.source if h else "(unused)"))
    by_btn = {b.number: b for b in layout.buttons}
    n_btns = len(layout.buttons) + len(layout.filler_buttons())
    lines.append("Buttons (%d):" % n_btns)
    for n in range(1, n_btns + 1):
        b = by_btn.get(n)
        lines.append("  button%-2d <- %s" % (n, b.source if b else "(unused)"))
    lines.append("Total on the virtual device: %d axes, %d hats, %d buttons" % (n_axes, n_hats, n_btns))
    return "\n".join(lines)
