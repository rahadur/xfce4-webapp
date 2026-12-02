"""Command-line interface: xfce4-webapp add|list|edit|remove|launch|browsers|gui."""

from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
from dataclasses import asdict

from . import __version__, browsers, desktop, extensions, icons, manager, shortcuts
from .manager import WebAppError


def _info(msg: str) -> None:
    print(msg, file=sys.stderr)


def _warn_if_missing(browser_id: str | None) -> None:
    if browser_id:
        try:
            b = browsers.get(browser_id)
        except KeyError:
            return  # manager reports unknown ids
        if not b.installed:
            _info(f"warning: {b.label} does not seem to be installed; the launcher may not start.")


def _print_extension_notes(app) -> None:
    for note in manager.app_notes(app):
        _info(f"note: {note}")


def cmd_add(args) -> int:
    if len(args.target) == 1:
        name, url = None, args.target[0]
    elif len(args.target) == 2:
        name, url = args.target
    else:
        raise WebAppError("Usage: xfce4-webapp add [NAME] URL")
    url = manager.normalize_url(url)
    _warn_if_missing(args.browser)

    icon = icons.load_local_icon(args.icon) if args.icon else None
    if not args.no_fetch and (icon is None or not name):
        _info(f"Fetching {url} ...")
        site = icons.inspect_site(url)
        if site.error:
            _info(f"warning: {site.error}")
        name = name or site.name
        if icon is None:
            icon = icons.fetch_site_icon(url, site)
            if icon is None:
                _info("No icon found on the site; using a letter icon.")

    app = manager.add(
        name, url,
        browser_id=args.browser,
        category=args.category,
        isolated=not args.shared_profile,
        icon=icon,
        fetch_icon=False,
        comment=args.comment or "",
        extension_ids=[] if args.no_vimium else None,
    )
    print(f"Created '{app.name}' -> {app.path}")
    _print_extension_notes(app)
    print("It is now in the applications menu; right-click it there to add it to the panel.")
    return 0


def cmd_list(args) -> int:
    apps = manager.list_apps()
    if args.json:
        out = [{**asdict(a), "path": str(a.path)} for a in apps]
        print(json.dumps(out, indent=2))
        return 0
    if not apps:
        print("No web apps yet. Create one with: xfce4-webapp add NAME URL")
        return 0
    width = max(len(a.slug) for a in apps)
    for a in apps:
        tags = [a.browser_id, "own profile" if a.isolated else "shared profile", *a.extensions]
        print(f"{a.slug:<{width}}  {a.name}  <{a.url}>  [{', '.join(tags)}]")
        if args.paths:
            print(f"{'':<{width}}  {a.path}")
    return 0


def cmd_edit(args) -> int:
    app = manager.find(args.app)
    _warn_if_missing(args.browser)
    icon = None
    if args.icon:
        icon = icons.load_local_icon(args.icon)
    elif args.refetch_icon:
        url = manager.normalize_url(args.url) if args.url else app.url
        _info(f"Fetching icon from {url} ...")
        icon = icons.fetch_site_icon(url)
        if icon is None:
            _info("No icon found on the site; keeping the current icon.")
    isolated = None
    if args.shared_profile:
        isolated = False
    elif args.own_profile:
        isolated = True
    ext_ids = None
    if args.vimium:
        ext_ids = [*app.extensions, extensions.VIMIUM.id]
    elif args.no_vimium:
        ext_ids = [e for e in app.extensions if e != extensions.VIMIUM.id]
    app = manager.update(
        app, name=args.name, url=args.url, browser_id=args.browser,
        category=args.category, isolated=isolated, icon=icon, comment=args.comment,
        extension_ids=ext_ids,
    )
    print(f"Updated '{app.name}' -> {app.path}")
    _print_extension_notes(app)
    return 0


def cmd_remove(args) -> int:
    app = manager.find(args.app)
    purge = args.purge
    if app.profile and not purge and not args.keep_profile and sys.stdin.isatty():
        answer = input(f"Also delete the saved logins and data of '{app.name}'? [y/N] ")
        purge = answer.strip().lower() in ("y", "yes")
    manager.remove(app, purge_profile=purge)
    print(f"Removed '{app.name}'.")
    if app.profile and not purge:
        print(f"Its browser data was kept in {app.profile}")
    return 0


def cmd_launch(args) -> int:
    manager.launch(args.app)
    return 0


def cmd_exec(args) -> int:
    manager.exec_app(args.app)  # only returns on error
    return 1


def cmd_regenerate(args) -> int:
    done, failed = manager.regenerate(direct=args.direct)
    for app, error in failed:
        _info(f"{app.name}: {error}")
    if done or not failed:
        print(f"Updated {len(done)} launcher(s).")
    return 1 if failed else 0


def cmd_update_extensions(args) -> int:
    """Update the shared extension copies used by existing web apps."""
    wanted = {}
    for app in manager.list_apps():
        try:
            browser = browsers.get(app.browser_id)
        except KeyError:
            continue
        for ext_id in app.extensions:
            ext = extensions.EXTENSIONS.get(ext_id)
            if ext and not extensions.unavailable_reason(ext, browser, app.profile):
                wanted[(ext.id, browser.data_dir())] = (ext, browser)
    if not wanted:
        print("No web apps use extensions that can be updated.")
        return 0
    failed = 0
    for ext, browser in wanted.values():
        try:
            old, new = extensions.update(ext, browser)
        except extensions.ExtensionError as e:
            _info(f"{ext.label} ({browser.label}): {e}")
            failed += 1
            continue
        state = "already up to date" if old == new else f"{old or 'not installed'} -> {new}"
        print(f"{ext.label} ({browser.label}): {state}")
    print("Running web apps pick up the new version the next time they start.")
    return 1 if failed else 0


def _opens_manager(command: str) -> bool:
    """A shortcut command that opens this tool's window (ours, or one the user typed)."""
    return re.search(r"xfce4-webapp['\"]?( gui)?$", command.strip()) is not None


def cmd_shortcut(args) -> int:
    """Show, set or remove the XFCE keyboard shortcut that opens the manager window."""
    try:
        current = shortcuts.assigned(_opens_manager)
        if args.remove:
            for accel in current:
                shortcuts.release(accel, _opens_manager)
            print("Shortcut removed." if current else "No shortcut was set.")
            return 0
        if not args.keys:
            if current:
                print("Opens Web Apps: " + ", ".join(shortcuts.pretty(a) for a in current))
            else:
                print('No shortcut set. Set one with: xfce4-webapp shortcut "Super+W"')
            return 0
        tool = manager.tool_command()
        if not tool:
            raise WebAppError(
                "xfce4-webapp is not installed, so a shortcut would have nothing fixed to run. "
                "Run ./install.sh first."
            )
        accel = shortcuts.normalize(args.keys)
        # A full path, because XFCE doesn't run shortcuts through your shell's PATH.
        shortcuts.assign(accel, f"{shlex.quote(tool)} gui", _opens_manager)
        for old in current:
            if old != accel:
                shortcuts.release(old, _opens_manager)
    except shortcuts.ShortcutError as e:
        raise WebAppError(str(e)) from e
    print(f"{shortcuts.pretty(accel)} now opens Web Apps.")
    return 0


def cmd_browsers(args) -> int:
    found = {b.id: b for b in browsers.detect()}
    default = browsers.default()
    for bid in browsers.known_ids():
        b = found.get(bid) or browsers.get(bid)
        mark = "*" if default and default.id == bid else " "
        state = "installed" if bid in found else "not found"
        print(f"{mark} {bid:<17} {b.label:<36} {state}")
    print("\n* = default. Firefox web apps hide their toolbars only with a separate profile.")
    return 0


def cmd_gui(args) -> int:
    try:
        from . import gui
    except (ImportError, ValueError, AttributeError) as e:
        _info(f"The GUI needs PyGObject with GTK 3 ({e}).")
        _info("Install it with:  sudo apt install python3-gi gir1.2-gtk-3.0   (Debian/Ubuntu)")
        _info("              or: sudo dnf install python3-gobject gtk3        (Fedora)")
        return 1
    return gui.main()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="xfce4-webapp",
        description="Turn websites into desktop applications that open without browser toolbars.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", metavar="COMMAND")

    categories = list(desktop.CATEGORIES)

    a = sub.add_parser("add", help="create a web app launcher")
    a.add_argument("target", nargs="+", metavar="[NAME] URL",
                   help="optional name (default: taken from the site) and the web address")
    a.add_argument("-b", "--browser", help="browser id (see: xfce4-webapp browsers)")
    a.add_argument("-c", "--category", default=desktop.DEFAULT_CATEGORY, choices=categories,
                   help="menu category (default: %(default)s = Internet)")
    a.add_argument("-i", "--icon", metavar="FILE", help="use this image instead of the site's icon")
    a.add_argument("--no-fetch", action="store_true",
                   help="don't contact the site; use a letter icon unless --icon is given")
    a.add_argument("--shared-profile", action="store_true",
                   help="use your main browser profile (existing logins) instead of a separate one")
    a.add_argument("--comment", help="tooltip text in the menu")
    a.add_argument("--no-vimium", action="store_true",
                   help="don't add the Vimium keyboard-navigation extension (added by default)")
    a.set_defaults(func=cmd_add)

    ls = sub.add_parser("list", help="list web apps")
    ls.add_argument("--paths", action="store_true", help="also show .desktop file paths")
    ls.add_argument("--json", action="store_true", help="machine-readable output")
    ls.set_defaults(func=cmd_list)

    e = sub.add_parser("edit", help="change a web app")
    e.add_argument("app", help="name or id of the web app")
    e.add_argument("--name")
    e.add_argument("--url")
    e.add_argument("-b", "--browser")
    e.add_argument("-c", "--category", choices=categories)
    e.add_argument("--comment")
    icon_group = e.add_mutually_exclusive_group()
    icon_group.add_argument("-i", "--icon", metavar="FILE")
    icon_group.add_argument("--refetch-icon", action="store_true", help="download the site's icon again")
    prof = e.add_mutually_exclusive_group()
    prof.add_argument("--shared-profile", action="store_true", help="switch to the main browser profile")
    prof.add_argument("--own-profile", action="store_true", help="switch to a separate profile")
    vim = e.add_mutually_exclusive_group()
    vim.add_argument("--vimium", action="store_true", help="add the Vimium extension")
    vim.add_argument("--no-vimium", action="store_true", help="remove the Vimium extension")
    e.set_defaults(func=cmd_edit)

    r = sub.add_parser("remove", aliases=["rm"], help="remove a web app")
    r.add_argument("app", help="name or id of the web app")
    rg = r.add_mutually_exclusive_group()
    rg.add_argument("--purge", action="store_true", help="also delete its saved logins and data")
    rg.add_argument("--keep-profile", action="store_true", help="keep its saved logins and data")
    r.set_defaults(func=cmd_remove)

    la = sub.add_parser("launch", aliases=["run"], help="open a web app")
    la.add_argument("app", help="name or id of the web app")
    la.set_defaults(func=cmd_launch)

    # Used by the launchers' Exec line; not listed in --help.
    ex = sub.add_parser("exec")
    ex.add_argument("app")
    ex.set_defaults(func=cmd_exec)

    rg_ = sub.add_parser("regenerate", help="rewrite all launchers (done automatically by install.sh)")
    rg_.add_argument("--direct", action="store_true",
                     help="make launchers start the browser directly, without xfce4-webapp")
    rg_.set_defaults(func=cmd_regenerate)

    sub.add_parser("update-extensions", help="download the latest Vimium for your web apps").set_defaults(
        func=cmd_update_extensions)
    sc = sub.add_parser("shortcut", help="keyboard shortcut that opens this window, e.g. \"Super+W\"")
    sc.add_argument("keys", nargs="?", help='e.g. "Super+W" or "Ctrl+Alt+W"; omit to show the current one')
    sc.add_argument("--remove", action="store_true", help="remove the shortcut")
    sc.set_defaults(func=cmd_shortcut)
    sub.add_parser("browsers", help="show supported and installed browsers").set_defaults(func=cmd_browsers)
    sub.add_parser("gui", help="open the graphical manager").set_defaults(func=cmd_gui)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        return cmd_gui(args)
    try:
        return args.func(args)
    except WebAppError as e:
        _info(f"xfce4-webapp: {e}")
        return 1
    except (OSError, ValueError) as e:
        _info(f"xfce4-webapp: {e}")
        return 1
    except KeyboardInterrupt:
        return 130
