"""XFCE keyboard shortcut that opens the xfce4-webapp manager window.

XFCE keeps application shortcuts in the xfconf channel "xfce4-keyboard-shortcuts" as
/commands/custom/<accelerator> = command; xfsettingsd watches the channel, so changes
work immediately. The custom set is only used once /commands/custom/override is true;
until then XFCE uses /commands/default. So, like Settings > Keyboard does on its first
change, the defaults are copied into the custom set before a shortcut is added.
Window manager shortcuts (/xfwm4/...) are checked so we never take one that is in use.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from typing import Callable

CHANNEL = "xfce4-keyboard-shortcuts"
_ORDER = ["<Primary>", "<Shift>", "<Alt>", "<Super>"]  # how XFCE writes them
_MODIFIERS = {
    "ctrl": "<Primary>", "control": "<Primary>", "primary": "<Primary>",
    "alt": "<Alt>", "mod1": "<Alt>",
    "shift": "<Shift>",
    "super": "<Super>", "win": "<Super>", "windows": "<Super>", "meta": "<Super>", "mod4": "<Super>",
}
_PRETTY_MODS = {"<Primary>": "Ctrl", "<Shift>": "Shift", "<Alt>": "Alt", "<Super>": "Super"}
_KEY_NAMES = {
    "enter": "Return", "return": "Return", "esc": "Escape", "escape": "Escape",
    "space": "space", "tab": "Tab", "backspace": "BackSpace",
    "del": "Delete", "delete": "Delete", "ins": "Insert", "insert": "Insert",
    "home": "Home", "end": "End", "pgup": "Page_Up", "pageup": "Page_Up", "page_up": "Page_Up",
    "pgdn": "Page_Down", "pagedown": "Page_Down", "page_down": "Page_Down",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right", "print": "Print",
    ",": "comma", ".": "period", "/": "slash", ";": "semicolon", "'": "apostrophe",
    "[": "bracketleft", "]": "bracketright", "\\": "backslash", "`": "grave",
    "-": "minus", "=": "equal",
}
_LONE_KEYS = re.compile(r"F([1-9]|1[0-9]|2[0-4])|Print|XF86\w+")  # fine without a modifier


class ShortcutError(Exception):
    pass


def _modifier(name: str) -> str:
    mod = _MODIFIERS.get(name.strip().lower())
    if mod is None:
        raise ShortcutError(f"Unknown modifier '{name}'. Use Ctrl, Alt, Shift or Super.")
    return mod


def _key(name: str) -> str:
    name = name.strip()
    if not name:
        raise ShortcutError("The shortcut has no key, only modifiers.")
    if len(name) == 1 and name.isascii() and name.isalnum():
        return name.lower()
    if name.lower() in _KEY_NAMES:
        return _KEY_NAMES[name.lower()]
    m = re.fullmatch(r"[fF](\d{1,2})", name)
    if m:
        return f"F{int(m.group(1))}"
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
        return name  # already a key name such as "XF86Mail" or "KP_1"
    raise ShortcutError(f"Unknown key '{name}'.")


def normalize(text: str) -> str:
    """'Ctrl+Alt+G', 'super+g' or '<Primary><Alt>g' -> XFCE's form, e.g. '<Primary><Alt>g'."""
    text = (text or "").strip()
    if not text:
        raise ShortcutError("The shortcut is empty.")
    if text.startswith("<"):
        mods = {_modifier(m) for m in re.findall(r"<([^>]+)>", text)}
        key = re.sub(r"<[^>]+>", "", text)
    else:
        *mod_names, key = re.split(r"\s*\+\s*", text) if text != "+" else ["+"]
        mods = {_modifier(m) for m in mod_names}
    key = _key(key)
    if not (mods - {"<Shift>"}) and not _LONE_KEYS.fullmatch(key):
        raise ShortcutError(
            f"'{text}' needs Ctrl, Alt or Super, or it would take over a key you type with."
        )
    return "".join(m for m in _ORDER if m in mods) + key


def pretty(accel: str) -> str:
    """'<Primary><Alt>g' -> 'Ctrl+Alt+G'."""
    mods = re.findall(r"<[^>]+>", accel)
    key = re.sub(r"<[^>]+>", "", accel)
    key = key.upper() if len(key) == 1 else key
    return "+".join([_PRETTY_MODS.get(m, m.strip("<>")) for m in mods] + [key])


def available() -> bool:
    return shutil.which("xfconf-query") is not None


def _run(*args: str) -> str:
    try:
        result = subprocess.run(
            ["xfconf-query", "-c", CHANNEL, *args],
            capture_output=True, text=True, timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise ShortcutError(f"Could not run xfconf-query: {e}") from e
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ShortcutError(f"Could not change XFCE keyboard shortcuts: {detail}")
    return result.stdout


def _properties() -> dict[str, str]:
    if not available():
        raise ShortcutError("xfconf-query was not found; keyboard shortcuts need XFCE.")
    props = {}
    for line in _run("-l", "-v").splitlines():
        path, _, value = line.strip().partition(" ")
        if path.startswith("/"):
            props[path] = value.strip()
    return props


def _canonical(accel: str) -> str:
    try:
        return normalize(accel)
    except ShortcutError:
        return accel


def _active(props: dict[str, str], group: str) -> dict[str, tuple[str, str]]:
    """{canonical accel: (property path, value)} for the set XFCE currently uses."""
    custom = props.get(f"/{group}/custom/override", "").lower() == "true"
    prefix = f"/{group}/{'custom' if custom else 'default'}/"
    return {
        _canonical(path[len(prefix):]): (path, value)
        for path, value in props.items()
        if path.startswith(prefix) and path[len(prefix):] != "override"
    }


def check(accel: str, is_ours: Callable[[str], bool]) -> None:
    """Raise ShortcutError if the shortcut is used by something other than this app."""
    props = _properties()
    used = _active(props, "commands").get(accel)
    if used and not is_ours(used[1]):
        raise ShortcutError(f"{pretty(accel)} is already used to run: {used[1]}")
    used = _active(props, "xfwm4").get(accel)
    if used:
        raise ShortcutError(f"{pretty(accel)} is already used by the window manager ({used[1]}).")


def _ensure_custom_set(props: dict[str, str]) -> None:
    if props.get("/commands/custom/override", "").lower() == "true":
        return
    for path, value in props.items():
        if path.startswith("/commands/default/") and not path.endswith("/override"):
            target = "/commands/custom/" + path[len("/commands/default/"):]
            if target not in props:
                _run("-p", target, "-n", "-t", "string", "-s", value)
    _run("-p", "/commands/custom/override", "-n", "-t", "bool", "-s", "true")


def assign(accel: str, command: str, is_ours: Callable[[str], bool]) -> None:
    """Make the shortcut run command (replacing an older entry of ours with another spelling)."""
    check(accel, is_ours)
    props = _properties()
    _ensure_custom_set(props)
    for canonical, (path, value) in _active(_properties(), "commands").items():
        if canonical == accel and path != f"/commands/custom/{accel}" and is_ours(value):
            _run("-p", path, "-r")
    _run("-p", f"/commands/custom/{accel}", "-n", "-t", "string", "-s", command)


def assigned(is_ours: Callable[[str], bool]) -> list[str]:
    """Shortcuts XFCE currently uses that run one of our commands."""
    return sorted(a for a, (_, cmd) in _active(_properties(), "commands").items() if is_ours(cmd))


def release(accel: str, is_ours: Callable[[str], bool]) -> None:
    """Remove the shortcut if it still runs this app; leave it alone if the user changed it."""
    props = _properties()
    for path, value in props.items():
        if path.startswith("/commands/custom/") and _canonical(path[len("/commands/custom/"):]) == accel:
            if is_ours(value):
                _run("-p", path, "-r")
