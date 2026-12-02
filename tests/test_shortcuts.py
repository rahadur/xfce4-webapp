import io
import unittest
from contextlib import redirect_stdout
from unittest import mock

from xfce4_webapp import cli, manager, shortcuts
from xfce4_webapp.shortcuts import ShortcutError


class FakeXfconf:
    """In-memory stand-in for `xfconf-query -c xfce4-keyboard-shortcuts`."""

    def __init__(self, props):
        self.props = dict(props)

    def __call__(self, *args):
        if args == ("-l", "-v"):
            width = max(map(len, self.props), default=0)
            return "".join(f"{p:<{width}}  {v}\n" for p, v in sorted(self.props.items()))
        path = args[1]
        if args[2:] == ("-r",):
            self.props.pop(path, None)
        else:  # -p PATH -n -t TYPE -s VALUE
            self.props[path] = args[args.index("-s") + 1]
        return ""


# A fresh XFCE session: only the default set exists, custom set not in use yet.
DEFAULTS = {
    "/commands/default/<Super>e": "thunar",
    "/commands/default/<Primary><Alt>t": "exo-open --launch TerminalEmulator",
    "/xfwm4/default/<Super>Tab": "switch_window_key",
    "/xfwm4/default/<Alt>F4": "close_window_key",
}
TOOL = "/home/u/.local/bin/xfce4-webapp"


class NormalizeTests(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(shortcuts.normalize("Super+W"), "<Super>w")
        self.assertEqual(shortcuts.normalize("ctrl + alt + W"), "<Primary><Alt>w")
        self.assertEqual(shortcuts.normalize("Alt+Ctrl+Shift+Enter"), "<Primary><Shift><Alt>Return")
        self.assertEqual(shortcuts.normalize("<Control><Super>f5"), "<Primary><Super>F5")
        self.assertEqual(shortcuts.normalize("F9"), "F9")
        self.assertEqual(shortcuts.normalize("Win+,"), "<Super>comma")

    def test_rejects(self):
        for bad in ("", "W", "Shift+W", "Ctrl+", "Hyper+W", "Ctrl+Ü"):
            with self.assertRaises(ShortcutError, msg=bad):
                shortcuts.normalize(bad)

    def test_pretty(self):
        self.assertEqual(shortcuts.pretty("<Primary><Alt>w"), "Ctrl+Alt+W")
        self.assertEqual(shortcuts.pretty("<Super>Return"), "Super+Return")


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.xfconf = FakeXfconf(DEFAULTS)
        for p in (
            mock.patch.object(shortcuts, "_run", side_effect=self.xfconf),
            mock.patch.object(shortcuts, "available", return_value=True),
            mock.patch.object(manager, "_tool_command", return_value=TOOL),
        ):
            p.start()
            self.addCleanup(p.stop)

    def run_cli(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch("sys.stderr", io.StringIO()) as err:
            code = cli.main(["shortcut", *argv])
        return code, out.getvalue() + err.getvalue()

    def test_set_copies_defaults_and_enables_custom_set(self):
        code, out = self.run_cli("Super+W")
        self.assertEqual(code, 0, out)
        props = self.xfconf.props
        self.assertEqual(props["/commands/custom/<Super>w"], f"{TOOL} gui")
        self.assertEqual(props["/commands/custom/override"], "true")
        # Existing default shortcuts keep working after switching to the custom set.
        self.assertEqual(props["/commands/custom/<Super>e"], "thunar")
        self.assertEqual(props["/commands/custom/<Primary><Alt>t"], "exo-open --launch TerminalEmulator")
        self.assertIn("Super+W", self.run_cli()[1])

    def test_change_replaces_old_shortcut(self):
        self.run_cli("Super+W")
        self.run_cli("Ctrl+Alt+W")
        props = self.xfconf.props
        self.assertNotIn("/commands/custom/<Super>w", props)
        self.assertEqual(props["/commands/custom/<Primary><Alt>w"], f"{TOOL} gui")

    def test_conflicts_are_refused(self):
        code, out = self.run_cli("Super+E")
        self.assertEqual(code, 1)
        self.assertIn("thunar", out)
        code, out = self.run_cli("Alt+F4")
        self.assertEqual(code, 1)
        self.assertIn("window manager", out)
        self.assertNotIn("/commands/custom/override", self.xfconf.props)  # nothing changed

    def test_replaces_hand_made_entry_for_this_tool(self):
        self.xfconf.props["/commands/custom/override"] = "true"
        self.xfconf.props["/commands/custom/<Super>w"] = "xfce4-webapp"  # typed in Settings, PATH-dependent
        code, _ = self.run_cli("Super+W")
        self.assertEqual(code, 0)
        self.assertEqual(self.xfconf.props["/commands/custom/<Super>w"], f"{TOOL} gui")

    def test_remove(self):
        self.run_cli("Super+W")
        code, out = self.run_cli("--remove")
        self.assertEqual(code, 0)
        self.assertNotIn("/commands/custom/<Super>w", self.xfconf.props)
        self.assertEqual(self.xfconf.props["/commands/custom/<Super>e"], "thunar")
        self.assertIn("No shortcut set", self.run_cli()[1])

    def test_requires_installed_tool(self):
        with mock.patch.object(manager, "_tool_command", return_value=None):
            code, out = self.run_cli("Super+W")
        self.assertEqual(code, 1)
        self.assertIn("install.sh", out)


if __name__ == "__main__":
    unittest.main()
