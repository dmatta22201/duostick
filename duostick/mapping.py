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
# Virtual hats: ABS_HATn -> (x code, y code).
HAT_TARGETS = {"ABS_HAT%d" % n: (0x10 + 2 * n, 0x11 + 2 * n) for n in range(4)}

# Virtual buttons are numbered 1..56. 1-16 use BTN_JOYSTICK.. (0x120), 17-56 use
# BTN_TRIGGER_HAPPY1..40 (0x2c0..0x2e7). Both are >= BTN_MISC, so SDL/Wine see a joystick.
# Only the buttons listed in the config exist on the virtual device (default 1-32).
VIRTUAL_BUTTON_COUNT = 56

# Hat directions usable as button sources (<side>.hat.<dir>): (hat axis, value).
HAT_DIRECTIONS = {"up": ("y", -1), "down": ("y", 1), "left": ("x", -1), "right": ("x", 1)}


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

_SRC_RE = re.compile(r"^(left|right)\.(?:(x|y|twist|slider|hat)|btn\.(\d+)|hat\.(up|down|left|right))$")


class MappingError(ValueError):
    pass


def parse_source(text, where):
    """Return (side, kind, arg): kind is 'axis' (arg=name), 'hat', 'button' (arg=1..16)
    or 'hatdir' (arg=up/down/left/right)."""
    m = _SRC_RE.match(text) if isinstance(text, str) else None
    if not m:
        raise MappingError("%s: invalid source %r (expected e.g. left.x, right.hat, left.btn.3, right.hat.up)"
                           % (where, text))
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
    src_code: int
    src_type: int = EV_KEY  # EV_ABS: pressed while the hat axis src_code equals hat_value
    hat_value: int = 0


@dataclass
class Layout:
    axes: list = field(default_factory=list)
    hats: list = field(default_factory=list)
    buttons: list = field(default_factory=list)
    route: dict = field(default_factory=dict)  # (side, etype, src_code) -> [action, ...]

    def abs_codes(self):
        """Sorted list of (virtual code, min, max, fuzz, flat)."""
        out = [(a.target_code, OUT_MIN, OUT_MAX, AXIS_FUZZ, 0) for a in self.axes]
        for h in self.hats:
            out.append((h.x_code, HAT_MIN, HAT_MAX, 0, 0))
            out.append((h.y_code, HAT_MIN, HAT_MAX, 0, 0))
        return sorted(out)

    def key_codes(self):
        return sorted(b.target_code for b in self.buttons)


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
            hat_axis, hat_value = HAT_DIRECTIONS[arg]
            layout.buttons.append(ButtonMap(number, code, side, source, SRC_HAT[hat_axis], EV_ABS, hat_value))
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
        layout.route.setdefault((b.side, b.src_type, b.src_code), []).append(b)
    return layout


def map_event(layout, side, etype, code, value):
    """Translate one physical event into a list of (type, code, value) virtual events."""
    out = []
    for m in layout.route.get((side, etype, code), ()):
        if isinstance(m, AxisMap):
            out.append((EV_ABS, m.target_code,
                        scale_axis(value, m.src_min, m.src_max, OUT_MIN, OUT_MAX,
                                   m.invert, m.deadzone, m.centered)))
        elif isinstance(m, ButtonMap):
            if m.src_type == EV_ABS:
                out.append((EV_KEY, m.target_code, 1 if value == m.hat_value else 0))
            else:
                out.append((EV_KEY, m.target_code, 1 if value else 0))
        else:  # (HatMap, virtual code)
            out.append((EV_ABS, m[1], max(HAT_MIN, min(HAT_MAX, value))))
    return out


def describe_layout(layout):
    """Human-readable layout (used by --dry-run)."""
    lines = ["Axes (virtual range %d..%d, fuzz %d, flat 0):" % (OUT_MIN, OUT_MAX, AXIS_FUZZ)]
    for a in sorted(layout.axes, key=lambda a: a.target_code):
        extra = []
        if a.invert:
            extra.append("inverted")
        if a.deadzone:
            extra.append("deadzone %.0f%%" % (a.deadzone * 100))
        if not a.centered:
            extra.append("uncentered")
        if a.assumed_range:
            extra.append("source range ASSUMED")
        lines.append("  %-13s (0x%02x) <- %-13s src range %d..%d %s" % (
            a.target, a.target_code, a.source, a.src_min, a.src_max, ", ".join(extra)))
    lines.append("Hats (virtual range %d..%d):" % (HAT_MIN, HAT_MAX))
    for h in layout.hats:
        lines.append("  %-13s (0x%02x/0x%02x) <- %s" % (h.target, h.x_code, h.y_code, h.source))
    lines.append("Buttons (%d):" % len(layout.buttons))
    for b in layout.buttons:
        lines.append("  button %-2d (0x%03x) <- %s" % (b.number, b.target_code, b.source))
    lines.append("Total: %d axes, %d hats, %d buttons (%d ABS codes)" % (
        len(layout.axes), len(layout.hats), len(layout.buttons), len(layout.abs_codes())))
    return "\n".join(lines)
