from pathlib import Path

from PIL import Image

ASSETS = Path(__file__).resolve().parents[1] / "assets"


def main() -> None:
    with Image.open(ASSETS / "premieresolve-icon.png") as icon:
        if icon.mode != "RGBA" or icon.size != (1024, 1024):
            raise ValueError("Expected a 1024 × 1024 transparent RGBA icon")
        icon.save(ASSETS / "premieresolve.icns")
        icon.save(ASSETS / "premieresolve.ico", sizes=[(size, size) for size in (16, 32, 48, 64, 128, 256)])
        icon.resize((192, 192), Image.Resampling.LANCZOS).save(ASSETS / "premieresolve-logo.png")


if __name__ == "__main__":
    main()
