"""Each app has its icon files, and every icon key is used by an app."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

import brand

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ICON_CALL = re.compile(r"""set_app_icon\([^,]+,\s*["']([a-z_]+)["']\)""")


class AppIconTests(unittest.TestCase):
    def test_every_key_has_png_and_ico(self) -> None:
        for key in brand.APP_ICONS:
            with self.subTest(key=key):
                self.assertTrue((HERE / "icons" / f"{key}.ico").is_file())
                for size in brand.ICON_PNG_SIZES:
                    self.assertTrue((HERE / "icons" / f"{key}_{size}.png").is_file())

    def test_every_key_is_used_and_every_use_is_known(self) -> None:
        sources = [*REPO.glob("*.py"), *REPO.glob("pipelines/*/*.py")]
        used = set()
        for path in sources:
            if path.name.startswith("test_"):
                continue
            used.update(ICON_CALL.findall(path.read_text(encoding="utf-8", errors="replace")))
        self.assertEqual(used, set(brand.APP_ICONS))

    def test_unknown_key_is_ignored(self) -> None:
        self.assertFalse(brand.set_app_icon(object(), "no_such_app"))



class RunnerTests(unittest.TestCase):
    def test_runner_frames_ship_beside_brand(self) -> None:
        for name in brand.RUNNER_FRAMES:
            with self.subTest(name=name):
                self.assertTrue((HERE / name).is_file())

    def test_packaged_apps_with_a_runner_bundle_its_frames(self) -> None:
        # Without the frames, a packaged app shows the runner's text but no figure.
        for spec in sorted(HERE.parent.glob("*/*.spec")):
            script = spec.with_suffix(".py")
            if not script.is_file() or "brand.Runner(" not in script.read_text(encoding="utf-8"):
                continue
            with self.subTest(spec=spec.name):
                text = spec.read_text(encoding="utf-8")
                self.assertIn('"runner"', text)
                self.assertIn("runner_*.png", text)

    def test_runner_animates_and_stops(self) -> None:
        import tkinter as tk

        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("No display for Tk")
        root.withdraw()
        self.addCleanup(root.destroy)
        runner = brand.Runner(brand.add_header(root, "Title"))
        self.assertEqual(len(runner.images), len(brand.RUNNER_FRAMES))
        self.assertFalse(runner.running)

        runner.start("Running: Table Merger")
        self.assertTrue(runner.running)
        self.assertEqual(runner.text.cget("text"), "Running: Table Merger")
        first = runner.picture.cget("image")
        runner._tick()
        self.assertNotEqual(runner.picture.cget("image"), first)  # the next frame

        runner.stop()
        self.assertFalse(runner.running)
        self.assertEqual(runner.text.cget("text"), "")
        self.assertEqual(runner.picture.cget("image"), str(runner.blank))

if __name__ == "__main__":
    unittest.main()
