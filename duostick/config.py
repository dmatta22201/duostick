"""Load and validate settings.yaml and the profiles.

There are no built-in defaults. settings.yaml must exist and set every key in
SETTINGS_REQUIRED; a profile must contain the ``axes``, ``hats`` and ``buttons``
sections (an empty section, ``{}``, maps nothing). Anything missing is a
ConfigError naming the file and key.

Within an axis entry, options that are left out mean "off": ``invert: false``,
``deadzone: 0``, and ``centered`` follows the source (sliders uncentered, the rest centered).
"""

import logging
import os
import re
import shutil

from .mapping import (AXIS_COUNT, AXIS_NAMES, HAT_COUNT, VIRTUAL_BUTTON_COUNT, MappingError,
                      SIDES, build_layout, parse_source)

log = logging.getLogger("duostick")

# Keys that describe the hardware and the virtual device; they live in settings.yaml.
DEVICE_KEYS = ("device_name", "grab", "swap_sides", "sticks")
# Keys a profile holds: one game's mapping.
PROFILE_KEYS = ("axes", "hats", "buttons")
SETTINGS_REQUIRED = ("default_profile", "startup_profile") + DEVICE_KEYS
SETTINGS_KEYS = set(SETTINGS_REQUIRED)
SETTINGS_NAME = "settings.yaml"


class ConfigError(ValueError):
    pass


def _check_keys(d, allowed, where):
    if not isinstance(d, dict):
        raise ConfigError("%s: expected a mapping" % where)
    for k in d:
        if k not in allowed:
            raise ConfigError("%s.%s: unknown key (allowed: %s)" % (where, k, ", ".join(sorted(allowed))))


def _require(d, keys, where):
    missing = [k for k in keys if k not in d]
    if missing:
        raise ConfigError("%s: missing required key%s: %s"
                          % (where, "s" if len(missing) > 1 else "", ", ".join(missing)))


def validate_device(raw):
    """Validate the device keys (from settings.yaml) and return them normalized."""
    _require(raw, DEVICE_KEYS, "settings")
    out = {}
    if not isinstance(raw["device_name"], str) or not raw["device_name"]:
        raise ConfigError("device_name: must be a non-empty string")
    out["device_name"] = raw["device_name"]
    for key in ("grab", "swap_sides"):
        if not isinstance(raw[key], bool):
            raise ConfigError("%s: must be true or false" % key)
        out[key] = raw[key]
    sticks = raw["sticks"]
    _check_keys(sticks, set(SIDES), "sticks")
    _require(sticks, SIDES, "sticks")
    out["sticks"] = {}
    for side in SIDES:
        m = sticks[side]
        _check_keys(m, {"phys", "uniq"}, "sticks.%s" % side)
        if not m.get("phys") and not m.get("uniq"):
            raise ConfigError("sticks.%s: needs 'phys' or 'uniq'" % side)
        out["sticks"][side] = {"phys": m.get("phys"), "uniq": m.get("uniq")}
    return out


_TARGET_RE = re.compile(r"^(axis|hat|button)(\d+)$")
_LIMITS = {"axis": AXIS_COUNT, "hat": HAT_COUNT, "button": VIRTUAL_BUTTON_COUNT}
_OLD_FORMAT = re.compile(r"^(ABS_\w+|\d+)$")


def _parse_target(value, kind, where):
    """'axis3' -> 3 (for kind 'axis'); raises ConfigError."""
    m = _TARGET_RE.match(value) if isinstance(value, str) else None
    if not m or m.group(1) != kind:
        raise ConfigError("%s: expected %s1..%s%d, got %r" % (where, kind, kind, _LIMITS[kind], value))
    n = int(m.group(2))
    if not 1 <= n <= _LIMITS[kind]:
        raise ConfigError("%s: %s number must be 1..%d, got %r" % (where, kind, _LIMITS[kind], value))
    return n


def _parse_control(key, kinds, section):
    """Validate a physical-control key such as 'left.twist' and return (side, kind, arg)."""
    where = "%s.%s" % (section, key)
    if isinstance(key, int) or (isinstance(key, str) and _OLD_FORMAT.match(key)):
        raise ConfigError("%s: this is the old format (virtual target on the left). Write the physical "
                          "control first, e.g.  left.x: axis1,  left.hat: hat1,  left.btn.1: button1" % where)
    try:
        side, kind, arg = parse_source(key, where)
    except MappingError as e:
        raise ConfigError(str(e))
    if kind not in kinds:
        raise ConfigError("%s: %r cannot go in %s" % (where, key, section))
    return side, kind, arg


def validate_profile(raw):
    """Validate a profile and return the internal mapping:
    {'axes': {ABS_name: spec}, 'hats': {ABS_HATn: {'source'}}, 'buttons': {number: source}}.

    Profile format (physical control -> game control):
        axes:    { left.x: axis1, left.twist: { to: axis3, invert: true, deadzone: 0.05 } }
        hats:    { left.hat: hat1 }
        buttons: { left.btn.1: button1, right.hat.up: button33 }"""
    if not isinstance(raw, dict):
        raise ConfigError("expected a mapping with the sections: %s" % ", ".join(PROFILE_KEYS))
    stray = [k for k in raw if k in DEVICE_KEYS]
    if stray:
        raise ConfigError("%s belong in %s, not in a profile" % (", ".join(stray), SETTINGS_NAME))
    _check_keys(raw, set(PROFILE_KEYS), "profile")
    missing = [k for k in PROFILE_KEYS if k not in raw]
    if missing:
        raise ConfigError("missing section%s: %s. Every profile needs axes:, hats: and buttons:; "
                          "write an empty one as e.g.  %s: {}"
                          % ("s" if len(missing) > 1 else "", ", ".join(missing), missing[0]))
    out = {"axes": {}, "hats": {}, "buttons": {}}
    claimed = {}

    def claim(target, control):
        if target in claimed:
            raise ConfigError("%s is used by both %s and %s" % (target, claimed[target], control))
        claimed[target] = control

    axes = raw["axes"] if raw["axes"] is not None else {}
    if not isinstance(axes, dict):
        raise ConfigError("axes: expected a mapping")
    for key, spec in axes.items():
        _parse_control(key, ("axis",), "axes")
        where = "axes.%s" % key
        if not isinstance(spec, dict):
            spec = {"to": spec}
        _check_keys(spec, {"to", "invert", "deadzone", "centered"}, where)
        if "to" not in spec:
            raise ConfigError("%s: missing 'to' (e.g. { to: axis1, invert: true })" % where)
        n = _parse_target(spec["to"], "axis", where + (".to" if len(spec) > 1 else ""))
        claim("axis%d" % n, key)
        dz = spec.get("deadzone", 0.0)
        if isinstance(dz, bool) or not isinstance(dz, (int, float)) or not 0.0 <= dz < 1.0:
            raise ConfigError("%s.deadzone: must be a number >= 0 and < 1" % where)
        for opt in ("invert", "centered"):
            if spec.get(opt) is not None and not isinstance(spec[opt], bool):
                raise ConfigError("%s.%s: must be true or false" % (where, opt))
        out["axes"][AXIS_NAMES[n - 1]] = {"source": key, "invert": bool(spec.get("invert", False)),
                                          "deadzone": float(dz), "centered": spec.get("centered")}

    hats = raw["hats"] if raw["hats"] is not None else {}
    if not isinstance(hats, dict):
        raise ConfigError("hats: expected a mapping")
    for key, value in hats.items():
        _parse_control(key, ("hat",), "hats")
        n = _parse_target(value, "hat", "hats.%s" % key)
        claim("hat%d" % n, key)
        out["hats"]["ABS_HAT%d" % (n - 1)] = {"source": key}

    buttons = raw["buttons"] if raw["buttons"] is not None else {}
    if not isinstance(buttons, dict):
        raise ConfigError("buttons: expected a mapping")
    for key, value in buttons.items():
        _parse_control(key, ("button", "hatdir"), "buttons")
        if value is None:
            continue  # explicitly unmapped
        n = _parse_target(value, "button", "buttons.%s" % key)
        claim("button%d" % n, key)
        out["buttons"][n] = key

    if not (out["axes"] or out["hats"] or out["buttons"]):
        raise ConfigError("profile maps no axes, hats or buttons")
    return out


def validate(device, profile):
    """Combine validated device settings and a validated profile; check sources and duplicates."""
    cfg = dict(device)
    cfg.update(profile)
    try:
        build_layout(cfg)
    except MappingError as e:
        raise ConfigError(str(e))
    return cfg


def _read_yaml(path, what):
    import yaml
    if not os.path.isfile(path):
        raise ConfigError("%s not found: %s" % (what, path))
    try:
        with open(path) as f:
            return yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise ConfigError("%s: invalid YAML: %s" % (path, e))


def load(path=None):
    """Load the profile at ``path`` (the startup profile if None) with the device settings
    from settings.yaml. Raises ConfigError if either file is missing or invalid."""
    device = load_device_settings()
    if path is None:
        path, _ = resolve_startup()
    raw = _read_yaml(path, "profile")
    try:
        profile = validate_profile(raw)
        return validate(device, profile)
    except ConfigError as e:
        raise ConfigError("%s: %s" % (path, e))


# ---- settings and active-profile state -----------------------------------------------------
# Environment variables are read at call time so tests can point them at temp dirs.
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
    """Parsed settings.yaml. Raises ConfigError if missing, invalid YAML, unknown or missing keys."""
    path = settings_path()
    raw = _read_yaml(path, SETTINGS_NAME)
    try:
        if raw is None:
            raw = {}
        _check_keys(raw, SETTINGS_KEYS, "settings")
        _require(raw, SETTINGS_REQUIRED, "settings")
    except ConfigError as e:
        raise ConfigError("%s: %s" % (path, e))
    return raw
def load_device_settings():
    """The validated device settings (``DEVICE_KEYS``) from settings.yaml."""
    raw = _read_settings_raw()
    try:
        return validate_device(raw)
    except ConfigError as e:
        raise ConfigError("%s: %s" % (settings_path(), e))
def load_settings():
    """Return {'default_profile': str, 'startup_profile': 'default'|'last'} from settings.yaml."""
    path = settings_path()
    raw = _read_settings_raw()
    try:
        if not isinstance(raw["default_profile"], str) or not raw["default_profile"].strip():
            raise ConfigError("default_profile: must be a non-empty file name")
        if raw["startup_profile"] not in ("default", "last"):
            raise ConfigError("startup_profile: must be 'default' or 'last'")
    except ConfigError as e:
        raise ConfigError("%s: %s" % (path, e))
    return {"default_profile": raw["default_profile"].strip(), "startup_profile": raw["startup_profile"]}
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
def default_profile_path():
    name = load_settings()["default_profile"]
    return os.path.abspath(os.path.expanduser(name)) if ("/" in name or name.startswith("~")) \
        else os.path.join(config_dir(), name)
def resolve_startup(check=True):
    """Pick the profile to run: (path, reason). Order: the session file written by --config,
    the state file when startup_profile is 'last', then default_profile from settings.yaml.

    A session or last-active profile that is missing or invalid is skipped with a warning (it was
    chosen earlier and may have been edited since). The default profile is not skipped: if it is
    missing or invalid this raises ConfigError. With ``check`` a candidate must load and validate;
    without it, only existence is tested."""
    def usable(path, what):
        if not path:
            return False
        try:
            if check:
                validate(load_device_settings(), validate_profile(_read_yaml(path, "profile")))
            elif not os.path.isfile(path):
                return False
            return True
        except ConfigError as e:
            log.warning("ignoring %s %s: %s", what, path, e)
            return False
    settings = load_settings()
    path = _read_path(session_file())
    if usable(path, "session profile"):
        return path, "--config in this session"
    if settings["startup_profile"] == "last":
        path = read_active_state()
        if usable(path, "last active profile"):
            return path, "last active profile (startup_profile: last)"
    path = default_profile_path()
    if check:
        try:
            validate(load_device_settings(), validate_profile(_read_yaml(path, "default profile")))
        except ConfigError as e:
            msg = str(e)
            raise ConfigError(msg if msg.startswith(path) or path in msg else "%s: %s" % (path, msg))
    elif not os.path.isfile(path):
        raise ConfigError("default profile not found: %s (default_profile in %s)" % (path, settings_path()))
    return path, "default_profile in settings.yaml"
def active_path():
    """Path of the active profile file. Raises ConfigError if there is none."""
    return resolve_startup(check=False)[0]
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
