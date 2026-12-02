import struct
import unittest

from xfce4_webapp import icons

PNG = icons.PNG_SIG + b"\x00" * 32

HTML = """<!doctype html><html><head>
<title>  Inbox (3) -
  Mail </title>
<meta property="og:site_name" content="ExampleMail">
<link rel="icon" href="/favicon-32.png" sizes="32x32">
<link rel="shortcut icon" href="/favicon.ico">
<link rel="apple-touch-icon" href="/touch.png">
<link rel="mask-icon" href="/mask.svg">
<link rel="manifest" href="/site.webmanifest">
</head><body></body></html>"""


class ParseTests(unittest.TestCase):
    def test_parse_html(self):
        name, cands, manifest = icons.parse_html(HTML, "https://mail.example.com/inbox")
        self.assertEqual(name, "ExampleMail")
        self.assertEqual(manifest, "https://mail.example.com/site.webmanifest")
        by_url = {c.url: c.score for c in cands}
        self.assertEqual(by_url["https://mail.example.com/favicon-32.png"], 32)
        self.assertEqual(by_url["https://mail.example.com/touch.png"], 180)
        self.assertNotIn("https://mail.example.com/mask.svg", by_url)

    def test_title_used_when_no_meta(self):
        name, _, _ = icons.parse_html("<title>  My\n Site </title>", "https://a.com/")
        self.assertEqual(name, "My Site")

    def test_parse_manifest(self):
        text = """{"name": "Example Mail", "short_name": "Mail", "icons": [
            {"src": "icons/192.png", "sizes": "192x192"},
            {"src": "icons/512-mask.png", "sizes": "512x512", "purpose": "maskable"},
            {"src": "icons/any.svg", "sizes": "any", "type": "image/svg+xml"}]}"""
        name, cands = icons.parse_manifest(text, "https://a.com/static/site.webmanifest")
        self.assertEqual(name, "Mail")
        scores = {c.url.rsplit("/", 1)[1]: c.score for c in cands}
        self.assertEqual(scores, {"192.png": 192, "512-mask.png": 256, "any.svg": 512})


class FormatTests(unittest.TestCase):
    def test_sniff(self):
        self.assertEqual(icons.sniff(PNG), "png")
        self.assertEqual(icons.sniff(b'<?xml version="1.0"?>\n<svg xmlns="..."></svg>'), "svg")
        self.assertEqual(icons.sniff(b"\x00\x00\x01\x00\x01\x00"), "ico")
        self.assertIsNone(icons.sniff(b"<!doctype html><html>404</html>"))

    def test_ico_with_embedded_png(self):
        small_png = icons.PNG_SIG + b"small"
        big_png = icons.PNG_SIG + b"big-image"
        header = struct.pack("<HHH", 0, 1, 2)
        offset = 6 + 16 * 2
        e1 = struct.pack("<BBBBHHII", 16, 16, 0, 0, 1, 32, len(small_png), offset)
        e2 = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(big_png), offset + len(small_png))
        ico = header + e1 + e2 + small_png + big_png
        self.assertEqual(icons._ico_best_png(ico), big_png)

    def test_normalize_rejects_non_images(self):
        self.assertIsNone(icons.normalize(b"<html>not an image</html>"))

    def test_letter_icon(self):
        icon = icons.letter_icon("whatsapp", "https://web.whatsapp.com")
        self.assertEqual(icon.ext, "svg")
        self.assertIn(b">W</text>", icon.data)
        self.assertEqual(icons.sniff(icon.data), "svg")
        self.assertIn(b">?</text>", icons.letter_icon("!!!").data)


if __name__ == "__main__":
    unittest.main()
