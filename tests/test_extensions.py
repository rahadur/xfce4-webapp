import json
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.fakes import VIMIUM_TARBALL, tarball
from xfce4_webapp import browsers, extensions
from xfce4_webapp.extensions import VIMIUM, ExtensionError

CHROMIUM = browsers.Browser("chromium", "Chromium", ("chromium",), browsers.CHROMIUM)
CHROME = browsers.Browser("chrome", "Google Chrome", ("google-chrome-stable",), browsers.CHROMIUM)
FIREFOX = browsers.Browser("firefox", "Firefox", ("firefox",), browsers.FIREFOX)


class ExtractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dest = Path(self.tmp.name) / "out"
        self.dest.mkdir()

    def test_strips_top_folder(self):
        extensions._extract(VIMIUM_TARBALL, self.dest)
        self.assertTrue((self.dest / "manifest.json").is_file())
        self.assertTrue((self.dest / "content_scripts" / "vimium.js").is_file())

    def test_rejects_path_traversal(self):
        evil = tarball({"../../evil.txt": b"x"})
        with self.assertRaises(ExtensionError):
            extensions._extract(evil, self.dest)
        self.assertFalse((Path(self.tmp.name) / "evil.txt").exists())

    def test_skips_links(self):
        link = tarfile.TarInfo("vimium-2.4.2/passwd")
        link.type = tarfile.SYMTYPE
        link.linkname = "/etc/passwd"
        extensions._extract(tarball({"manifest.json": b"{}"}, extra=[link]), self.dest)
        self.assertFalse(os.path.lexists(self.dest / "passwd"))

    def test_damaged_archive(self):
        with self.assertRaises(ExtensionError):
            extensions._extract(b"not a tarball", self.dest)


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (
            mock.patch.dict(os.environ, {"XDG_DATA_HOME": self.tmp.name}),
            mock.patch.object(extensions, "_get", side_effect=AssertionError("network used")),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_latest_tag_picks_highest_version(self):
        tags = [{"name": n} for n in ("v2.4.2", "v2.10.0", "v2.9.1", "nightly", "1.67")]
        with mock.patch.object(extensions, "_get", return_value=json.dumps(tags).encode()):
            self.assertEqual(extensions.latest_tag(VIMIUM), "v2.10.0")

    def test_latest_tag_falls_back_offline(self):
        with mock.patch.object(extensions, "_get", side_effect=ExtensionError("offline")):
            self.assertEqual(extensions.latest_tag(VIMIUM), VIMIUM.fallback_tag)

    def test_ensure_downloads_once_and_update_replaces(self):
        with mock.patch.object(extensions, "latest_tag", return_value="v2.4.2"), \
                mock.patch.object(extensions, "_download", return_value=VIMIUM_TARBALL) as dl:
            d = extensions.ensure(VIMIUM, CHROMIUM)
            extensions.ensure(VIMIUM, CHROMIUM)
            self.assertEqual(dl.call_count, 1)
            self.assertEqual(d, Path(self.tmp.name) / "xfce4-webapp" / "extensions" / "vimium")
            self.assertEqual(extensions.installed_version(VIMIUM, CHROMIUM), "v2.4.2")
            self.assertEqual(extensions.update(VIMIUM, CHROMIUM), ("v2.4.2", "v2.4.2"))
            self.assertEqual(dl.call_count, 1)  # already current: no download
        (d / "stale.js").write_text("old")
        with mock.patch.object(extensions, "latest_tag", return_value="v2.5.0"), \
                mock.patch.object(extensions, "_download", return_value=VIMIUM_TARBALL):
            self.assertEqual(extensions.update(VIMIUM, CHROMIUM), ("v2.4.2", "v2.5.0"))
        self.assertFalse((d / "stale.js").exists())
        self.assertEqual([p.name for p in d.parent.iterdir()], ["vimium"])  # no temp leftovers

    def test_archive_without_manifest_is_rejected(self):
        with mock.patch.object(extensions, "latest_tag", return_value="v1"), \
                mock.patch.object(extensions, "_download", return_value=tarball({"README": b"x"})):
            with self.assertRaises(ExtensionError):
                extensions.ensure(VIMIUM, CHROMIUM)
        self.assertIsNone(extensions.installed_version(VIMIUM, CHROMIUM))


class AppModeKeysTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        extensions._extract(VIMIUM_TARBALL, self.dir)
        self.settings = self.dir / "lib" / "settings.js"

    def test_patch_sets_default_key_mappings(self):
        self.assertTrue(extensions.apply_app_mode(VIMIUM, self.dir))
        text = self.settings.read_text()
        line = next(l for l in text.splitlines() if "keyMappings:" in l)
        value = json.loads(line.split("keyMappings:", 1)[1].strip().rstrip(","))
        self.assertEqual(value, extensions.VIMIUM_APP_MODE_KEYS)
        self.assertIn("map F LinkHints.activateMode", value)
        self.assertTrue(extensions.apply_app_mode(VIMIUM, self.dir))  # idempotent
        self.assertEqual(self.settings.read_text(), text)

    def test_unknown_vimium_version_left_untouched(self):
        self.settings.write_text("const defaultOptions = { keyMappings: '' };\n")
        self.assertFalse(extensions.apply_app_mode(VIMIUM, self.dir))
        self.assertEqual(self.settings.read_text(), "const defaultOptions = { keyMappings: '' };\n")

    def test_install_and_ensure_patch(self):
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": self.tmp.name}), \
                mock.patch.object(extensions, "latest_tag", return_value="v2.4.2"), \
                mock.patch.object(extensions, "_download", return_value=VIMIUM_TARBALL):
            d = extensions.ensure(VIMIUM, CHROMIUM)
            settings = d / "lib" / "settings.js"
            self.assertIn(extensions.APP_MODE_MARKER, settings.read_text())
            # A copy installed before this patch existed gets patched on next use.
            settings.write_bytes(b'  keyMappings: "# Insert your preferred key mappings here.",\n')
            extensions.ensure(VIMIUM, CHROMIUM)
            self.assertIn(extensions.APP_MODE_MARKER, settings.read_text())


class AvailabilityTests(unittest.TestCase):
    def test_reasons(self):
        self.assertIsNone(extensions.unavailable_reason(VIMIUM, CHROMIUM, "/p"))
        self.assertIn("separate profile", extensions.unavailable_reason(VIMIUM, CHROMIUM, ""))
        chrome = extensions.unavailable_reason(VIMIUM, CHROME, "/p")
        self.assertIn("137", chrome)
        self.assertIn('google-chrome-stable --user-data-dir="/p" https://chromewebstore', chrome)
        self.assertIn("Firefox", extensions.unavailable_reason(VIMIUM, FIREFOX, "/p"))


if __name__ == "__main__":
    unittest.main()
