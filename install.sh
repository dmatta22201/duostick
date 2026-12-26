#!/usr/bin/env bash
# Duostick installer. RUN THIS YOURSELF: it uses sudo for the system files
# (udev rules, modules-load.d) and optionally for apt. Safe to re-run.
#   ./install.sh              install
#   ./install.sh --uninstall  remove (your config and profiles are kept)
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP="$HOME/.local/share/duostick"
CFG="$HOME/.config/duostick"
UNIT_DIR="$HOME/.config/systemd/user"
BIN="$HOME/.local/bin"
LAUNCHER="$BIN/duostick"
MARK="# duostick-launcher"
RULES=/etc/udev/rules.d/71-duostick.rules
MODS=/etc/modules-load.d/duostick-uinput.conf

if [ "$(id -u)" -eq 0 ]; then
    echo "Run this as your normal user, not root (it calls sudo where needed)." >&2
    exit 1
fi

reload_udev() {
    sudo udevadm control --reload
    sudo udevadm trigger --subsystem-match=input --subsystem-match=hidraw --subsystem-match=misc
}

if [ "${1:-}" = "--uninstall" ]; then
    systemctl --user disable --now duostick.service 2>/dev/null || true
    rm -f "$UNIT_DIR/duostick.service"
    systemctl --user daemon-reload
    rm -rf "$APP"
    if [ -f "$LAUNCHER" ] && grep -q "^$MARK" "$LAUNCHER"; then rm -f "$LAUNCHER"; fi
    sudo rm -f "$RULES" "$MODS"
    reload_udev
    echo "Removed. Your config and profiles in $CFG were kept."
    exit 0
fi

# 1. Packages
if ! python3 -c 'import evdev, yaml' 2>/dev/null; then
    echo "Missing python3-evdev and/or python3-yaml."
    read -r -p "Run: sudo apt install python3-evdev python3-yaml ? [Y/n] " ans
    case "${ans:-Y}" in
        [Yy]*) sudo apt install -y python3-evdev python3-yaml ;;
        *) echo "Install them, then re-run." >&2; exit 1 ;;
    esac
fi
if ! command -v evtest >/dev/null || ! command -v jstest >/dev/null || ! command -v jstest-gtk >/dev/null; then
    read -r -p "Install test tools (sudo apt install evtest joystick jstest-gtk)? [Y/n] " ans
    case "${ans:-Y}" in
        [Yy]*) sudo apt install -y evtest joystick jstest-gtk ;;
    esac
fi

# 2. System files (need root)
sudo install -m 0644 "$SRC/packaging/duostick-uinput.conf" "$MODS"
read -r -p "Install udev rules, including hiding the sticks' hidraw nodes from games? [Y/n] " ans
case "${ans:-Y}" in
    [Nn]*) grep -v '^SUBSYSTEM=="hidraw"' "$SRC/packaging/71-duostick.rules" | sudo tee "$RULES" >/dev/null ;;
    *) sudo install -m 0644 "$SRC/packaging/71-duostick.rules" "$RULES" ;;
esac
sudo modprobe uinput 2>/dev/null || true
reload_udev

# 3. App, config, service (user files)
mkdir -p "$APP" "$CFG" "$UNIT_DIR"
rm -rf "$APP/duostick"
cp -r "$SRC/duostick" "$APP/duostick"
find "$APP" -name __pycache__ -type d -prune -exec rm -rf {} +
# Install every profile and settings.yaml from config/ that is not already there.
# Existing files in $CFG are never overwritten.
for f in "$SRC"/config/*.yaml; do
    [ -e "$f" ] || continue
    name=$(basename "$f")
    if [ ! -e "$CFG/$name" ]; then
        cp "$f" "$CFG/$name"
        echo "Created $CFG/$name"
    else
        echo "Keeping existing $CFG/$name"
    fi
done
# `duostick` command (no sudo). Only overwrites a launcher this installer wrote.
mkdir -p "$BIN"
if [ -e "$LAUNCHER" ] && ! grep -q "^$MARK" "$LAUNCHER"; then
    echo "WARNING: $LAUNCHER exists and was not written by this installer; leaving it alone." >&2
else
    cat > "$LAUNCHER" <<'LAUNCH'
#!/bin/sh
# duostick-launcher (written by install.sh)
PYTHONPATH="$HOME/.local/share/duostick${PYTHONPATH:+:$PYTHONPATH}" exec python3 -m duostick "$@"
LAUNCH
    chmod 755 "$LAUNCHER"
fi
case ":$PATH:" in
    *":$BIN:"*) ;;
    *) echo "NOTE: $BIN is not on your PATH; log out and in (Ubuntu adds it when the directory exists) or add it to ~/.profile." ;;
esac
install -m 0644 "$SRC/packaging/duostick.service" "$UNIT_DIR/duostick.service"
systemctl --user daemon-reload
systemctl --user enable --now duostick.service

cat <<MSG

Installed. Check:  systemctl --user status duostick
                   journalctl --user -u duostick -f
Which stick is left/right:  duostick --identify
Profiles:                   duostick --profiles   (example profile: $SRC/config/x4.yaml, copy it to $CFG to use it)
Edit a profile in $CFG, then: duostick --config NAME (re-applies it)
If /dev/uinput is still not writable, log out and back in (see docs/troubleshooting.md).
MSG
