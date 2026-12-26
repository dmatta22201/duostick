"""Load and validate the YAML config. Missing sections fall back to the defaults.

If the user supplies a whole section (``axes``, ``hats``, ``buttons``), it
replaces the default section; unlisted virtual controls are then unmapped.
"""

import copy
import logging
import os
import re
import shutil

from .mapping import (AXIS_TARGETS, HAT_TARGETS, VIRTUAL_BUTTON_COUNT, MappingError,
                      SIDES, build_layout, parse_source)

log = logging.getLogger("duostick")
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


# Keys that describe the hardware and the virtual device rather than a game's mapping.
# They live in settings.yaml and apply to every profile.
DEVICE_KEYS = ("device_name", "grab", "swap_sides", "sticks")
_warned = set()


def _warn_once(msg):
    if msg not in _warned:
        _warned.add(msg)
        log.warning("%s", msg)


def load(path=None):
    """Load the profile at ``path`` combined with the device settings from settings.yaml.
    With no path, load the startup profile (see ``resolve_startup``); built-in defaults if none exists.

    Device keys (``DEVICE_KEYS``) come from settings.yaml. A profile that still contains them
    (written before they moved) is used for any key settings.yaml does not set, with a warning."""
    import yaml
    device = load_device_settings()
    if path is None:
        path, _ = resolve_startup()
        if path is None:
            return validate(dict(device))
    if not os.path.exists(path):
        raise ConfigError("config file not found: %s" % path)
    try:
        with open(path) as f:
            raw = yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise ConfigError("%s: invalid YAML: %s" % (path, e))
    if isinstance(raw, dict):
        raw = dict(raw)
        overridden = [k for k in DEVICE_KEYS if k in raw and k in device]
        legacy = [k for k in DEVICE_KEYS if k in raw and k not in device]
        if overridden:
            _warn_once("%s: ignoring %s; these are set in %s"
                       % (path, ", ".join(overridden), settings_path()))
            for k in overridden:
                del raw[k]
        if legacy:
            _warn_once("%s: move %s to %s (shared by all profiles); using the profile's value for now"
                       % (path, ", ".join(legacy), settings_path()))
        raw.update(device)
    elif raw is None:
        raw = dict(device)
    try:
        return validate(raw)
    except ConfigError as e:
        raise ConfigError("%s: %s" % (path, e))
# ---- profiles, settings and active-profile state -------------------------------------------
# Environment variables are read at call time so tests can point them at temp dirs.
SETTINGS_NAME = "settings.yaml"
DEFAULT_PROFILE = "config.yaml"
DEFAULT_SETTINGS_TEXT = """# Duostick settings. Shared by every profile; profiles only hold axes, hats and buttons.

# ---- Which profile the service loads at startup -------------------------------------------
# The profile file to use. A bare file name is looked up in this directory; a path with / is used as is.
default_profile: config.yaml

# How a new login session (or reboot) picks its profile:
#   default: always load default_profile above.
#   last:    load the profile last chosen with `duostick --config NAME`; falls back to
#            default_profile if you never chose one or that file is gone or invalid.
# Either way, a profile chosen with --config stays active for the rest of the login session.
startup_profile: default

# ---- Virtual device and physical sticks ---------------------------------------------------
# Games store bindings per device name; keep it stable.
device_name: "Duostick Virtual Joystick"

# true = take exclusive control of the two physical sticks (EVIOCGRAB) so games
# only see the merged device. Set false when debugging.
grab: true

# true = exchange the left and right assignments below.
swap_sides: false

# Which USB port is "left" and which is "right". Both sticks report the same name
# and no serial number, so they are told apart by USB port path (evdev "phys").
# `duostick --identify` shows a stick's port and can set the sides; `duostick --swap-sides`
# exchanges them. The value is matched as a substring. Moving a stick to another port changes it.
sticks:
  left:  { phys: "usb-0000:0e:00.3-4.4/" }
  right: { phys: "usb-0000:0e:00.3-4.3/" }
"""
SETTINGS_KEYS = {"default_profile", "startup_profile"} | set(DEVICE_KEYS)
def config_dir():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "duostick")
def settings_path():
    return os.path.join(config_dir(), SETTINGS_NAME)
def state_dir():
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "duostick")
def state_file():
    return os.path.join(state_dir(), "active")
def session_file():
    rt = os.environ.get("XDG_RUNTIME_DIR")
    return os.path.join(rt, "duostick", "session-profile") if rt else None
def write_atomic(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)
def _read_settings_raw():
    """Parsed settings.yaml as a dict ({} if missing). Raises ConfigError on bad YAML or unknown keys."""
    import yaml
    path = settings_path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path) as f:
            raw = yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise ConfigError("%s: invalid YAML: %s" % (path, e))
    raw = raw or {}
    try:
        _check_keys(raw, SETTINGS_KEYS, "settings")
    except ConfigError as e:
        raise ConfigError("%s: %s" % (path, e))
    return raw
def load_device_settings():
    """The device keys (``DEVICE_KEYS``) that settings.yaml sets, validated. Missing keys are left out."""
    raw = _read_settings_raw()
    device = {k: raw[k] for k in DEVICE_KEYS if k in raw}
    try:
        validate(dict(device))
    except ConfigError as e:
        raise ConfigError("%s: %s" % (settings_path(), e))
    return device
def settings_has_sticks():
    try:
        return "sticks" in _read_settings_raw()
    except ConfigError:
        return False
def load_settings():
    """Return {'default_profile': str, 'startup_profile': 'default'|'last'}; defaults if the file is missing."""
    out = {"default_profile": DEFAULT_PROFILE, "startup_profile": "default"}
    path = settings_path()
    raw = _read_settings_raw()
    try:
        if "default_profile" in raw:
            if not isinstance(raw["default_profile"], str) or not raw["default_profile"].strip():
                raise ConfigError("default_profile: must be a non-empty file name")
            out["default_profile"] = raw["default_profile"].strip()
        if "startup_profile" in raw:
            if raw["startup_profile"] not in ("default", "last"):
                raise ConfigError("startup_profile: must be 'default' or 'last'")
            out["startup_profile"] = raw["startup_profile"]
    except ConfigError as e:
        raise ConfigError("%s: %s" % (path, e))
    return out
def ensure_settings():
    """Create settings.yaml with the defaults if missing. Never overwrites. Returns True if created."""
    path = settings_path()
    if os.path.exists(path):
        return False
    write_atomic(path, DEFAULT_SETTINGS_TEXT)
    return True
def list_profiles():
    """Sorted profile file names (*.yaml, *.yml) in the config dir, excluding settings.yaml."""
    d = config_dir()
    try:
        names = os.listdir(d)
    except OSError:
        return []
    return sorted(n for n in names if n.lower().endswith((".yaml", ".yml")) and n != SETTINGS_NAME
                  and os.path.isfile(os.path.join(d, n)))
def in_config_dir(path):
    return os.path.dirname(os.path.abspath(path)) == os.path.abspath(config_dir())
def resolve_profile(arg):
    """Resolve a --config argument to an absolute file path (raises ConfigError).
    * contains '/' or starts with '~': a path (~ expanded, relative to cwd); must exist.
    * bare name: <config dir>/NAME, then NAME.yaml, then NAME.yml; then a file NAME in the cwd."""
    d = config_dir()
    if "/" in arg or arg.startswith("~"):
        path = os.path.abspath(os.path.expanduser(arg))
        if not os.path.isfile(path):
            raise ConfigError("config file not found: %s" % path)
    else:
        path = None
        for cand in (arg, arg + ".yaml", arg + ".yml"):
            p = os.path.join(d, cand)
            if os.path.isfile(p):
                path = p
                break
        if path is None and os.path.isfile(arg):
            path = os.path.abspath(arg)
        if path is None:
            avail = list_profiles()
            raise ConfigError("profile %r not found in %s. Available profiles: %s"
                              % (arg, d, ", ".join(avail) if avail else "(none)"))
    if os.path.abspath(path) == os.path.abspath(settings_path()):
        raise ConfigError("%s is the settings file, not a profile" % SETTINGS_NAME)
    return path
def set_active(path):
    """Record ``path`` as the active profile: session file (cleared at logout) and persistent state file."""
    path = os.path.abspath(path)
    sf = session_file()
    if sf:
        write_atomic(sf, path + "\n")
    write_atomic(state_file(), path + "\n")
def _read_path(file):
    if not file:
        return None
    try:
        with open(file) as f:
            line = f.readline().strip()
    except OSError:
        return None
    return line or None
def read_active_state():
    return _read_path(state_file())
def resolve_startup(check=True):
    """Pick the profile to run: (path or None, reason). Order: session file written by --config,
    state file when startup_profile is 'last', settings default_profile, then built-in defaults (None).
    With ``check`` a candidate must load and validate; a bad one is skipped with a warning, so the
    service never fails to start because of a profile. Without it, only existence is tested."""
    def usable(path, what):
        if not path:
            return False
        try:
            if check:
                load(path)
            elif not os.path.isfile(path):
                return False
            return True
        except ConfigError as e:
            log.warning("ignoring %s: %s", what, e)
            return False
    path = _read_path(session_file())
    if usable(path, "session profile"):
        return path, "--config in this session"
    try:
        settings = load_settings()
    except ConfigError as e:
        log.warning("ignoring settings: %s", e)
        settings = {"default_profile": DEFAULT_PROFILE, "startup_profile": "default"}
    if settings["startup_profile"] == "last":
        path = read_active_state()
        if usable(path, "last active profile"):
            return path, "last active profile (startup_profile: last)"
    name = settings["default_profile"]
    path = os.path.abspath(os.path.expanduser(name)) if ("/" in name or name.startswith("~")) \
        else os.path.join(config_dir(), name)
    if usable(path, "default profile"):
        return path, "default_profile in settings.yaml"
    return None, "built-in defaults (no usable profile file)"
def active_path():
    """Path of the active profile file, or None if only built-in defaults apply."""
    return resolve_startup(check=False)[0]
def default_profile_path():
    try:
        name = load_settings()["default_profile"]
    except ConfigError:
        name = DEFAULT_PROFILE
    return os.path.abspath(os.path.expanduser(name)) if ("/" in name or name.startswith("~")) \
        else os.path.join(config_dir(), name)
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
