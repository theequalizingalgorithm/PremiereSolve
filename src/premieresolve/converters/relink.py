from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import unicodedata
from urllib.parse import unquote

from premieresolve.model import Project
from premieresolve.readers.media_size import local_video_size

_MAX_MEDIA_FILES = 100_000
# macOS and removable-drive system folders that are protected or never hold media.
_SKIPPED_DIRECTORIES = frozenset({
    ".Spotlight-V100", ".Trashes", ".fseventsd", ".DocumentRevisions-V100", ".TemporaryItems",
})


def _name_key(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def _search_keys(name: str) -> set[str]:
    keys = {_name_key(name)}
    try:
        decoded = unquote(name, errors="strict")
    except UnicodeDecodeError:
        decoded = name
    if not any(char in decoded for char in "/\\\0"):
        keys.add(_name_key(decoded))
    for key in tuple(keys):
        if "+" in key:
            keys.update((key.replace("+", " "), key.replace("+", "")))
    return keys


def _available(path: str | None) -> bool:
    try:
        return bool(path and Path(path).is_absolute() and Path(path).is_file())
    except (OSError, ValueError):
        return False


def reconcile_video_sizes(project: Project) -> tuple[Project, tuple[str, ...]]:
    assets = []
    warnings = []
    for asset in project.assets:
        size = local_video_size(Path(asset.path)) if asset.path and asset.video_frame_rate else None
        if size and size != (asset.width, asset.height):
            width, height = size
            if asset.width and asset.height and width * asset.height != height * asset.width:
                warnings.append(f"{asset.name!r}: local aspect ratio differs; keeping Resolve framing. Verify the link.")
            else:
                warnings.append(f"{asset.name!r}: using local {width}×{height} dimensions for Motion scaling.")
                asset = replace(asset, width=width, height=height)
        assets.append(asset)
    return replace(project, assets=tuple(assets)), tuple(warnings)


def media_availability(project: Project) -> dict[str, object]:
    uses = {clip.media_id for sequence in project.sequences for track in sequence.tracks
            for clip in track.clips if clip.media_id}
    unavailable = [{"name": asset.name, "path": asset.path, "used_in_timeline": asset.id in uses}
                   for asset in project.assets if not _available(asset.path)]
    unavailable.sort(key=lambda item: not item["used_in_timeline"])
    return {"total": len(project.assets), "found": len(project.assets) - len(unavailable),
            "unavailable": unavailable}


def relink_missing_media(project: Project, media_folder: str | Path, *additional_folders: str | Path) -> tuple[Project, tuple[str, ...]]:
    """Prefer literal filenames over normalized and unambiguous encoding variants."""
    roots: list[Path] = []
    for supplied in (media_folder, *additional_folders):
        folder = Path(supplied).expanduser().resolve()
        if not folder.is_dir():
            raise ValueError(f"Media folder does not exist: {folder}")
        if not any(folder.is_relative_to(root) for root in roots):
            roots = [root for root in roots if not root.is_relative_to(folder)]
            roots.append(folder)
    missing = {}
    linked_names = set()
    for asset in project.assets:
        if not _available(asset.path):
            missing[asset.id] = PureWindowsPath(asset.path or asset.name).name
        else:
            linked_names.add(_name_key(Path(asset.path).name))
    if not missing:
        return project, ()
    wanted: dict[str, set[str]] = {}
    for name in missing.values():
        for key in _search_keys(name):
            wanted.setdefault(key, set()).add(_name_key(name))
    index: dict[str, list[Path]] = {}
    alternatives: dict[str, list[Path]] = {}
    count = 0
    unreadable = 0

    def record_error(error: OSError) -> None:
        nonlocal unreadable
        unreadable += 1

    directories = (entry for root in roots for entry in os.walk(root, onerror=record_error, followlinks=False))
    for directory, dirnames, filenames in directories:
        dirnames[:] = [name for name in dirnames if name not in _SKIPPED_DIRECTORIES]
        for filename in filenames:
            key = _name_key(filename)
            variants = _search_keys(filename)
            keys = variants.intersection(wanted)
            if not keys:
                continue
            path = Path(directory) / filename
            try:
                if not path.is_file():
                    continue
            except OSError:
                unreadable += 1
                continue
            count += 1
            if count > _MAX_MEDIA_FILES:
                raise ValueError(f"Media folders contain more than {_MAX_MEDIA_FILES} matching files")
            index.setdefault(key, []).append(path)
            owners = set().union(*(wanted[variant] for variant in keys))
            if len(owners) == 1 and key not in owners and key not in linked_names:
                owner = owners.pop()
                if owner in variants or key in _search_keys(owner):
                    alternatives.setdefault(owner, []).append(path)
    warnings: list[str] = []
    if unreadable:
        warnings.append(
            f"{unreadable} folder(s) or file(s) in the media folder could not be read and were "
            "skipped; media stored only there cannot be relinked."
        )
    assets = []
    for asset in project.assets:
        if asset.id not in missing:
            assets.append(asset)
            continue
        filename = missing[asset.id]
        candidates = index.get(_name_key(filename), [])
        exact = [path for path in candidates if path.name == filename]
        matches = exact or candidates
        method = "filename" if exact else "case/Unicode-normalized filename"
        fallback = not matches
        if fallback:
            matches = alternatives.get(_name_key(filename), [])
            method = "plus-sign or percent-encoding variant"
        match = matches[0] if len(matches) == 1 else None
        if not fallback and len(matches) > 1 and asset.path:
            source_parts = (
                PureWindowsPath(asset.path).parts
                if "\\" in asset.path
                else PurePosixPath(asset.path).parts
            )
            scores = [
                _matching_suffix_length(source_parts, path.parts)
                for path in matches
            ]
            best = max(scores)
            if best >= 2 and scores.count(best) == 1:
                match = matches[scores.index(best)]
                method = f"folder and {method}"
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
        if _name_key(left_part.rstrip(" ")) != _name_key(right_part.rstrip(" ")):
            break
        count += 1
    return count
