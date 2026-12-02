#!/usr/bin/env bash
# Install xfce4-webapp for the current user (no root, no pip needed).
#   ./install.sh              install or upgrade
#   ./install.sh --shortcut "Super+W"   also set a keyboard shortcut that opens Web Apps
#   ./install.sh --uninstall  remove the tool (your web apps are left alone)
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${PREFIX:-$HOME/.local}"
LIB="$PREFIX/lib/xfce4-webapp"
BIN="$PREFIX/bin/xfce4-webapp"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"

refresh() {
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database -q "$APPS" || true
    fi
}

if [[ "${1:-}" == "--uninstall" ]]; then
    # Launchers normally run "xfce4-webapp exec"; point them at the browser before removing it.
    if [[ -x "$BIN" ]]; then
        "$BIN" regenerate --direct >/dev/null || true
        "$BIN" shortcut --remove >/dev/null 2>&1 || true
    fi
    rm -rf "$LIB"
    rm -f "$BIN" "$APPS/xfce4-webapp.desktop"
    refresh
    echo "xfce4-webapp removed. Web apps you created (webapp-*.desktop) were kept."
    exit 0
fi

command -v python3 >/dev/null 2>&1 || { echo "python3 is required." >&2; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' \
    || { echo "Python 3.9 or newer is required." >&2; exit 1; }

mkdir -p "$LIB" "$(dirname "$BIN")" "$APPS"
rm -rf "$LIB/xfce4_webapp"
cp -r "$SRC/xfce4_webapp" "$LIB/"
find "$LIB" -name '__pycache__' -prune -exec rm -rf {} +

cat > "$BIN" <<EOF
#!/bin/sh
export XFCE4_WEBAPP_BIN="$BIN"
PYTHONPATH="$LIB\${PYTHONPATH:+:\$PYTHONPATH}" exec python3 -m xfce4_webapp "\$@"
EOF
chmod 755 "$BIN"

sed "s|^Exec=xfce4-webapp|Exec=$BIN|" "$SRC/data/xfce4-webapp.desktop" > "$APPS/xfce4-webapp.desktop"
chmod 755 "$APPS/xfce4-webapp.desktop"
# Bring launchers created by an older version up to date (e.g. window-size restore).
"$BIN" regenerate >/dev/null || echo "Note: some web app launchers could not be updated; run: xfce4-webapp regenerate"
refresh

echo "Installed: $BIN"

if [[ "${1:-}" == "--shortcut" && -n "${2:-}" ]]; then
    "$BIN" shortcut "$2" || echo "Note: the keyboard shortcut was not set (see above)."
fi
echo "Open \"Web Apps\" from the applications menu, or run: xfce4-webapp --help"

if ! python3 -c 'import gi; gi.require_version("Gtk", "3.0"); from gi.repository import Gtk' >/dev/null 2>&1; then
    echo
    echo "Note: the GUI needs PyGObject with GTK 3 (the command line works without it):"
    echo "  Debian/Ubuntu/Mint: sudo apt install python3-gi gir1.2-gtk-3.0"
    echo "  Fedora:             sudo dnf install python3-gobject gtk3"
    echo "  Arch/Manjaro:       sudo pacman -S python-gobject gtk3"
fi
case ":$PATH:" in
    *":$PREFIX/bin:"*) ;;
    *) echo; echo "Note: $PREFIX/bin is not on your PATH. Add it, or use the menu entry." ;;
esac
