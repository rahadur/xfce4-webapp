import json
import tempfile
import unittest
from pathlib import Path

from xfce4_webapp import geometry

# As saved by Brave Browser Beta 1.101.57 (Chromium 159) on X11 for https://www.python.org/doc/
BRAVE_PREFS = {
    "browser": {
        "app_window_placement": {
            "www": {"python": {"org_/doc/": {
                "bottom": 1090, "left": 10, "maximized": False, "right": 955, "top": 59,
                "work_area_bottom": 1080, "work_area_left": 0,
                "work_area_right": 1920, "work_area_top": 29,
            }}},
        },
    },
}


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.profile = Path(self.tmp.name)

    def write_prefs(self, data):
        (self.profile / "Default").mkdir(exist_ok=True)
        (self.profile / "Default" / "Preferences").write_text(json.dumps(data))

    def test_app_name(self):
        self.assertEqual(geometry.app_name("https://www.python.org/doc/"), "www.python.org_/doc/")
        self.assertEqual(geometry.app_name("https://GitHub.com"), "github.com_/")
        self.assertEqual(geometry.app_name("https://a.com/x?q=1#h"), "a.com_/x")

    def test_brave_nested_placement(self):
        self.write_prefs(BRAVE_PREFS)
        placement = geometry.saved_placement(self.profile, "https://www.python.org/doc/")
        self.assertEqual(geometry.window_args(placement),
                         ["--window-size=945,1031", "--window-position=10,59"])

    def test_single_entry_used_when_url_changed(self):
        self.write_prefs(BRAVE_PREFS)
        self.assertIsNotNone(geometry.saved_placement(self.profile, "https://docs.python.org/3/"))

    def test_ambiguous_entries_not_guessed(self):
        prefs = json.loads(json.dumps(BRAVE_PREFS))
        prefs["browser"]["app_window_placement"]["a"] = {"com_/": {"left": 0, "top": 0, "right": 500, "bottom": 500}}
        self.write_prefs(prefs)
        self.assertIsNone(geometry.saved_placement(self.profile, "https://other.org/"))
        self.assertEqual(geometry.saved_placement(self.profile, "https://a.com")["right"], 500)

    def test_missing_or_broken_prefs(self):
        self.assertIsNone(geometry.saved_placement(self.profile, "https://a.com"))
        (self.profile / "Default").mkdir()
        (self.profile / "Default" / "Preferences").write_text("{not json")
        self.assertIsNone(geometry.saved_placement(self.profile, "https://a.com"))
        self.write_prefs({"browser": {}})
        self.assertIsNone(geometry.saved_placement(self.profile, "https://a.com"))

    def test_window_args_edge_cases(self):
        self.assertEqual(geometry.window_args(None), [])
        self.assertEqual(geometry.window_args({"left": 0, "top": 0, "right": 50, "bottom": 50}), [])
        # No work area recorded: size only.
        self.assertEqual(geometry.window_args({"left": 5, "top": 5, "right": 805, "bottom": 605}),
                         ["--window-size=800,600"])
        # Saved on a monitor that is to the right of the recorded work area: size only.
        off = {"left": 2500, "top": 100, "right": 3300, "bottom": 700, "work_area_left": 0,
               "work_area_top": 0, "work_area_right": 1920, "work_area_bottom": 1080}
        self.assertEqual(geometry.window_args(off), ["--window-size=800,600"])
        maxed = dict(off, left=0, right=800, maximized=True)
        self.assertEqual(geometry.window_args(maxed)[-1], "--start-maximized")


if __name__ == "__main__":
    unittest.main()
