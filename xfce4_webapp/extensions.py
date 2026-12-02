"""Browser extensions loaded into web apps by default (currently Vimium).

The extension's source is downloaded once from its GitHub release tag and loaded unpacked
with --load-extension. Every web app that uses the same browser shares that copy, so
updating it once updates them all (on their next start).
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.error import URLError
from urllib.request import Request, urlopen

from .browsers import FIREFOX, Browser

VERSION_FILE = ".xfce4-webapp-version"
MAX_ARCHIVE = 50 * 1024 * 1024
TIMEOUT = 30


class ExtensionError(Exception):
    pass


@dataclass(frozen=True)
class Extension:
    id: str
    label: str
    description: str
    github_repo: str
    fallback_tag: str  # used when the GitHub API can't be reached
    store_url: str


VIMIUM = Extension(
    id="vimium",
    label="Vimium",
    description="browse with the keyboard, Vim style",
    github_repo="philc/vimium",
    fallback_tag="v2.4.2",
    store_url="https://chromewebstore.google.com/detail/vimium/dbepggeogbaibhgnhhndojpepiihcmeb",
)
EXTENSIONS = {VIMIUM.id: VIMIUM}
DEFAULT = [VIMIUM.id]

# A web app window (--app) can't hold tabs, so Chrome puts any new tab in a separate,
# normal browser window. These become Vimium's default custom key mappings in our copy:
# "new tab" commands open in the current window instead, and tab-only commands are off.
# A user's own saved Vimium settings still take precedence.
APP_MODE_MARKER = "xfce4-webapp:app-mode"
VIMIUM_APP_MODE_KEYS = f"""# {APP_MODE_MARKER}
# This web app window has no tabs, so links open here instead of in a new browser window.
map F LinkHints.activateMode
map O Vomnibar.activate
map B Vomnibar.activateBookmarks
map gE Vomnibar.activateEditUrl
map P openCopiedUrlInCurrentTab
unmap <a-f>
unmap t
unmap yt
unmap W
"""
_VIMIUM_SETTINGS = "lib/settings.js"
_VIMIUM_DEFAULT_KEYS = 'keyMappings: "# Insert your preferred key mappings here.",'


def apply_app_mode(ext: Extension, ext_dir: Path) -> bool:
    """Patch an installed copy for tab-less app windows. Returns True if the copy is patched."""
    if ext.id != VIMIUM.id:
        return True
    settings = ext_dir / _VIMIUM_SETTINGS
    try:
        text = settings.read_text(encoding="utf-8")
    except OSError:
        return False
    if APP_MODE_MARKER in text:
        return True
    if text.count(_VIMIUM_DEFAULT_KEYS) != 1:
        return False  # a Vimium version we don't know how to patch: leave it untouched
    text = text.replace(_VIMIUM_DEFAULT_KEYS, f"keyMappings: {json.dumps(VIMIUM_APP_MODE_KEYS)},")
    settings.write_text(text, encoding="utf-8")
    return True


def get(ext_id: str) -> Extension:
    return EXTENSIONS[ext_id]


def install_dir(ext: Extension, browser: Browser) -> Path:
    return browser.data_dir() / "extensions" / ext.id


def installed_version(ext: Extension, browser: Browser) -> str | None:
    d = install_dir(ext, browser)
    if not (d / "manifest.json").is_file():
        return None
    try:
        return (d / VERSION_FILE).read_text().strip() or "unknown"
    except OSError:
        return "unknown"


def unavailable_reason(ext: Extension, browser: Browser, profile: str) -> str | None:
    """Why the extension can't be loaded automatically for this app, or None if it can."""
    if browser.engine == FIREFOX:
        return f"{ext.label} is only added automatically to Chromium-based browsers, not Firefox."
    if not profile:
        return (
            f"{ext.label} is only added automatically to apps with a separate profile. "
            f"With the shared profile, install it in your browser: {ext.store_url}"
        )
    if not browser.can_load_extensions:
        cmd = " ".join(browser.command) + f' --user-data-dir="{profile}" {ext.store_url}'
        return (
            f"{browser.label} no longer lets other programs load extensions (since version 137). "
            f"Install {ext.label} into this app's profile once with:\n  {cmd}"
        )
    return None


def _get(url: str, limit: int) -> bytes:
    req = Request(url, headers={"User-Agent": "xfce4-webapp", "Accept": "*/*"})
    try:
        with urlopen(req, timeout=TIMEOUT) as resp:
            data = resp.read(limit + 1)
    except (URLError, OSError) as e:
        raise ExtensionError(f"download failed ({getattr(e, 'reason', e)})") from e
    if len(data) > limit:
        raise ExtensionError("download is unexpectedly large")
    return data


def _version_key(tag: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", tag))


def latest_tag(ext: Extension) -> str:
    """Highest version tag on GitHub, or the pinned fallback if GitHub can't be reached."""
    try:
        data = json.loads(_get(f"https://api.github.com/repos/{ext.github_repo}/tags?per_page=100", 2_000_000))
        tags = [t["name"] for t in data if re.fullmatch(r"v?\d+(\.\d+)*", t.get("name", ""))]
    except (ExtensionError, ValueError, TypeError, KeyError):
        tags = []
    return max(tags, key=_version_key) if tags else ext.fallback_tag


def _download(ext: Extension, tag: str) -> bytes:
    return _get(f"https://github.com/{ext.github_repo}/archive/refs/tags/{tag}.tar.gz", MAX_ARCHIVE)


def _extract(archive: bytes, dest: Path) -> None:
    """Extract a GitHub source tarball into dest, dropping its top-level folder.

    Only regular files and folders are written; links and special files are skipped, and
    any path that would land outside dest is rejected.
    """
    try:
        tar = tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz")
    except tarfile.TarError as e:
        raise ExtensionError(f"downloaded archive is damaged ({e})") from e
    with tar:
        for member in tar:
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts:
                raise ExtensionError(f"archive contains an unsafe path: {member.name}")
            rel = path.parts[1:]
            if not rel:
                continue
            target = dest.joinpath(*rel)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                src = tar.extractfile(member)
                with src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                os.chmod(target, 0o644)


def install(ext: Extension, browser: Browser, tag: str | None = None) -> str:
    """Download and (re)install the extension for this browser. Returns the installed tag."""
    tag = tag or latest_tag(ext)
    dest = install_dir(ext, browser)
    dest.parent.mkdir(parents=True, exist_ok=True)
    archive = _download(ext, tag)
    tmp = Path(tempfile.mkdtemp(prefix=f".{ext.id}-", dir=dest.parent))
    try:
        _extract(archive, tmp)
        if not (tmp / "manifest.json").is_file():
            raise ExtensionError(f"{ext.label} {tag} has no manifest.json")
        apply_app_mode(ext, tmp)
        (tmp / VERSION_FILE).write_text(tag + "\n")
        os.chmod(tmp, 0o755)
        old = None
        if dest.exists():
            old = dest.with_name(f".{ext.id}-old")
            shutil.rmtree(old, ignore_errors=True)
            dest.rename(old)
        tmp.rename(dest)
        if old:
            shutil.rmtree(old, ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return tag


def ensure(ext: Extension, browser: Browser) -> Path:
    """The extension's folder for this browser, downloading it first if needed."""
    if installed_version(ext, browser) is None:
        install(ext, browser)
    else:
        apply_app_mode(ext, install_dir(ext, browser))  # copies made before the patch existed
    return install_dir(ext, browser)


def update(ext: Extension, browser: Browser) -> tuple[str | None, str]:
    """(previous version, current version); downloads only when a newer tag exists."""
    current = installed_version(ext, browser)
    tag = latest_tag(ext)
    if current == tag:
        apply_app_mode(ext, install_dir(ext, browser))
        return current, tag
    return current, install(ext, browser, tag)
