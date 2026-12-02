import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.fakes import VIMIUM_TARBALL
from xfce4_webapp import browsers, desktop, extensions, icons, manager, paths
from xfce4_webapp.manager import WebAppError

CHROMIUM = browsers.Browser("chromium", "Chromium", ("chromium",), browsers.CHROMIUM)
CHROME = browsers.Browser("chrome", "Google Chrome", ("google-chrome-stable",), browsers.CHROMIUM)


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (
            mock.patch.dict(os.environ, {"XDG_DATA_HOME": self.tmp.name}),
            mock.patch.object(browsers, "detect", return_value=[CHROMIUM]),
            mock.patch.object(manager, "refresh_menu"),
            # No network in tests.
            mock.patch.object(icons, "inspect_site", side_effect=AssertionError("network used")),
            mock.patch.object(extensions, "latest_tag", return_value="v2.4.2"),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.download = mock.patch.object(extensions, "_download", return_value=VIMIUM_TARBALL).start()
        self.addCleanup(mock.patch.stopall)
        self.vimium_dir = Path(self.tmp.name) / "xfce4-webapp" / "extensions" / "vimium"

    def add(self, name="WhatsApp", url="web.whatsapp.com", **kw):
        kw.setdefault("fetch_icon", False)
        return manager.add(name, url, **kw)

    def test_add_writes_launcher(self):
        app = self.add()
        path = paths.applications_dir() / "webapp-whatsapp.desktop"
        self.assertEqual(app.path, path)
        self.assertTrue(os.access(path, os.X_OK))
        text = path.read_text()
        self.assertIn("Exec=chromium --app=https://web.whatsapp.com --class=WebApp-whatsapp", text)
        self.assertIn(f"--user-data-dir={paths.profiles_dir() / 'whatsapp'}", text)
        self.assertTrue((paths.profiles_dir() / "whatsapp").is_dir())
        self.assertTrue(Path(app.icon).is_file())
        self.assertTrue(app.icon.endswith(".svg"))  # letter icon fallback

    def test_vimium_is_loaded_by_default(self):
        app = self.add()
        self.assertEqual(app.extensions, ["vimium"])
        self.assertIn(f" --load-extension={self.vimium_dir}\n", app.path.read_text())
        self.assertTrue((self.vimium_dir / "manifest.json").is_file())
        self.add(name="Second")
        self.assertEqual(self.download.call_count, 1)  # one shared copy
        self.assertEqual(manager.find("whatsapp").extensions, ["vimium"])
        self.assertEqual(manager.extension_notes(app), [])

    def test_vimium_opt_out_and_toggle(self):
        app = self.add(extension_ids=[])
        self.assertNotIn("--load-extension", app.path.read_text())
        self.download.assert_not_called()
        app = manager.update("whatsapp", extension_ids=["vimium"])
        self.assertIn("--load-extension=", app.path.read_text())
        app = manager.update("whatsapp", extension_ids=[])
        self.assertNotIn("--load-extension", app.path.read_text())
        with self.assertRaises(WebAppError):
            manager.update("whatsapp", extension_ids=["adblock"])

    def test_vimium_skipped_where_unsupported(self):
        shared = self.add(name="Shared", isolated=False)
        self.assertNotIn("--load-extension", shared.path.read_text())
        self.assertIn("separate profile", manager.extension_notes(shared)[0])
        with mock.patch.object(browsers, "detect", return_value=[CHROME]):
            chrome = self.add(name="Chrome App", browser_id="chrome")
            self.assertNotIn("--load-extension", chrome.path.read_text())
            self.assertIn("137", manager.extension_notes(chrome)[0])
        self.download.assert_not_called()

    def test_vimium_download_failure(self):
        self.download.side_effect = extensions.ExtensionError("download failed (offline)")
        with self.assertRaises(WebAppError) as ctx:
            self.add()
        self.assertIn("Vimium", str(ctx.exception))
        self.assertFalse((paths.applications_dir() / "webapp-whatsapp.desktop").exists())
        self.add(name="NoVim", extension_ids=[])  # still possible without it

    def test_desktop_file_validates(self):
        validator = shutil.which("desktop-file-validate")
        if not validator:
            self.skipTest("desktop-file-validate not installed")
        for category in desktop.CATEGORIES:
            app = self.add(name=f"Site {category}", url="https://example.com/?a=1&b=%20", category=category)
            result = subprocess.run([validator, str(app.path)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("error", result.stdout.lower(), result.stdout)

    def test_name_defaults_to_host(self):
        self.assertEqual(self.add(name=None, url="https://www.example.org/x").name, "example.org")

    def test_duplicate_names_get_unique_slugs(self):
        self.assertEqual(self.add().slug, "whatsapp")
        self.assertEqual(self.add().slug, "whatsapp-2")

    def test_shared_profile(self):
        app = self.add(isolated=False)
        self.assertEqual(app.profile, "")
        self.assertNotIn("--user-data-dir", app.path.read_text())

    def test_given_icon_is_stored(self):
        png = icons.IconData(icons.PNG_SIG + b"data", "png")
        app = self.add(icon=png)
        self.assertEqual(Path(app.icon).read_bytes(), png.data)

    def test_list_find_update_remove(self):
        self.add()
        self.add(name="Gmail", url="mail.google.com")
        # A foreign launcher in the same folder is ignored.
        (paths.applications_dir() / "webapp-foreign.desktop").write_text("[Desktop Entry]\nName=X\n")
        self.assertEqual([a.name for a in manager.list_apps()], ["Gmail", "WhatsApp"])
        self.assertEqual(manager.find("gmail").slug, "gmail")

        old_icon = manager.find("WhatsApp").icon
        app = manager.update(
            "whatsapp", name="WA", url="https://web.whatsapp.com/beta", isolated=False,
            icon=icons.IconData(icons.PNG_SIG + b"new", "png"),
        )
        reread = manager.find("WA")
        self.assertEqual((reread.url, reread.profile), ("https://web.whatsapp.com/beta", ""))
        self.assertEqual(app.slug, "whatsapp")  # file name and WM class stay stable
        self.assertFalse(Path(old_icon).exists())

        manager.remove("gmail", purge_profile=True)
        self.assertFalse((paths.applications_dir() / "webapp-gmail.desktop").exists())
        self.assertFalse((paths.profiles_dir() / "gmail").exists())
        self.assertEqual(list(paths.icons_dir().glob("webapp-gmail-*")), [])
        with self.assertRaises(WebAppError):
            manager.find("gmail")

    def test_remove_keeps_icons_of_similar_slug(self):
        self.add(name="foo")
        other = self.add(name="foo 2")  # slug foo-2
        manager.remove("foo")
        self.assertTrue(Path(other.icon).exists())

    def test_purge_refuses_unmanaged_profile(self):
        app = self.add()
        outside = Path(self.tmp.name) / "precious"
        outside.mkdir()
        app.profile = str(outside)
        manager.remove(app, purge_profile=True)
        self.assertTrue(outside.exists())

    def test_invalid_input(self):
        for bad in ("", "ftp://x.com", "https://", "exa mple.com"):
            with self.assertRaises(WebAppError, msg=bad):
                manager.normalize_url(bad)
        with self.assertRaises(WebAppError):
            self.add(category="Nope")
        with self.assertRaises(WebAppError):
            self.add(browser_id="netscape")

    def test_no_browser_installed(self):
        with mock.patch.object(browsers, "detect", return_value=[]):
            with self.assertRaises(WebAppError):
                self.add()


if __name__ == "__main__":
    unittest.main()
