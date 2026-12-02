"""Create, list, edit, remove and launch web apps. Shared by the CLI and the GUI."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from . import browsers, desktop, extensions, geometry, icons, paths
from .browsers import Browser
from .desktop import WebApp
from .icons import IconData


class WebAppError(Exception):
    """An error meant to be shown to the user."""


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        raise WebAppError("The web address is empty.")
    if "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise WebAppError(f"Only http and https addresses are supported, not '{parts.scheme}'.")
    if not parts.hostname or any(c.isspace() for c in url):
        raise WebAppError(f"Not a valid web address: {url}")
    return url


def default_name(url: str) -> str:
    host = urlsplit(url).hostname or "Web App"
    return host[4:] if host.startswith("www.") else host


def desktop_path(slug: str) -> Path:
    return paths.applications_dir() / f"{desktop.FILE_PREFIX}{slug}.desktop"


def list_apps() -> list[WebApp]:
    apps = []
    for path in paths.applications_dir().glob(f"{desktop.FILE_PREFIX}*.desktop"):
        try:
            app = desktop.from_desktop(path.read_text(encoding="utf-8"), path)
        except (OSError, UnicodeDecodeError):
            continue
        if app:
            apps.append(app)
    return sorted(apps, key=lambda a: (a.name.casefold(), a.slug))


def find(query: str) -> WebApp:
    """Look up a web app by slug or (case-insensitive) name."""
    q = query.strip()
    apps = list_apps()
    for matches in (
        lambda a: a.slug == q,
        lambda a: a.name.casefold() == q.casefold(),
        lambda a: a.slug == desktop.slugify(q),
    ):
        hits = [a for a in apps if matches(a)]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            ids = ", ".join(a.slug for a in hits)
            raise WebAppError(f"'{query}' matches several web apps; use one of: {ids}")
    raise WebAppError(f"No web app named '{query}'.")


def _resolve_browser(browser_id: str | None) -> Browser:
    if not browser_id:
        found = browsers.default()
        if found is None:
            raise WebAppError(
                "No supported browser found. Install Chromium, Google Chrome, Brave, "
                "Microsoft Edge or Vivaldi (or choose one explicitly)."
            )
        return found
    try:
        return browsers.get(browser_id)
    except KeyError:
        known = ", ".join(browsers.known_ids())
        raise WebAppError(f"Unknown browser '{browser_id}'. Known browsers: {known}") from None


def _check_category(category: str) -> None:
    if category not in desktop.CATEGORIES:
        raise WebAppError(
            f"Unknown category '{category}'. Choose from: {', '.join(desktop.CATEGORIES)}"
        )


def _unique_slug(name: str) -> str:
    base = desktop.slugify(name)
    slug, n = base, 2
    while desktop_path(slug).exists():
        slug, n = f"{base}-{n}", n + 1
    return slug


def _atomic_write(path: Path, data: bytes, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def _icon_files(slug: str) -> list[Path]:
    pattern = re.compile(rf"^{re.escape(desktop.FILE_PREFIX + slug)}-[0-9a-f]{{8}}\.\w+$")
    d = paths.icons_dir()
    return [p for p in d.iterdir() if pattern.match(p.name)] if d.is_dir() else []


def _store_icon(slug: str, icon: IconData) -> str:
    # A content hash in the name makes XFCE pick up a changed icon instead of a cached one.
    digest = hashlib.sha1(icon.data).hexdigest()[:8]
    target = paths.icons_dir() / f"{desktop.FILE_PREFIX}{slug}-{digest}.{icon.ext}"
    for old in _icon_files(slug):
        if old != target:
            old.unlink(missing_ok=True)
    _atomic_write(target, icon.data)
    return str(target)


def _profile_for(browser: Browser, slug: str, isolated: bool) -> str:
    if not isolated:
        return ""
    profile = browser.profile_dir(slug)
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    return str(profile)


def _check_extensions(ids: list[str]) -> list[str]:
    unknown = [i for i in ids if i not in extensions.EXTENSIONS]
    if unknown:
        raise WebAppError(
            f"Unknown extension: {', '.join(unknown)}. Known: {', '.join(extensions.EXTENSIONS)}"
        )
    return list(dict.fromkeys(ids))


def _extension_dirs(app: WebApp, browser: Browser, strict: bool = True) -> list[Path]:
    """Folders to pass to --load-extension, downloading extensions on first use.

    strict=False skips an extension that can't be downloaded instead of failing.
    """
    dirs = []
    for ext_id in app.extensions:
        ext = extensions.EXTENSIONS.get(ext_id)
        if ext is None or extensions.unavailable_reason(ext, browser, app.profile):
            continue
        try:
            dirs.append(extensions.ensure(ext, browser))
        except extensions.ExtensionError as e:
            if not strict:
                continue
            raise WebAppError(
                f"Could not download {ext.label}: {e}. Check your internet connection and try "
                f"again, or turn {ext.label} off for this app."
            ) from e
    return dirs


def app_notes(app: WebApp) -> list[str]:
    """Things the user should know about how this app will look and behave."""
    browser = _resolve_browser(app.browser_id)
    notes = []
    if browser.engine == browsers.FIREFOX and not app.profile:
        notes.append(
            "Firefox can only hide its toolbars in a separate profile; with the shared profile "
            "this app opens as a normal Firefox window."
        )
    return notes + extension_notes(app)


def extension_notes(app: WebApp) -> list[str]:
    """Explanations for requested extensions that can't be loaded automatically."""
    browser = _resolve_browser(app.browser_id)
    notes = []
    for ext_id in app.extensions:
        ext = extensions.EXTENSIONS.get(ext_id)
        reason = ext and extensions.unavailable_reason(ext, browser, app.profile)
        if reason:
            notes.append(reason)
    return notes


def _launch_args(app: WebApp, browser: Browser, strict: bool = True) -> list[str]:
    return browser.launch_args(
        app.url, app.wm_class, Path(app.profile) if app.profile else None,
        _extension_dirs(app, browser, strict),
    )


def runtime_args(app: WebApp) -> list[str]:
    """The full browser command for opening the app now, including its last window size."""
    browser = _resolve_browser(app.browser_id)
    args = _launch_args(app, browser, strict=False)
    if app.profile and browser.engine == browsers.CHROMIUM:
        args += geometry.window_args(geometry.saved_placement(Path(app.profile), app.url))
    return args


def exec_app(target: str | WebApp) -> None:
    """Replace this process with the app's browser. Launchers call this via `xfce4-webapp exec`."""
    app = target if isinstance(target, WebApp) else find(target)
    args = runtime_args(app)
    try:
        os.execvp(args[0], args)
    except OSError as e:
        raise WebAppError(f"Could not start {app.name}: {e}") from e


def _tool_command() -> str | None:
    """Path of the installed xfce4-webapp command (install.sh exports XFCE4_WEBAPP_BIN)."""
    tool = os.environ.get("XFCE4_WEBAPP_BIN") or shutil.which("xfce4-webapp")
    if tool and os.path.isabs(tool) and os.access(tool, os.X_OK):
        return tool
    return None


def tool_command() -> str | None:
    """Absolute path of the installed xfce4-webapp command, or None."""
    return _tool_command()


def _write(app: WebApp, direct: bool = False) -> None:
    """Write the launcher.

    Normally its Exec line runs `xfce4-webapp exec <id>`, which restores the window size.
    direct=True (or no installed xfce4-webapp) runs the browser itself instead.
    """
    browser = _resolve_browser(app.browser_id)
    if app.profile:
        browser.prepare_profile(Path(app.profile))
    args = _launch_args(app, browser)  # also downloads extensions now, not on first launch
    tool = None if direct else _tool_command()
    if tool:
        args = [tool, "exec", app.slug]
    path = desktop_path(app.slug)
    _atomic_write(path, desktop.to_desktop(app, args).encode("utf-8"), 0o755)
    app.path = path
    refresh_menu()


def regenerate(direct: bool = False) -> tuple[list[WebApp], list[tuple[WebApp, str]]]:
    """Rewrite every launcher (after upgrading or before uninstalling). Returns (done, failed)."""
    done, failed = [], []
    for app in list_apps():
        try:
            _write(app, direct=direct)
            done.append(app)
        except (WebAppError, OSError) as e:
            failed.append((app, str(e)))
    return done, failed


def refresh_menu() -> None:
    """XFCE notices new files by itself; this also refreshes the MIME/app cache."""
    tool = shutil.which("update-desktop-database")
    if not tool:
        return
    try:
        subprocess.run(
            [tool, "-q", str(paths.applications_dir())],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def add(
    name: str | None,
    url: str,
    *,
    browser_id: str | None = None,
    category: str = desktop.DEFAULT_CATEGORY,
    isolated: bool = True,
    icon: IconData | None = None,
    fetch_icon: bool = True,
    comment: str = "",
    extension_ids: list[str] | None = None,
) -> WebApp:
    """Create a launcher. Missing name/icon are fetched from the site unless fetch_icon=False.

    extension_ids=None means the default extensions (Vimium); pass [] for none.
    """
    url = normalize_url(url)
    _check_category(category)
    ext_ids = _check_extensions(extensions.DEFAULT if extension_ids is None else extension_ids)
    browser = _resolve_browser(browser_id)
    name = (name or "").strip()

    site = icons.inspect_site(url) if fetch_icon and (icon is None or not name) else None
    if not name:
        name = (site.name if site else "") or default_name(url)
    if icon is None and site is not None:
        icon = icons.fetch_site_icon(url, site)
    if icon is None:
        icon = icons.letter_icon(name, url)

    slug = _unique_slug(name)
    app = WebApp(
        slug=slug,
        name=name,
        url=url,
        browser_id=browser.id,
        icon=_store_icon(slug, icon),
        category=category,
        comment=comment.strip() or f"Web app for {default_name(url)}",
        profile=_profile_for(browser, slug, isolated),
        extensions=ext_ids,
    )
    _write(app)
    return app


def update(
    target: str | WebApp,
    *,
    name: str | None = None,
    url: str | None = None,
    browser_id: str | None = None,
    category: str | None = None,
    isolated: bool | None = None,
    icon: IconData | None = None,
    comment: str | None = None,
    extension_ids: list[str] | None = None,
) -> WebApp:
    """Change an existing web app. Arguments left as None keep their current value."""
    app = target if isinstance(target, WebApp) else find(target)
    if extension_ids is not None:
        app.extensions = _check_extensions(extension_ids)
    if name is not None:
        if not name.strip():
            raise WebAppError("The name is empty.")
        app.name = name.strip()
    if url is not None:
        app.url = normalize_url(url)
    if category is not None:
        _check_category(category)
        app.category = category
    if comment is not None:
        app.comment = comment.strip()
    browser = _resolve_browser(browser_id or app.browser_id)
    app.browser_id = browser.id
    app.profile = _profile_for(browser, app.slug, app.isolated if isolated is None else isolated)
    if icon is not None:
        app.icon = _store_icon(app.slug, icon)
    _write(app)
    return app


def _is_managed_profile(profile: Path) -> bool:
    """Only ever delete profile directories this tool created."""
    return (
        profile.is_absolute()
        and ".." not in profile.parts
        and profile.parent.name == "profiles"
        and profile.parent.parent.name == paths.APP_ID
    )


def remove(target: str | WebApp, *, purge_profile: bool = False) -> WebApp:
    app = target if isinstance(target, WebApp) else find(target)
    (app.path or desktop_path(app.slug)).unlink(missing_ok=True)
    for icon_file in _icon_files(app.slug):
        icon_file.unlink(missing_ok=True)
    if purge_profile and app.profile:
        profile = Path(app.profile)
        if _is_managed_profile(profile) and profile.is_dir() and not profile.is_symlink():
            shutil.rmtree(profile)
    refresh_menu()
    return app


def launch(target: str | WebApp) -> None:
    app = target if isinstance(target, WebApp) else find(target)
    path = app.path or desktop_path(app.slug)
    for cmd in (["gio", "launch", str(path)], ["gtk-launch", path.stem]):
        if shutil.which(cmd[0]):
            break
    else:
        cmd = runtime_args(app)
    try:
        subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True,
        )
    except OSError as e:
        raise WebAppError(f"Could not start {app.name}: {e}") from e
