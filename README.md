# xfce4-webapp

Turn any website into a desktop application for XFCE. Each web app:

- opens in its own window **without tabs or address bar** (Chromium's `--app` mode), like a PWA
- appears in the applications menu (Whisker menu, app finder) with the site's icon
- can be pinned to the panel and gets its **own taskbar icon**
- optionally keeps its **own browser profile** (separate logins and cookies)
- comes with **[Vimium](https://github.com/philc/vimium)** built in, so you can browse with the keyboard

It works by writing a standard `.desktop` file to `~/.local/share/applications/`, which XFCE
picks up within seconds, so there is nothing to restart.

## Install

```bash
./install.sh            # installs to ~/.local/bin/xfce4-webapp and adds "Web Apps" to the menu
./install.sh --uninstall
```

Requirements: Python 3.9+, plus a Chromium-family browser (Chromium, Google Chrome, Brave,
Microsoft Edge or Vivaldi; native or Flatpak). The GUI also needs PyGObject with GTK 3, which
most XFCE systems already have:

| Distro | Package |
| --- | --- |
| Debian / Ubuntu / Mint / Xubuntu | `sudo apt install python3-gi gir1.2-gtk-3.0` |
| Fedora | `sudo dnf install python3-gobject gtk3` |
| Arch / Manjaro | `sudo pacman -S python-gobject gtk3` |

## Use

**GUI:** open *Web Apps* from the menu, or run `xfce4-webapp`. Click *Add Web App*, type an address,
and the name and icon are fetched automatically.

**Command line:**

```bash
xfce4-webapp add https://web.whatsapp.com                 # name + icon taken from the site
xfce4-webapp add "Gmail" mail.google.com --category Office
xfce4-webapp add "Notion" notion.so --shared-profile      # use your normal browser logins
xfce4-webapp add "Intranet" intranet.local --icon ~/logo.png --browser brave
xfce4-webapp add "Docs" docs.google.com --no-vimium      # without Vimium

xfce4-webapp list
xfce4-webapp edit gmail --name "Mail" --refetch-icon
xfce4-webapp edit gmail --no-vimium                      # or --vimium to turn it back on
xfce4-webapp update-extensions                           # get the latest Vimium release
xfce4-webapp launch gmail
xfce4-webapp remove gmail --purge                         # --purge also deletes its logins/data
xfce4-webapp browsers                                     # which browsers were found
```

To add a web app to the panel: right-click it in the Whisker menu, then choose *Add to Panel*.

### Keyboard shortcut for Web Apps

```bash
xfce4-webapp shortcut "Super+W"     # or: ./install.sh --shortcut "Super+W"
xfce4-webapp shortcut               # show the current shortcut
xfce4-webapp shortcut --remove
```

This adds an entry to XFCE's *Settings → Keyboard → Application Shortcuts* that runs
`~/.local/bin/xfce4-webapp gui` by its full path. A plain `xfce4-webapp` command typed into
that dialog often does nothing, because XFCE runs shortcuts without your shell's `PATH`.
Shortcuts already used by another app or by the window manager are refused.

## Where things go

| What | Where |
| --- | --- |
| Launchers | `~/.local/share/applications/webapp-<id>.desktop` |
| Icons | `~/.local/share/xfce4-webapp/icons/` |
| Separate profiles | `~/.local/share/xfce4-webapp/profiles/<id>/` (Flatpak browsers: inside `~/.var/app/<browser>/`) |
| Vimium | `~/.local/share/xfce4-webapp/extensions/vimium/`, one copy shared by all web apps |

The `.desktop` files are the only record kept: all settings live in `X-WebApp-*` keys inside them.

## Vimium

New web apps load [Vimium](https://github.com/philc/vimium) by default. The first web app you
create downloads the latest release from GitHub. After that, every app loads that same copy
through Chromium's `--load-extension` flag. Press `?` inside a web app to see the shortcuts.
For example, `f` shows link hints, `j`/`k` scroll, and `H`/`L` go back and forward.

Vimium is added automatically only when the browser and settings allow it:

| Situation | What happens |
| --- | --- |
| Chromium, Brave, Edge or Vivaldi, with a separate profile | Loaded automatically |
| Google Chrome | Chrome 137 and later block `--load-extension`, so the tool prints a one-time command that installs Vimium from the Chrome Web Store into that app's profile |
| Shared profile | Not added, because it would end up in your main browser. Install it there yourself |
| Firefox | Not added automatically |

`xfce4-webapp update-extensions` downloads a newer Vimium release when one exists. Each app
picks it up the next time it starts.

## Notes

- **Window size:** launchers start apps through `xfce4-webapp exec <id>`. That step reads the window
  size and position the browser saved last time and passes them back with `--window-size` and
  `--window-position`, because some browsers (seen in Brave 1.101) save the size but never restore
  it. `install.sh` updates older launchers automatically (`xfce4-webapp regenerate`). Uninstalling
  switches them back to starting the browser directly.

- **Firefox** has no app mode like Chromium's `--app`. Firefox web apps open as a normal window, and the
  app's own profile gets a `userChrome.css` that hides the tabs, address bar and bookmarks, plus a
  `user.js` that turns that stylesheet on. That needs a separate profile: with `--shared-profile`,
  a Firefox web app opens as an ordinary Firefox window. Both files are rewritten whenever the app is saved.
- **Taskbar grouping** relies on `StartupWMClass=WebApp-<id>`. If a web app groups with your main
  browser window, run `xprop WM_CLASS` and click the app window to see the class it really uses.
  This happens more often with `--shared-profile`.

## Development

```bash
python3 -m unittest discover -s tests -t .   # or: pytest
python3 -m xfce4_webapp --help               # run from the source tree
```
