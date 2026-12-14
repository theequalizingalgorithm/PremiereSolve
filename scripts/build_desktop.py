from __future__ import annotations

import os
from pathlib import Path
import plistlib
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
    app = ROOT / "dist" / "PremiereSolve.app"
    if sys.platform == "darwin" and app.is_dir():
        _write_macos_info(app / "Contents" / "Info.plist")
        # Editing Info.plist breaks the signature PyInstaller created, so sign again.
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app)], check=True)
    return 0


# The main executable is linked for macOS 11.0, so the bundle declares that minimum.
MACOS_MINIMUM_VERSION = "11.0"


def _write_macos_info(plist_path: Path) -> None:
    """Record the app version and the minimum macOS version in the bundle's Info.plist."""
    from premieresolve import __version__

    with plist_path.open("rb") as stream:
        info = plistlib.load(stream)
    info["CFBundleShortVersionString"] = __version__
    info["CFBundleVersion"] = __version__
    info["LSMinimumSystemVersion"] = MACOS_MINIMUM_VERSION
    with plist_path.open("wb") as stream:
        plistlib.dump(info, stream)


if __name__ == "__main__":
    raise SystemExit(main())
