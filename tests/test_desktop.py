import unittest
from pathlib import Path

from xfce4_webapp import desktop
from xfce4_webapp.desktop import WebApp


class SlugTests(unittest.TestCase):
    def test_slugify(self):
        self.assertEqual(desktop.slugify("WhatsApp Web"), "whatsapp-web")
        self.assertEqual(desktop.slugify("  Café / Menü!  "), "cafe-menu")
        self.assertEqual(desktop.slugify("微信"), "app")


class ExecQuotingTests(unittest.TestCase):
    def test_plain_args_unquoted(self):
        self.assertEqual(desktop.exec_quote("--class=WebApp-x"), "--class=WebApp-x")

    def test_reserved_chars_are_quoted(self):
        self.assertEqual(
            desktop.exec_quote("--app=https://x.com/?a=1&b=2#top"),
            '"--app=https://x.com/?a=1&b=2#top"',
        )

    def test_percent_is_doubled(self):
        self.assertEqual(desktop.exec_quote("--app=https://x.com/a%20b"), "--app=https://x.com/a%%20b")

    def test_inner_quote_chars_escaped(self):
        self.assertEqual(desktop.exec_quote('a"b$c'), r'"a\"b\$c"')

    def test_exec_line_roundtrip(self):
        args = ["chromium", "--app=https://x.com/?q=a b&c=$d", "--user-data-dir=/home/u/my dir"]
        line = desktop.exec_line(args)
        # Undo the Desktop Entry layers: value escaping, %% field-code escaping, then shell-like quoting.
        raw = desktop.unescape_value(desktop.escape_value(line)).replace("%%", "%")
        self.assertEqual(split_exec(raw), args)


def split_exec(line):
    """Split an Exec value per the Desktop Entry spec (inside quotes, \\ escapes " ` $ \\)."""
    args, cur, quoted, i, has = [], [], False, 0, False
    while i < len(line):
        c = line[i]
        if quoted and c == "\\" and i + 1 < len(line) and line[i + 1] in '"`$\\':
            cur.append(line[i + 1])
            i += 2
            continue
        if c == '"':
            quoted, has = not quoted, True
        elif c == " " and not quoted:
            if cur or has:
                args.append("".join(cur))
            cur, has = [], False
        else:
            cur.append(c)
        i += 1
    if cur or has:
        args.append("".join(cur))
    return args


class RoundTripTests(unittest.TestCase):
    def make_app(self):
        return WebApp(
            slug="whatsapp", name="WhatsApp", url="https://web.whatsapp.com/",
            browser_id="chromium", icon="/tmp/icon.png", category="Office",
            comment="Chat\twith tabs\\ and newline\nhere",
            profile="/home/u/.local/share/xfce4-webapp/profiles/whatsapp",
        )

    def test_render_and_parse(self):
        app = self.make_app()
        text = desktop.to_desktop(app, ["chromium", f"--app={app.url}"])
        self.assertTrue(text.startswith("[Desktop Entry]\n"))
        self.assertIn("StartupWMClass=WebApp-whatsapp\n", text)
        self.assertIn("Categories=Office;X-WebApp;\n", text)
        parsed = desktop.from_desktop(text, Path("/x/webapp-whatsapp.desktop"))
        self.assertIsNotNone(parsed)
        for field in ("slug", "name", "url", "browser_id", "icon", "category", "comment", "profile"):
            self.assertEqual(getattr(parsed, field), getattr(app, field), field)

    def test_foreign_desktop_files_ignored(self):
        self.assertIsNone(desktop.from_desktop("[Desktop Entry]\nName=Firefox\nExec=firefox\n"))

    def test_parse_only_main_group(self):
        text = (
            "[Desktop Entry]\nName=A\nX-WebApp-Generator=xfce4-webapp\nX-WebApp-URL=https://a.com\n"
            "[Desktop Action new]\nName=B\n"
        )
        self.assertEqual(desktop.from_desktop(text).name, "A")


if __name__ == "__main__":
    unittest.main()
