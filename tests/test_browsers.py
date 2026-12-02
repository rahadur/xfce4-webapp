import tempfile
import unittest
from pathlib import Path
from unittest import mock

from xfce4_webapp import browsers


def fake_which(*present):
    return lambda name: f"/usr/bin/{name}" if name in present else None


class DetectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(browsers, "_flatpak_roots", return_value=[Path(self.tmp.name)])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_nothing_installed(self):
        with mock.patch("shutil.which", fake_which()):
            self.assertEqual(browsers.detect(), [])
            self.assertIsNone(browsers.default())

    def test_chromium_family_preferred_over_firefox(self):
        with mock.patch("shutil.which", fake_which("firefox", "brave-browser")):
            ids = [b.id for b in browsers.detect()]
        self.assertEqual(ids, ["brave", "firefox"])

    def test_alternate_executable_name(self):
        with mock.patch("shutil.which", fake_which("chromium-browser")):
            (b,) = browsers.detect()
        self.assertEqual((b.id, b.command), ("chromium", ("chromium-browser",)))

    def test_flatpak_detection(self):
        (Path(self.tmp.name) / "com.brave.Browser").mkdir()
        with mock.patch("shutil.which", fake_which("flatpak")):
            (b,) = browsers.detect()
        self.assertEqual(b.id, "brave-flatpak")
        self.assertEqual(b.command, ("flatpak", "run", "com.brave.Browser"))
        self.assertIn(".var/app/com.brave.Browser", str(b.profile_dir("x")))

    def test_get_unknown_and_not_installed(self):
        with mock.patch("shutil.which", fake_which()):
            self.assertFalse(browsers.get("vivaldi").installed)
            with self.assertRaises(KeyError):
                browsers.get("netscape")


class LaunchArgsTests(unittest.TestCase):
    def test_chromium_app_mode(self):
        b = browsers.Browser("chromium", "Chromium", ("chromium",), browsers.CHROMIUM)
        args = b.launch_args("https://a.com", "WebApp-a", Path("/p/a"))
        self.assertEqual(args, [
            "chromium", "--app=https://a.com", "--class=WebApp-a", "--name=WebApp-a",
            "--user-data-dir=/p/a",
        ])

    def test_load_extension(self):
        dirs = [Path("/e/vimium"), Path("/e/other")]
        b = browsers.Browser("brave", "Brave", ("brave-browser",), browsers.CHROMIUM)
        self.assertEqual(b.launch_args("https://a.com", "W", Path("/p"), dirs)[-1],
                         "--load-extension=/e/vimium,/e/other")
        chrome = browsers.Browser("chrome", "Chrome", ("google-chrome-stable",), browsers.CHROMIUM)
        self.assertFalse(chrome.can_load_extensions)
        self.assertNotIn("--load-extension", " ".join(chrome.launch_args("https://a.com", "W", Path("/p"), dirs)))

    def test_chromium_shared_profile(self):
        b = browsers.Browser("chrome", "Chrome", ("google-chrome-stable",), browsers.CHROMIUM)
        self.assertNotIn("--user-data-dir", " ".join(b.launch_args("https://a.com", "W", None)))

    def test_firefox_window_with_profile(self):
        b = browsers.Browser("firefox", "Firefox", ("firefox",), browsers.FIREFOX)
        args = b.launch_args("https://a.com", "WebApp-a", Path("/p/a"))
        self.assertEqual(args, ["firefox", "--class", "WebApp-a", "--name", "WebApp-a",
                                "--profile", "/p/a", "https://a.com"])
        self.assertNotIn("--kiosk", b.launch_args("https://a.com", "W", None))
        self.assertIn("--new-window", b.launch_args("https://a.com", "W", None))

    def test_firefox_profile_hides_toolbars(self):
        b = browsers.Browser("firefox", "Firefox", ("firefox",), browsers.FIREFOX)
        with tempfile.TemporaryDirectory() as tmp:
            b.prepare_profile(Path(tmp))
            user_js = (Path(tmp) / "user.js").read_text()
            css = (Path(tmp) / "chrome" / "userChrome.css").read_text()
        self.assertIn('"toolkit.legacyUserProfileCustomizations.stylesheets", true', user_js)
        self.assertIn('"browser.tabs.inTitlebar", 0', user_js)
        self.assertIn("#nav-bar", css)
        self.assertIn("visibility: collapse", css)

    def test_chromium_profile_untouched(self):
        b = browsers.Browser("chromium", "Chromium", ("chromium",), browsers.CHROMIUM)
        with tempfile.TemporaryDirectory() as tmp:
            b.prepare_profile(Path(tmp))
            self.assertEqual(list(Path(tmp).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
