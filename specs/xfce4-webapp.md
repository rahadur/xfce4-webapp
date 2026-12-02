# xfce4-webapp: specification

Status: implemented on `master`, plus `feature/keyboard-shortcuts`. Last updated 2026-12-02.
Audience: developers and coding agents working on this repository. Read this before
changing behaviour. It records what the application does, how it is built, and why each
non-obvious decision was made.

## 1. Purpose

Turn any website into a desktop application on XFCE:

- The site opens in its **own window without tabs or an address bar** (PWA-like).
- It appears in the XFCE applications menu (Whisker menu, app finder) with the site's
  icon. It can be pinned to the panel and gets its **own taskbar icon**.
- By default each web app has its **own browser profile**, so logins and cookies are kept
  separate from the main browser and from other web apps.
- **Vimium** (keyboard navigation) is loaded by default.
- The window reopens at the **size and position it was closed at**.

The result is a standard freedesktop `.desktop` launcher, so XFCE treats the web app like
any installed application. There are two interfaces: a CLI (`xfce4-webapp`) and a GTK 3
GUI ("Web Apps").

### Non-goals

- Installing real PWAs into the browser (`--app-id`, Web App Manifest install). See §10.
- Root or system-wide installation. Everything is per user.
- Desktops other than XFCE. Most of it works on any freedesktop desktop, but only XFCE is
  targeted and tested, and keyboard shortcuts use XFCE's xfconf.

## 2. Runtime environment

| Item | Requirement |
| --- | --- |
| Python | 3.9+ (stdlib only for the core and CLI) |
| GUI | PyGObject with GTK 3 (`python3-gi` / `python3-gobject`). It's imported lazily, so the CLI works without it |
| Browser | Chromium family (Chromium, Chrome, Brave, Edge, Vivaldi; native or Flatpak) or Firefox |
| Desktop | XFCE on X11 (verified by the user: Brave Beta 1.101 / Chromium 159 on X11) |
| Optional tools | `update-desktop-database`, `gio`/`gtk-launch`, `xfconf-query` (shortcuts) |

The development machine (Fedora on WSL) has **no XFCE, no GTK bindings and no browser**.
GUI code is only compile-checked there, and real behaviour is verified by the user on an
XFCE laptop. Keep core logic out of `gui.py` so that it stays testable.

## 3. Repository layout

```
xfce4_webapp/
  __init__.py      version
  __main__.py      python -m xfce4_webapp
  paths.py         XDG paths
  browsers.py      browser detection, launch arguments, Firefox profile setup
  desktop.py       .desktop format: WebApp model, render/parse, Exec quoting
  icons.py         site name and icon discovery, image normalisation, letter icon
  extensions.py    Vimium download, safe extraction, app-mode key patch
  geometry.py      restore window size/position from the browser's saved prefs
  shortcuts.py     XFCE keyboard shortcut (xfconf) for opening the manager window
  manager.py       add/update/remove/list/launch/exec/regenerate; used by CLI and GUI
  cli.py           argparse CLI
  gui.py           GTK 3 window and add/edit dialog
data/xfce4-webapp.desktop   menu entry for the manager ("Web Apps")
install.sh                  per-user install, upgrade and uninstall (no pip, no root)
tests/                      unittest suite (also runs under pytest); fakes.py holds test helpers
specs/                      this document
```

Dependency direction: `cli`/`gui` → `manager` → {`browsers`, `desktop`, `extensions`,
`geometry`, `icons`, `paths`, `shortcuts`}. Lower modules never import `manager`, `cli`
or `gui`. `extensions` imports `browsers`; `browsers` imports only `paths`.

## 4. Data model and storage

### 4.1 The `.desktop` file is the database

There is no separate registry. Each web app is one file:
`$XDG_DATA_HOME/applications/webapp-<slug>.desktop` (default `~/.local/share/applications`).
Every setting is in `X-WebApp-*` keys, so `list`/`edit`/`remove` read the files back.
Files without `X-WebApp-Generator=xfce4-webapp` are ignored, even if the name matches.

```ini
[Desktop Entry]
Version=1.5
Type=Application
Name=Python Docs
Comment=Web app for python.org
Exec=/home/u/.local/bin/xfce4-webapp exec python-docs
Icon=/home/u/.local/share/xfce4-webapp/icons/webapp-python-docs-1a2b3c4d.png
Terminal=false
StartupNotify=true
StartupWMClass=WebApp-python-docs
Categories=Network;X-WebApp;
Keywords=www.python.org;web;
X-WebApp-Generator=xfce4-webapp
X-WebApp-Slug=python-docs
X-WebApp-URL=https://www.python.org/doc/
X-WebApp-Browser=brave
X-WebApp-Category=Network
X-WebApp-Profile=/home/u/.local/share/xfce4-webapp/profiles/python-docs
X-WebApp-Extensions=vimium;
```

`WebApp` dataclass (`desktop.py`): `slug, name, url, browser_id, icon, category, comment,
profile ("" means shared main profile), extensions (list of ids), path`. Derived fields:
`wm_class = "WebApp-<slug>"` and `isolated = bool(profile)`.

Rules:
- **slug**: ASCII slug of the name (`slugify`). It's made unique with `-2`, `-3`, ... and
  **never changes**, even when the app is renamed. The file name, WM class, profile
  directory and icon file name all derive from it.
- **Categories**: one main category from `desktop.CATEGORIES` (Network, Office,
  Development, Graphics, AudioVideo, Game, Education, Utility), plus `X-WebApp`.
- **Exec quoting** follows the Desktop Entry spec. Arguments with reserved characters are
  double-quoted with `"` `` ` `` `$` `\` escaped, and `%` becomes `%%`. Then the
  string-value escaping (`\\`, `\n`, ...) is applied. See `exec_quote`, `escape_value`.
- Files are written atomically (temp file plus `os.replace`), with mode 0755.
- Every generated file must pass `desktop-file-validate`, which the tests run when it's
  available.

### 4.2 Filesystem layout

| What | Where |
| --- | --- |
| Launchers | `~/.local/share/applications/webapp-<slug>.desktop` |
| Icons | `~/.local/share/xfce4-webapp/icons/webapp-<slug>-<sha1[:8]>.<ext>` |
| Profiles (native browser) | `~/.local/share/xfce4-webapp/profiles/<slug>/` |
| Profiles (Flatpak browser) | `~/.var/app/<flatpak-id>/data/xfce4-webapp/profiles/<slug>/` |
| Vimium copy | `<browser data dir>/extensions/vimium/`, one copy shared by all apps of that browser |
| Installed tool | `~/.local/lib/xfce4-webapp/xfce4_webapp/` plus wrapper `~/.local/bin/xfce4-webapp` |
| Manager menu entry | `~/.local/share/applications/xfce4-webapp.desktop` |

- Icon file names contain a content hash so that XFCE's icon cache picks up a changed icon.
- Flatpak browsers can only write inside their sandbox, so their profiles and extensions
  live under `~/.var/app/...`. See `Browser.data_dir()`.
- `remove --purge` deletes a profile only if it is an `.../xfce4-webapp/profiles/<slug>`
  directory and not a symlink (`_is_managed_profile`).

## 5. Browsers (`browsers.py`)

`detect()` probes executables (`shutil.which`) and Flatpak app directories. Chromium-family
browsers are ordered before Firefox, and `default()` is the first one found. `get(id)`
returns a definition marked `installed=False` for a known but missing browser, so a
launcher can be generated anyway (the CLI warns).

| id | Command | Engine |
| --- | --- | --- |
| chromium | `chromium` / `chromium-browser` | chromium |
| chrome | `google-chrome-stable` / `google-chrome` | chromium (no `--load-extension`) |
| brave | `brave-browser` / `brave` | chromium |
| edge | `microsoft-edge-stable` / `microsoft-edge` | chromium |
| vivaldi | `vivaldi-stable` / `vivaldi` | chromium |
| firefox | `firefox` | firefox |
| *-flatpak | `flatpak run <id>` | same as native |

### 5.1 Chromium family launch arguments

```
<browser> --app=<url> --class=WebApp-<slug> --name=WebApp-<slug>
          [--user-data-dir=<profile>] [--load-extension=<dir>[,<dir>...]]
          [--window-size=W,H] [--window-position=X,Y] [--start-maximized]   (added at launch, §7)
```

- `--app` gives a window without tabs or an address bar.
- `--class`/`--name` set `WM_CLASS` to match `StartupWMClass`, so the taskbar groups each
  app separately.
- `--load-extension` is omitted for Google Chrome, because Chrome-branded builds removed it
  in Chrome 137 (`Browser.can_load_extensions`).

### 5.2 Firefox

Firefox has no `--app` mode. **Do not use `--kiosk`**: it opens fullscreen, which the user
rejected. Instead:

```
firefox --class WebApp-<slug> --name WebApp-<slug> --profile <profile> <url>
firefox --class ... --name ... --new-window <url>        (shared profile)
```

`Browser.prepare_profile()` runs on every save and on `regenerate`, and writes into the
app's own profile:
- `chrome/userChrome.css`, which collapses `#titlebar, #TabsToolbar, #nav-bar,
  #PersonalToolbar, #sidebar-main, #sidebar-box, #sidebar-splitter`.
- `user.js`, which enables `toolkit.legacyUserProfileCustomizations.stylesheets`, sets
  `browser.tabs.inTitlebar=0` (use the xfwm4 title bar, since tabs are hidden), sets
  `browser.link.open_newwindow=2` (new-tab links open a window instead of a hidden tab), and
  turns off first-run and default-browser prompts.

Notes:
- With a shared profile the toolbars **cannot** be hidden. `manager.app_notes()` warns about
  this in the CLI and GUI.
- `--new-instance` is deliberately not used. With it, reopening a running app fails with
  "Firefox is already running".
- Firefox restores its own window size per profile, so the geometry workaround is not
  applied.
- Vimium is not installed for Firefox.

## 6. Creating and editing apps (`manager.py`)

`add(name, url, *, browser_id, category, isolated=True, icon, fetch_icon=True, comment,
extension_ids=None)`:
1. Normalise the URL: add `https://` if there is no scheme; only http(s) is allowed.
2. Resolve the browser (explicit id, or `browsers.default()`; raise if none).
3. If the name or icon is missing, fetch them from the site (§6.1). The name falls back to
   the host without `www.`. The icon falls back to a letter icon.
4. Choose a unique slug, store the icon, create the profile (if isolated), and default
   `extensions` to `["vimium"]` when `extension_ids is None`.
5. `_write(app)`: prepare the profile (Firefox), resolve the extension dirs (downloading
   Vimium on first use, which raises `WebAppError` if that fails), build the Exec line,
   write the file atomically, and run `update-desktop-database`.

`update(target, **changes)`: `None` keeps the current value. The slug never changes.
Switching the profile or browser recomputes the profile path.
`remove(target, purge_profile)`: deletes the launcher and icons, and the profile if
requested and managed.
`launch(target)`: runs `gio launch <file>`, else `gtk-launch`, else the browser directly.

### 6.1 Site name and icon (`icons.py`)

- Fetch the page with a browser-like User-Agent, a 10 s timeout and a 5 MB cap. Parse
  `<link rel=icon|apple-touch-icon|fluid-icon>`, `<link rel=manifest>`, `<title>` and the
  `application-name` / `og:site_name` meta tags.
- In the manifest, the name is `short_name` or `name`, then the `icons` list. Icons whose
  purpose is only `maskable` score half.
- Always add `/apple-touch-icon.png` and `/favicon.ico` as fallbacks (some sites reject
  page fetches; WhatsApp returns HTTP 400 but its favicon works).
- Try candidates from the highest score down. Sniff the bytes (png/ico/jpg/gif/webp/svg,
  rejecting HTML error pages), convert with GdkPixbuf to PNG at most 256 px when available,
  keep SVG as is, and without GdkPixbuf use the largest PNG embedded in an ICO.
- If nothing works, `letter_icon()` makes an SVG coloured circle with the first letter. No
  libraries are needed.

## 7. Launch path and window geometry (`geometry.py`)

**Problem (verified by the user on Brave 1.101, X11):** Chromium saves `--app` window bounds
in `<profile>/Default/Preferences` under `browser.app_window_placement`, keyed by
`host + "_" + path` (for example `www.python.org_/doc/`). The key contains dots, so it is
stored **nested** (`{"www": {"python": {"org_/doc/": {left, top, right, bottom, maximized,
work_area_*}}}}`), and the browser never finds it on the next launch. The window always
opens at the default size.

**Solution:** launchers don't call the browser directly. Their Exec is
`<absolute path to xfce4-webapp> exec <slug>`. `manager.exec_app()` then:
1. Builds the normal launch arguments. Extensions that can't be downloaded are skipped here,
   so the app still opens.
2. For Chromium-family browsers with an isolated profile, reads the saved placement
   (`geometry.saved_placement`). It flattens the nested dict, matches `app_name(url)`, and
   falls back to the only entry if the profile has just one.
3. Adds `--window-size=W,H`. It adds `--window-position=X,Y` only if the top-left corner
   lies in the saved work area (so a window from an unplugged monitor doesn't open off
   screen), and `--start-maximized` if the window was maximized.
4. Calls `os.execvp` to replace itself with the browser, so there's no lingering process.

The browser still saves the bounds on close, so each launch uses the latest size.

The tool's path comes from `XFCE4_WEBAPP_BIN`, which the installed wrapper exports, else
`shutil.which`. If no installed tool is found, or `regenerate --direct` is used, Exec runs
the browser directly (there is then no geometry restore). `install.sh` runs `regenerate`
after every install, so upgrades fix old launchers. `--uninstall` runs `regenerate --direct`
first, so the launchers keep working without the tool.

## 8. Vimium (`extensions.py`)

- **Source:** the GitHub source tarball of the highest `vX.Y.Z` tag of `philc/vimium`. The
  pinned fallback is `v2.4.2`, used when the GitHub API is unreachable. The repository root
  loads directly as an unpacked MV3 extension, with no build step. The manifest contains
  `//` comments, which Chrome accepts, so don't parse it with strict JSON.
- **Install:** download (50 MB cap). Extract safely: only regular files and directories,
  no links, and paths containing `..` or absolute paths are rejected. Strip the top folder.
  Require `manifest.json`, write `.xfce4-webapp-version`, and swap the folder in atomically.
- **Use:** `--load-extension=<dir>`, only when the browser supports it **and** the app has
  an isolated profile. With a shared profile the flag would load into the main browser and
  is ignored if that browser is already running. `extensions.unavailable_reason()` explains
  each case (Chrome 137+, shared profile, Firefox). For Chrome it includes a one-time
  command that installs Vimium from the Web Store into the app's profile.
- **Updates:** `ensure()` downloads only if no copy exists. Later apps reuse the existing
  copy without checking for updates. `xfce4-webapp update-extensions` checks for a newer tag.
  Running apps pick it up on their next start.
- **App-mode key patch:** an `--app` window cannot hold tabs, so any tab Vimium creates
  (`chrome.tabs.create`) opens in a separate normal browser window. `apply_app_mode()`
  replaces the default `keyMappings` string in the copy's `lib/settings.js`
  (`keyMappings: "# Insert your preferred key mappings here.",`) with mappings that keep
  everything in the window:
  `map F LinkHints.activateMode`, `map O Vomnibar.activate`,
  `map B Vomnibar.activateBookmarks`, `map gE Vomnibar.activateEditUrl`,
  `map P openCopiedUrlInCurrentTab`, `unmap <a-f>`, `unmap t`, `unmap yt`, `unmap W`.
  - It is idempotent (marker `xfce4-webapp:app-mode`) and is applied on install, `ensure()`
    and `update()`.
  - If the expected line isn't found (a future Vimium version), the copy is left untouched.
  - The user's own saved Vimium settings still take precedence.
  - The mapping was validated with Vimium 2.4.2's own `KeyMappingsParser`, which reported
    no errors.

## 9. Keyboard shortcut for the manager (`shortcuts.py`, `cli shortcut`)

Scope: **one** shortcut that opens the xfce4-webapp manager window. There are deliberately
**no** per-web-app shortcuts. The user rejected that idea, and users can add those in XFCE
Settings themselves.

```
xfce4-webapp shortcut "Super+W"    # set (also: ./install.sh --shortcut "Super+W")
xfce4-webapp shortcut              # show
xfce4-webapp shortcut --remove
```

- XFCE stores shortcuts in the xfconf channel `xfce4-keyboard-shortcuts` as
  `/commands/custom/<accel> = command`. xfsettingsd applies changes immediately.
- The command is `<absolute path> gui`. **Why the absolute path:** XFCE runs shortcut
  commands without the login shell's `PATH`, which often lacks `~/.local/bin`, so a plain
  `xfce4-webapp` silently does nothing. That was the user's original problem.
- The custom set is only active when `/commands/custom/override` is `true`. Before the first
  write, all `/commands/default/*` entries are copied to `/commands/custom/*` and the
  override is set, mirroring Settings → Keyboard, so existing shortcuts keep working.
- Conflicts are refused, with nothing changed. A shortcut is rejected if the active command
  set (custom or default, depending on the override) uses it for another command, or the
  active `xfwm4` set uses it.
- Accelerators are normalised to XFCE's form: `<Primary><Shift><Alt><Super>key`, lowercase
  ASCII letters, GDK key names (`Return`, `F5`, `comma`). A modifier other than Shift is
  required unless the key is F1–F24, Print or an `XF86*` key.
- "Ours" means any command matching `xfce4-webapp['"]?( gui)?$`. This also replaces an
  entry the user typed by hand.
- All xfconf access goes through `shortcuts._run()` (`xfconf-query`). Tests replace it with
  an in-memory fake.

## 10. Key decisions

| Decision | Reason |
| --- | --- |
| `--app=URL` instead of installed PWAs (`--app-id`) | Needs no per-site install step. The user chose to keep `--app=URL` and fix window size separately (§7) |
| `.desktop` file is the only store | Nothing to get out of sync. XFCE already watches that folder |
| Separate profile per app by default | Separate logins, a reliable taskbar icon, and it's required for Vimium and for Firefox toolbar hiding |
| Python stdlib and GTK 3 | GTK 3 is XFCE's toolkit and PyGObject ships with XFCE distros. No pip install is needed |
| `install.sh` copies files and writes a wrapper, without using pip | Newer distros block `pip install --user` (PEP 668) |
| Patch the downloaded Vimium copy, not the user's settings | Chromium has no command-line way to seed extension storage. The patch changes only defaults |
| Geometry restore through `exec` instead of trusting the browser | Brave saves but never restores `--app` window bounds (§7) |
| Firefox: userChrome.css window, not `--kiosk` | The user wanted a normal window without a toolbar or address bar |

## 11. Known limitations

- Ctrl-click and links the site opens in new windows (`target=_blank` in Chromium) still open
  a normal browser window. Only Vimium's own commands are remapped.
- Google Chrome cannot auto-load Vimium (Chrome 137+). The user gets a one-time
  Web Store command instead.
- Edge and Vivaldi support for `--load-extension` is assumed, not verified. Brave works.
- Geometry restore is skipped for shared profiles and Firefox (Firefox handles it itself).
- On Wayland, `--window-position` may be ignored. Only X11 is verified.
- Firefox `userChrome.css` selectors may need updating when Firefox renames its UI elements.
- If the tool is uninstalled without `--uninstall`, launchers that use `exec` stop working.

## 12. Testing

```bash
python3 -m unittest discover -s tests -t .    # 74 tests; pytest also works
```

- No test touches the network. `icons.inspect_site`, `extensions._get`/`_download`/
  `latest_tag` and `shortcuts._run` are mocked, and `browsers.detect` is patched.
- Tests isolate the filesystem by pointing `XDG_DATA_HOME` at a temporary directory.
- `tests/fakes.py` builds GitHub-style tarballs, including a fake Vimium with
  `lib/settings.js`.
- `test_geometry.py` uses the exact Preferences structure captured from the user's Brave.
- `desktop-file-validate` runs on generated files when installed.
- Manual end-to-end checks used a fake `chromium` script on `PATH` that prints its arguments.
- GUI code cannot run on the development machine. Check it with
  `python3 -m py_compile xfce4_webapp/gui.py` and ask the user to verify on XFCE.

When adding behaviour, put the logic in a GUI-free module with unit tests, and keep `gui.py`
a thin layer.

## 13. Working conventions

- Branch from `master`, using `feature/<name>` or `fix/<name>`. The user merges into `master`.
- **Commit messages must not include a `Co-Authored-By` trailer or any AI attribution**
  (the user's explicit preference).
- Pushing uses SSH (`git@github.com:rahadur/xfce4-webapp.git`). The key has a passphrase, so
  a push must be run by the user (`! git push ...`), not from a non-interactive agent shell.
- The user tests on a separate XFCE laptop: `git pull && ./install.sh`, then tries the change.
  For behaviour that depends on the browser, ask for concrete output, such as the
  `Preferences` placement or `--version`, before designing a fix.
