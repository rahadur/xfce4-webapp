"""Restore a web app window's last size and position.

Chromium saves each --app window's bounds in the profile's Preferences under
browser.app_window_placement, keyed by an app name made from the URL, such as
"www.python.org_/doc/". That name contains dots, so the entry is stored nested
({"www": {"python": {"org_/doc/": {...}}}}), and some builds (seen in Brave 1.101 on
X11) then never find it when the window opens: the size is saved but not restored.
Reading it ourselves and passing --window-size / --window-position works around that,
and the browser keeps saving the latest size when the window closes.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlsplit

MIN_SIZE = 200
_BOUNDS = ("left", "top", "right", "bottom")


def app_name(url: str) -> str:
    """Chromium's name for a --app window (GenerateApplicationNameFromURL: host + "_" + path)."""
    parts = urlsplit(url)
    return f"{parts.hostname or ''}_{parts.path or '/'}"


def _placements(tree, prefix: str = "") -> dict[str, dict]:
    """Flatten the nested placement dict back into {"www.python.org_/doc/": bounds}."""
    found: dict[str, dict] = {}
    if not isinstance(tree, dict):
        return found
    for key, value in tree.items():
        name = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict) and all(k in value for k in _BOUNDS):
            found[name] = value
        elif isinstance(value, dict):
            found.update(_placements(value, name))
    return found


def saved_placement(profile: Path, url: str) -> dict | None:
    """The bounds the browser last saved for this app's window, if any."""
    try:
        data = json.loads((profile / "Default" / "Preferences").read_text(encoding="utf-8"))
        tree = data["browser"]["app_window_placement"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    found = _placements(tree)
    name = app_name(url)
    if name in found:
        return found[name]
    # A separate profile normally holds just this one app, even if its URL was edited.
    return next(iter(found.values())) if len(found) == 1 else None


def window_args(placement: dict | None) -> list[str]:
    """Browser flags that reopen the window with the saved bounds."""
    if not placement:
        return []
    try:
        left, top, right, bottom = (int(placement[k]) for k in _BOUNDS)
    except (KeyError, TypeError, ValueError):
        return []
    width, height = right - left, bottom - top
    if width < MIN_SIZE or height < MIN_SIZE:
        return []
    args = [f"--window-size={width},{height}"]
    try:
        area = [int(placement[f"work_area_{k}"]) for k in _BOUNDS]
    except (KeyError, TypeError, ValueError):
        area = None
    # Only restore the position if it was on the screen it was saved on, so a window from a
    # monitor that has since been unplugged doesn't open out of sight.
    if area and area[0] <= left < area[2] and area[1] <= top < area[3]:
        args.append(f"--window-position={left},{top}")
    if placement.get("maximized") is True:
        args.append("--start-maximized")
    return args
