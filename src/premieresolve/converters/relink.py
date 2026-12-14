from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path, PurePosixPath, PureWindowsPath

from premieresolve.model import Project

_MAX_MEDIA_FILES = 100_000
# macOS and removable-drive system folders that are protected or never hold media.
_SKIPPED_DIRECTORIES = frozenset({
    ".Spotlight-V100", ".Trashes", ".fseventsd", ".DocumentRevisions-V100", ".TemporaryItems",
})


def relink_missing_media(project: Project, media_folder: str | Path) -> tuple[Project, tuple[str, ...]]:
    """Find missing media by exact filename, without modifying original projects or media."""
    folder = Path(media_folder).expanduser()
    if not folder.is_dir():
        raise ValueError(f"Media folder does not exist: {folder}")
    index: dict[str, list[Path]] = {}
    count = 0
    unreadable = 0

    def record_error(error: OSError) -> None:
        nonlocal unreadable
        unreadable += 1

    for directory, dirnames, filenames in os.walk(folder, onerror=record_error, followlinks=False):
        dirnames[:] = [name for name in dirnames if name not in _SKIPPED_DIRECTORIES]
        for filename in filenames:
            path = Path(directory) / filename
            try:
                if not path.is_file():
                    continue
            except OSError:
                unreadable += 1
                continue
            count += 1
            if count > _MAX_MEDIA_FILES:
                raise ValueError(f"Media folder contains more than {_MAX_MEDIA_FILES} files")
            index.setdefault(filename, []).append(path)
    warnings: list[str] = []
    if unreadable:
        warnings.append(
            f"{unreadable} folder(s) or file(s) in the media folder could not be read and were "
            "skipped; media stored only there cannot be relinked."
        )
    assets = []
    for asset in project.assets:
        if asset.path and Path(asset.path).is_absolute() and Path(asset.path).is_file():
            assets.append(asset)
            continue
        filename = (
            PureWindowsPath(asset.path).name
            if asset.path and "\\" in asset.path
            else Path(asset.path).name if asset.path else Path(asset.name).name
        )
        matches = index.get(filename, [])
        match = matches[0] if len(matches) == 1 else None
        method = "filename"
        if len(matches) > 1 and asset.path:
            source_parts = (
                PureWindowsPath(asset.path).parts
                if "\\" in asset.path
                else PurePosixPath(asset.path).parts
            )
            scores = [
                _matching_suffix_length(source_parts, path.relative_to(folder).parts)
                for path in matches
            ]
            best = max(scores)
            if best >= 2 and scores.count(best) == 1:
                match = matches[scores.index(best)]
                method = "folder and filename"
        if match is not None:
            new_path = str(match.resolve())
            assets.append(replace(asset, path=new_path))
            warnings.append(
                f"Media {asset.name!r}: matched by {method} to {new_path!r}; "
                "verify the source identity before editing."
            )
        else:
            assets.append(asset)
            if len(matches) > 1:
                warnings.append(
                    f"Media {asset.name!r}: multiple files named {filename!r}; no relink was made."
                )
            else:
                warnings.append(
                    f"Media {asset.name!r}: no file named {filename!r} was found in the media folder."
                )
    return replace(project, assets=tuple(assets)), tuple(warnings)


def _matching_suffix_length(left: tuple[str, ...], right: tuple[str, ...]) -> int:
    count = 0
    for left_part, right_part in zip(reversed(left), reversed(right)):
        if left_part != right_part:
            break
        count += 1
    return count
