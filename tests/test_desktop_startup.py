import sys
import tkinter as tk
import types
import unittest
from unittest.mock import patch

from premieresolve.desktop import _StartupSplash, main
from scripts import build_desktop


class DesktopStartupTests(unittest.TestCase):
    def test_logo_and_native_icons_have_transparent_surrounds(self) -> None:
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Desktop dependencies not installed")
        for name in ("premieresolve-icon.png", "premieresolve-logo.png", "premieresolve.icns", "premieresolve.ico"):
            with self.subTest(asset=name), Image.open(build_desktop.ROOT / "assets" / name) as image:
                if image.format == "ICO":
                    frames = [image.ico.getimage(size) for size in image.ico.sizes()]
                elif image.format == "ICNS":
                    frames = [image.icns.getimage(size) for size in image.icns.itersizes()]
                else:
                    frames = [image]
                for frame in frames:
                    alpha = frame.getchannel("A")
                    for column in (0, frame.width - 1):
                        for row in (0, frame.height - 1):
                            self.assertLessEqual(alpha.getpixel((column, row)), 2)
                    self.assertEqual(alpha.getpixel((frame.width // 2, frame.height // 2)), 255)

    def test_splash_is_visible_until_closed(self) -> None:
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No graphical display: {exc}")
        try:
            root.withdraw()
            splash = _StartupSplash(root)
            self.assertTrue(splash.window.winfo_ismapped())
            self.assertGreater(splash.image.width(), 0)
            splash.close()
            self.assertFalse(splash.window.winfo_exists())
        finally:
            root.destroy()

    def test_main_keeps_splash_until_window_is_initialized(self) -> None:
        events = []

        class FakeRoot:
            def withdraw(self):
                events.append("hide")

            def deiconify(self):
                events.append("show")

        class FakeSplash:
            def __init__(self, root):
                events.append("splash")

            def close(self):
                events.append("close-splash")

        class FakeWindow:
            def __init__(self, root, drop_type):
                events.append("initialize")

            def run(self):
                events.append("run")

        dnd = types.SimpleNamespace(
            DND_FILES="files", TkinterDnD=types.SimpleNamespace(Tk=FakeRoot)
        )
        with patch.dict(sys.modules, {"tkinterdnd2": dnd}), \
                patch("premieresolve.desktop._StartupSplash", FakeSplash), \
                patch("premieresolve.desktop.PremiereSolveWindow", FakeWindow):
            self.assertEqual(main(), 0)
        self.assertEqual(events, ["hide", "splash", "initialize", "close-splash", "show", "run"])

    def test_build_uses_platform_native_play_checkmark_icon(self) -> None:
        for platform, extension in (("darwin", ".icns"), ("win32", ".ico")):
            with self.subTest(platform=platform):
                calls = []
                package = types.ModuleType("PyInstaller")
                module = types.ModuleType("PyInstaller.__main__")
                module.run = calls.append
                with patch.object(build_desktop.sys, "platform", platform), \
                        patch.dict(sys.modules, {"PyInstaller": package, "PyInstaller.__main__": module}):
                    self.assertEqual(build_desktop.main(), 0)
                arguments = calls[0]
                icon = arguments[arguments.index("--icon") + 1]
                self.assertTrue(icon.endswith(extension))
                self.assertTrue(build_desktop.ROOT.joinpath(icon).is_file())


if __name__ == "__main__":
    unittest.main()
