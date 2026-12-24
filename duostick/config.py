"""Load and validate the YAML config. Missing sections fall back to the defaults.

If the user supplies a whole section (``axes``, ``hats``, ``buttons``), it
replaces the default section; unlisted virtual controls are then unmapped.
"""

import copy
import os
import re
import shutil

from .mapping import (AXIS_TARGETS, HAT_TARGETS, VIRTUAL_BUTTON_COUNT, MappingError,
                      SIDES, build_layout, parse_source)

DEFAULT_NAME = "Duostick Virtual Joystick"
USER_CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                           "duostick", "config.yaml")

# Which stick is physically left is a guess; use `duostick --identify` to check.
DEFAULT_STICKS = {
    "left": {"phys": "usb-0000:0e:00.3-4.4/", "uniq": None},
    "right": {"phys": "usb-0000:0e:00.3-4.3/", "uniq": None},
}


def default_config():
    axes = {
        "ABS_X": {"source": "left.x"},
        "ABS_Y": {"source": "left.y"},
        "ABS_Z": {"source": "left.slider"},
        "ABS_RZ": {"source": "left.twist", "deadzone": 0.05},
        "ABS_RX": {"source": "right.x"},
        "ABS_RY": {"source": "right.y"},
        "ABS_THROTTLE": {"source": "right.slider"},
        "ABS_RUDDER": {"source": "right.twist", "deadzone": 0.05},
    }
    buttons = {n: "left.btn.%d" % n for n in range(1, 17)}
    buttons.update({n + 16: "right.btn.%d" % n for n in range(1, 17)})
    return {
        "device_name": DEFAULT_NAME,
        "grab": True,
        "swap_sides": False,
        "sticks": copy.deepcopy(DEFAULT_STICKS),
        "axes": axes,
        "hats": {"ABS_HAT0": {"source": "left.hat"}, "ABS_HAT1": {"source": "right.hat"}},
        "buttons": buttons,
    }


class ConfigError(ValueError):
    pass


def _check_keys(d, allowed, where):
    if not isinstance(d, dict):
        raise ConfigError("%s: expected a mapping" % where)
    for k in d:
        if k not in allowed:
            raise ConfigError("%s.%s: unknown key (allowed: %s)" % (where, k, ", ".join(sorted(allowed))))


def validate(raw):
    """Merge ``raw`` over the defaults and return a normalized config dict."""
    cfg = default_config()
    raw = raw or {}
    _check_keys(raw, set(cfg), "config")

    for key in ("device_name", "grab", "swap_sides"):
        if key in raw:
            cfg[key] = raw[key]
    if not isinstance(cfg["device_name"], str) or not cfg["device_name"]:
        raise ConfigError("device_name: must be a non-empty string")
    for key in ("grab", "swap_sides"):
        if not isinstance(cfg[key], bool):
            raise ConfigError("%s: must be true or false" % key)

    if "sticks" in raw:
        _check_keys(raw["sticks"], set(SIDES), "sticks")
        for side, m in raw["sticks"].items():
            _check_keys(m, {"phys", "uniq"}, "sticks.%s" % side)
            cfg["sticks"][side] = {"phys": m.get("phys"), "uniq": m.get("uniq")}
    for side in SIDES:
        m = cfg["sticks"][side]
        if not m["phys"] and not m["uniq"]:
            raise ConfigError("sticks.%s: needs 'phys' or 'uniq'" % side)

    if "axes" in raw:
        cfg["axes"] = {}
        _check_keys(raw["axes"], set(AXIS_TARGETS), "axes")
        for target, spec in raw["axes"].items():
            where = "axes.%s" % target
            if isinstance(spec, str):
                spec = {"source": spec}
            _check_keys(spec, {"source", "invert", "deadzone", "centered"}, where)
            cfg["axes"][target] = spec
    norm = {}
    for target, spec in cfg["axes"].items():
        where = "axes.%s" % target
        if "source" not in spec:
            raise ConfigError("%s: missing 'source'" % where)
        dz = spec.get("deadzone", 0.0)
        if isinstance(dz, bool) or not isinstance(dz, (int, float)) or not 0.0 <= dz < 1.0:
            raise ConfigError("%s.deadzone: must be a number >= 0 and < 1" % where)
        for opt in ("invert", "centered"):
            if spec.get(opt) is not None and not isinstance(spec[opt], bool):
                raise ConfigError("%s.%s: must be true or false" % (where, opt))
        norm[target] = {"source": spec["source"], "invert": bool(spec.get("invert", False)),
                        "deadzone": float(dz), "centered": spec.get("centered")}
    cfg["axes"] = norm

    if "hats" in raw:
        _check_keys(raw["hats"], set(HAT_TARGETS), "hats")
        cfg["hats"] = {}
        for target, spec in raw["hats"].items():
            where = "hats.%s" % target
            if isinstance(spec, str):
                spec = {"source": spec}
            _check_keys(spec, {"source"}, where)
            cfg["hats"][target] = spec
    for target, spec in cfg["hats"].items():
        if "source" not in spec:
            raise ConfigError("hats.%s: missing 'source'" % target)

    if "buttons" in raw:
        if not isinstance(raw["buttons"], dict):
            raise ConfigError("buttons: expected a mapping")
        cfg["buttons"] = {}
        for k, v in raw["buttons"].items():
            try:
                n = int(k)
            except (TypeError, ValueError):
                raise ConfigError("buttons.%s: key must be a virtual button number 1..%d"
                                  % (k, VIRTUAL_BUTTON_COUNT))
            if not 1 <= n <= VIRTUAL_BUTTON_COUNT:
                raise ConfigError("buttons.%s: virtual button must be 1..%d" % (k, VIRTUAL_BUTTON_COUNT))
            cfg["buttons"][n] = v

    try:
        build_layout(cfg)  # validates sources and duplicate targets
    except MappingError as e:
        raise ConfigError(str(e))
    return cfg


def load(path=None):
    """Load config from ``path`` or the user config; defaults if no file exists."""
    import yaml
    explicit = path is not None
    path = path or USER_CONFIG
    if not os.path.exists(path):
        if explicit:
            raise ConfigError("config file not found: %s" % path)
        return validate(None)
    try:
        with open(path) as f:
            raw = yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise ConfigError("%s: invalid YAML: %s" % (path, e))
    try:
        return validate(raw)
    except ConfigError as e:
        raise ConfigError("%s: %s" % (path, e))


def stick_matches(cfg):
    """Return {'left': match, 'right': match}, honoring swap_sides."""
    s = cfg["sticks"]
    if cfg["swap_sides"]:
        return {"left": s["right"], "right": s["left"]}
    return {"left": s["left"], "right": s["right"]}
_STICK_LINE = re.compile(r"^(?P<indent>[ \t]+)(?P<side>left|right)(?P<sep>[ \t]*:[ \t]*)(?P<val>\{.*)$")
_SWAP_LINE = re.compile(r"^(?P<head>swap_sides[ \t]*:[ \t]*)(?P<val>true|false)(?P<tail>.*)$", re.I)
def _stick_lines(lines):
    """Return {side: line index} for the one-line ``left: {...}`` / ``right: {...}`` entries in ``sticks:``."""
    found = {}
    in_sticks = False
    for n, line in enumerate(lines):
        if re.match(r"^sticks[ \t]*:", line):
            in_sticks = True
            continue
        if in_sticks:
            m = _STICK_LINE.match(line)
            if m and m.group("side") not in found:
                found[m.group("side")] = n
            elif line.strip() and not line.startswith((" ", "\t", "#")):
                break
    if set(found) != set(SIDES):
        raise ConfigError("cannot edit sticks: expected one-line entries like  left: { phys: \"...\" }  "
                          "under 'sticks:' for both sides; edit the file by hand")
    return found
def _split_value(val):
    """Split ``{ ... }   # comment`` into (flow mapping, trailing text)."""
    end = val.rfind("}")
    return val[:end + 1], val[end + 1:]
def stick_values(text):
    """Return {'left': '{ phys: ... }', 'right': ...} as written in the file text."""
    lines = text.split("\n")
    idx = _stick_lines(lines)
    return {s: _split_value(_STICK_LINE.match(lines[i]).group("val"))[0] for s, i in idx.items()}
def set_stick_values(text, values, clear_swap_flag=False):
    """Replace the flow-mapping of each side in ``values`` ({'left': '{ phys: "x" }', ...}).
    Indentation, alignment and trailing comments are kept. ``clear_swap_flag`` sets swap_sides: false."""
    lines = text.split("\n")
    idx = _stick_lines(lines)
    for side, val in values.items():
        m = _STICK_LINE.match(lines[idx[side]])
        tail = _split_value(m.group("val"))[1]
        lines[idx[side]] = m.group("indent") + side + m.group("sep") + val + tail
    if clear_swap_flag:
        for n, line in enumerate(lines):
            m = _SWAP_LINE.match(line)
            if m:
                lines[n] = m.group("head") + "false" + m.group("tail")
    return "\n".join(lines)
def swap_stick_text(text):
    """Exchange the left and right stick entries in YAML ``text``."""
    v = stick_values(text)
    return set_stick_values(text, {"left": v["right"], "right": v["left"]})
def _phys_of(value):
    import yaml
    d = yaml.safe_load(value) or {}
    return d.get("phys") or d.get("uniq")
def sticks_summary(text):
    v = stick_values(text)
    return {s: _phys_of(x) for s, x in v.items()}
def rewrite_file(path, transform):
    """Back up ``path`` to ``path``.bak, then write ``transform(text)`` atomically. Returns (old, new) text."""
    with open(path) as f:
        old = f.read()
    new = transform(old)
    shutil.copy2(path, path + ".bak")
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(new)
    shutil.copymode(path, tmp)
    os.replace(tmp, path)
    return old, new
