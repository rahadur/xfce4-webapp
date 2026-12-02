"""Read and write .desktop launcher files (Desktop Entry Specification 1.5).

The .desktop file is the only store: everything needed to list, edit or remove a web app
is kept in X-WebApp-* keys inside it.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

GENERATOR = "xfce4-webapp"
FILE_PREFIX = "webapp-"
GROUP = "[Desktop Entry]"
FALLBACK_ICON = "web-browser"

# Main menu category -> name XFCE shows for it in the menu.
CATEGORIES = {
    "Network": "Internet",
    "Office": "Office",
    "Development": "Development",
    "Graphics": "Graphics",
    "AudioVideo": "Multimedia",
    "Game": "Games",
    "Education": "Education",
    "Utility": "Accessories",
}
DEFAULT_CATEGORY = "Network"


@dataclass
class WebApp:
    slug: str
    name: str
    url: str
    browser_id: str
    icon: str = ""
    category: str = DEFAULT_CATEGORY
    comment: str = ""
    profile: str = ""  # empty: use the browser's main profile
    extensions: list[str] = field(default_factory=list)  # ids from extensions.EXTENSIONS
    path: Path | None = None

    @property
    def wm_class(self) -> str:
        return f"WebApp-{self.slug}"

    @property
    def isolated(self) -> bool:
        return bool(self.profile)


def slugify(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")
    return slug or "app"


# Characters that force an Exec argument to be quoted (spec: "The Exec key").
_RESERVED = set(" \t\n\"'\\><~|&;$*?#()`")


def exec_quote(arg: str) -> str:
    arg = arg.replace("%", "%%")  # a literal % must not be read as a field code
    if arg and not any(c in _RESERVED for c in arg):
        return arg
    return '"' + re.sub(r'(["`$\\])', r"\\\1", arg) + '"'


def exec_line(args: list[str]) -> str:
    return " ".join(exec_quote(a) for a in args)


def escape_value(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
        .replace("\r", "\\r")
    )


_UNESCAPE = {"\\": "\\", "n": "\n", "t": "\t", "r": "\r", "s": " "}


def unescape_value(value: str) -> str:
    out = []
    i = 0
    while i < len(value):
        c = value[i]
        if c == "\\" and i + 1 < len(value) and value[i + 1] in _UNESCAPE:
            out.append(_UNESCAPE[value[i + 1]])
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def parse(text: str) -> dict[str, str]:
    """Key/value pairs of the [Desktop Entry] group."""
    entries: dict[str, str] = {}
    in_group = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            in_group = line == GROUP
            continue
        if in_group and "=" in line:
            key, value = line.split("=", 1)
            entries.setdefault(key.strip(), unescape_value(value.strip()))
    return entries


def to_desktop(app: WebApp, exec_args: list[str]) -> str:
    host = urlsplit(app.url).hostname or ""
    pairs = [
        ("Version", "1.5"),
        ("Type", "Application"),
        ("Name", app.name),
        ("Comment", app.comment),
        ("Exec", exec_line(exec_args)),
        ("Icon", app.icon or FALLBACK_ICON),
        ("Terminal", "false"),
        ("StartupNotify", "true"),
        ("StartupWMClass", app.wm_class),
        ("Categories", f"{app.category};X-WebApp;"),
        ("Keywords", f"{host};web;" if host else "web;"),
        ("X-WebApp-Generator", GENERATOR),
        ("X-WebApp-Slug", app.slug),
        ("X-WebApp-URL", app.url),
        ("X-WebApp-Browser", app.browser_id),
        ("X-WebApp-Category", app.category),
        ("X-WebApp-Profile", app.profile),
        ("X-WebApp-Extensions", "".join(f"{e};" for e in app.extensions)),
    ]
    lines = [GROUP]
    lines += [f"{k}={escape_value(v)}" for k, v in pairs if v or k.startswith("X-WebApp-")]
    return "\n".join(lines) + "\n"


def from_desktop(text: str, path: Path | None = None) -> WebApp | None:
    """Parse a launcher written by this tool; None for any other .desktop file."""
    e = parse(text)
    if e.get("X-WebApp-Generator") != GENERATOR or not e.get("X-WebApp-URL"):
        return None
    slug = e.get("X-WebApp-Slug")
    if not slug and path is not None:
        slug = path.stem[len(FILE_PREFIX):] if path.stem.startswith(FILE_PREFIX) else path.stem
    category = e.get("X-WebApp-Category", DEFAULT_CATEGORY)
    return WebApp(
        slug=slug or "app",
        name=e.get("Name", slug or ""),
        url=e["X-WebApp-URL"],
        browser_id=e.get("X-WebApp-Browser", ""),
        icon=e.get("Icon", ""),
        category=category if category in CATEGORIES else DEFAULT_CATEGORY,
        comment=e.get("Comment", ""),
        profile=e.get("X-WebApp-Profile", ""),
        extensions=[x for x in e.get("X-WebApp-Extensions", "").split(";") if x],
        path=path,
    )
