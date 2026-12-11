from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def _macos_zstd_dylib() -> Path | None:
    """Return a Homebrew libzstd dylib to bundle into the macOS app, if present."""
    candidates = [
        Path("/opt/homebrew/lib/libzstd.dylib"),
        Path("/usr/local/lib/libzstd.dylib"),
    ]
    try:
        prefix = subprocess.run(
            ["brew", "--prefix", "zstd"], capture_output=True, text=True, check=True
        ).stdout.strip()
        candidates.insert(0, Path(prefix) / "lib" / "libzstd.dylib")
    except (OSError, subprocess.CalledProcessError):
        pass
    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve()
    return None


def main() -> int:
    if sys.platform not in {"darwin", "win32"}:
        print(
            "Build the distributable on macOS or Windows; PyInstaller cannot "
            "cross-compile a native app for another operating system.",
            file=sys.stderr,
        )
        return 2
    from PyInstaller.__main__ import run

    extra_args: list[str] = []
    if sys.platform == "darwin":
        zstd = _macos_zstd_dylib()
        if zstd is None:
            print(
                "warning: libzstd not found; compressed Resolve markers and audio "
                "paths will be reported as unreadable. Install with: brew install zstd",
                file=sys.stderr,
            )
        else:
            extra_args += ["--add-binary", f"{zstd}{os.pathsep}."]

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
            *extra_args,
            str(ROOT / "src" / "premieresolve" / "desktop.py"),
        ]
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
