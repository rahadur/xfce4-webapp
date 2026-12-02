"""Detect installed browsers and build the command line that opens a site as an app window."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from . import paths

CHROMIUM = "chromium"  # supports --app=URL: a window with no tabs or address bar
FIREFOX = "firefox"  # no app mode; best available is --kiosk (fullscreen)


@dataclass(frozen=True)
class Browser:
    id: str
    label: str
    command: tuple[str, ...]
    engine: str
    flatpak_id: str | None = None
    installed: bool = True

    def data_dir(self) -> Path:
        """Where this browser's per-app data lives. Flatpak browsers can only use their sandbox."""
        if self.flatpak_id:
            return Path.home() / ".var" / "app" / self.flatpak_id / "data" / paths.APP_ID
        return paths.app_data_dir()

    def profile_dir(self, slug: str) -> Path:
        return self.data_dir() / "profiles" / slug

    @property
    def can_load_extensions(self) -> bool:
        """Whether --load-extension works. Google Chrome dropped it in version 137."""
        return self.engine == CHROMIUM and self.id not in ("chrome", "chrome-flatpak")

    def launch_args(
        self, url: str, wm_class: str, profile: Path | None, extension_dirs: list[Path] = (),
    ) -> list[str]:
        args = list(self.command)
        if self.engine == CHROMIUM:
            args += [f"--app={url}", f"--class={wm_class}", f"--name={wm_class}"]
            if profile:
                args.append(f"--user-data-dir={profile}")
            if extension_dirs and self.can_load_extensions:
                args.append("--load-extension=" + ",".join(str(d) for d in extension_dirs))
        else:
            args += ["--kiosk", "--class", wm_class, "--name", wm_class]
            if profile:
                args += ["--new-instance", "--profile", str(profile)]
            args.append(url)
        return args


# (id, label, executable names to try, engine)
_NATIVE = [
    ("chromium", "Chromium", ("chromium", "chromium-browser"), CHROMIUM),
    ("chrome", "Google Chrome", ("google-chrome-stable", "google-chrome"), CHROMIUM),
    ("brave", "Brave", ("brave-browser", "brave"), CHROMIUM),
    ("edge", "Microsoft Edge", ("microsoft-edge-stable", "microsoft-edge"), CHROMIUM),
    ("vivaldi", "Vivaldi", ("vivaldi-stable", "vivaldi"), CHROMIUM),
    ("firefox", "Firefox (fullscreen kiosk)", ("firefox",), FIREFOX),
]

# (id, label, flatpak application id, engine)
_FLATPAK = [
    ("chromium-flatpak", "Chromium (Flatpak)", "org.chromium.Chromium", CHROMIUM),
    ("chrome-flatpak", "Google Chrome (Flatpak)", "com.google.Chrome", CHROMIUM),
    ("brave-flatpak", "Brave (Flatpak)", "com.brave.Browser", CHROMIUM),
    ("edge-flatpak", "Microsoft Edge (Flatpak)", "com.microsoft.Edge", CHROMIUM),
    ("firefox-flatpak", "Firefox (Flatpak, fullscreen kiosk)", "org.mozilla.firefox", FIREFOX),
]


def _flatpak_roots() -> list[Path]:
    return [Path("/var/lib/flatpak/app"), paths.data_home() / "flatpak" / "app"]


def _known() -> list[Browser]:
    """Every supported browser, with its default command, whether installed or not."""
    known = [Browser(i, label, (names[0],), eng, installed=False) for i, label, names, eng in _NATIVE]
    known += [
        Browser(i, label, ("flatpak", "run", fid), eng, flatpak_id=fid, installed=False)
        for i, label, fid, eng in _FLATPAK
    ]
    return known


def detect() -> list[Browser]:
    """Installed browsers, app-mode (Chromium-family) browsers first."""
    found: list[Browser] = []
    for bid, label, names, engine in _NATIVE:
        for name in names:
            if shutil.which(name):
                found.append(Browser(bid, label, (name,), engine))
                break
    if shutil.which("flatpak"):
        roots = _flatpak_roots()
        for bid, label, fid, engine in _FLATPAK:
            if any((root / fid).is_dir() for root in roots):
                found.append(Browser(bid, label, ("flatpak", "run", fid), engine, flatpak_id=fid))
    found.sort(key=lambda b: b.engine != CHROMIUM)  # stable: keeps preference order
    return found


def known_ids() -> list[str]:
    return [b.id for b in _known()]


def get(browser_id: str) -> Browser:
    """The installed browser with this id, or its default definition (installed=False).

    Raises KeyError for an unknown id.
    """
    for b in detect():
        if b.id == browser_id:
            return b
    for b in _known():
        if b.id == browser_id:
            return b
    raise KeyError(browser_id)


def default() -> Browser | None:
    found = detect()
    return found[0] if found else None
