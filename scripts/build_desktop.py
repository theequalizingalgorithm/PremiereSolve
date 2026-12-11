from __future__ import annotations

import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    if sys.platform not in {"darwin", "win32"}:
        print(
            "Build the distributable on macOS or Windows; PyInstaller cannot "
            "cross-compile a native app for another operating system.",
            file=sys.stderr,
        )
        return 2
    from PyInstaller.__main__ import run

    run(
        [
            "--noconfirm",
            "--clean",
            "--windowed",
            "--onedir",
            "--name",
            "PremiereSolve",
            "--icon",
            str(ROOT / "assets" / ("premieresolve.icns" if sys.platform == "darwin" else "premieresolve.ico")),
            "--distpath",
            str(ROOT / "dist"),
            "--workpath",
            str(ROOT / "build" / "pyinstaller"),
            "--specpath",
            str(ROOT / "build"),
            "--paths",
            str(ROOT / "src"),
            "--add-data",
            f"{ROOT / 'assets'}{os.pathsep}assets",
            "--collect-all",
            "tkinterdnd2",
            str(ROOT / "src" / "premieresolve" / "desktop.py"),
        ]
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
