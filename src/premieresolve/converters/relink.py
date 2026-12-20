from __future__ import annotations

from dataclasses import replace
import os
import wave
from functools import lru_cache
from pathlib import Path, PurePosixPath, PureWindowsPath
import unicodedata
from urllib.parse import unquote

from premieresolve.model import Project
from premieresolve.readers.media_size import local_video_samples, local_video_size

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


def _media_properties(path):
    if path.suffix.casefold() in ('.wav', '.wave', '.bwf'):
        try:
            with wave.open(str(path), 'rb') as audio:
                return dict(audio_sample_rate=audio.getframerate(), audio_channel_count=audio.getnchannels(),
                            audio_frame_count=audio.getnframes())
        except (wave.Error, OSError, EOFError, ValueError):
            return {}
    size = local_video_size(path)
    properties = dict(width=size[0], height=size[1]) if size else {}
    if path.suffix.casefold() in ('.mov', '.mp4', '.m4v'):
        count = local_video_samples(path)
        if count:
            properties['frame_count'] = count
    return properties


def _evidence(asset, properties):
    score = 0
    for field, actual in properties.items():
        expected = getattr(asset, field)
        if field == 'audio_channel_count' and asset.recording_channel_index is not None:
            expected = len(asset.audio_channel_names) or None
        if expected is not None and expected != actual:
            return -1
        if expected is not None:
            score += 4 if field in ('frame_count', 'audio_frame_count') else 1
    return score


def supplement_media(project: Project, source: Path, folders=()):
    """Use local media as evidence without changing source locators or edit decisions."""
    from premieresolve.converters.resolve_audio import recording_labels

    roots = list(folders)
    references = project
    paths = {asset.path for asset in project.assets if asset.path}
    status = {'mode': 'auto', 'total': len(paths), 'found': 0, 'unavailable': []}
    try:
        parent = source.resolve().parent
        if len(parent.parts) > 2 and parent != Path.home() and not parent.is_mount():
            roots.append(parent)
        if roots:
            references, _ = relink_missing_media(project, *roots, automatic=True, reference_only=True)
    except (OSError, ValueError, RuntimeError):
        status['warning'] = 'Folder search incomplete. Only original media paths were checked.'

    probe = lru_cache(maxsize=4096)(_media_properties)
    matches = []
    for original, candidate in zip(project.assets, references.assets, strict=True):
        if not original.path or not _available(candidate.path):
            continue
        properties = probe(Path(candidate.path))
        score = _evidence(original, properties)
        if score < 0 or (candidate.path != original.path and score < 4):
            continue
        missing = {key: value for key, value in properties.items()
                   if value > 0 and getattr(original, key) is None}
        matches.append(replace(candidate, **missing))
    labeled = recording_labels(replace(project, assets=tuple(matches)))
    updates = {asset.id: asset for asset in labeled.assets}
    assets = tuple(replace(updates[item.id], path=item.path) if item.id in updates else item
                   for item in project.assets)
    status['found'] = len({item.path for item in assets if item.id in updates})
    return replace(project, assets=assets), status


def relink_missing_media(project: Project, media_folder: str | Path, *additional_folders: str | Path,
                         automatic=False, reference_only=False) -> tuple[Project, tuple[str, ...]]:
    """Prefer literal filenames over normalized and unambiguous encoding variants."""
    roots: list[Path] = []
    probe = lru_cache(maxsize=4096)(_media_properties)
    for supplied in (media_folder, *additional_folders):
        folder = Path(supplied).expanduser().resolve()
        if not folder.is_dir():
            raise ValueError(f"Media folder does not exist: {folder}")
        if not any(folder.is_relative_to(root) for root in roots):
            roots = [root for root in roots if not root.is_relative_to(folder)]
            roots.append(folder)
    missing = {}
    linked_names = set()
    linked_paths = set()
    for asset in project.assets:
        if not _available(asset.path):
            missing[asset.id] = PureWindowsPath(asset.path or asset.name).name
        else:
            linked_names.add(_name_key(Path(asset.path).name))
            if project.native_format == 'prproj':
                linked_paths.add(Path(asset.path).resolve())
    if not missing:
        return project, ()
    wanted: dict[str, set[str]] = {}
    for name in missing.values():
        for key in _search_keys(name):
            wanted.setdefault(key, set()).add(_name_key(name))
    if project.native_format == 'prproj':
        for asset in project.assets:
            if asset.id in missing:
                for previous in asset.previous_filenames:
                    wanted.setdefault(_name_key(previous), set()).add(_name_key(missing[asset.id]))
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
        if automatic:
            dirnames[:] = [name for name in dirnames if not name.startswith('.') and not name.endswith('.app')]
        for filename in filenames:
            key = _name_key(filename)
            variants = _search_keys(filename)
            keys = variants.intersection(wanted)
            if not keys:
                continue
            path = Path(directory) / filename
            try:
                if not path.is_file() or (automatic and path.is_symlink()):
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
    claims = {}
    matched_warnings = {}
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
        if project.native_format == 'prproj':
            history = [path for name in asset.previous_filenames for path in index.get(_name_key(name), ())]
            variants = alternatives.get(_name_key(filename), [])
            matches = list(dict.fromkeys(candidates + variants + history))
        if matches and project.native_format == 'prproj':
            matches = [path for path in matches if path.resolve() not in linked_paths]
            if not matches:
                warnings.append(f'Media {asset.name!r}: filename matches already linked to another source; no relink was made.')
                assets.append(asset)
                continue
            ranked = {}
            for path in matches:
                evidence = _evidence(asset, probe(path))
                name_rank = 3 if path in exact else 2 if path in candidates else 1 if path in history else 0
                if evidence < 0 or (name_rank == 1 and evidence < 4):
                    continue
                ranked[path] = (evidence, name_rank)
            if not ranked:
                warnings.append(f'Media {asset.name!r}: source properties conflict with all filename matches; no relink was made.')
                assets.append(asset)
                continue
            best = max(ranked.values())
            matches = [path for path, rank in ranked.items() if rank == best]
            fallback = best[1] < 2
            method = ('plus-sign or percent-encoding variant', 'previous filename',
                      'case/Unicode-normalized filename', 'filename')[best[1]]
            if best[0]:
                method = 'source properties and ' + method
        match = matches[0] if len(matches) == 1 else None
        if not reference_only and not fallback and len(matches) > 1 and asset.path:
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
            if project.native_format == 'prproj' and asset.path:
                claims.setdefault(new_path, {}).setdefault(asset.path, []).append(len(assets))
                matched_warnings[len(assets)] = len(warnings)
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
    for originals in claims.values():
        if len(originals) > 1:
            for placements in originals.values():
                for index in placements:
                    assets[index] = project.assets[index]
                    warnings[matched_warnings[index]] = (
                        f'Media {assets[index].name!r}: multiple original paths claim the same local file; no relink was made.')
    return replace(project, assets=tuple(assets)), tuple(warnings)


def _matching_suffix_length(left: tuple[str, ...], right: tuple[str, ...]) -> int:
    count = 0
    for left_part, right_part in zip(reversed(left), reversed(right)):
        if _name_key(left_part.rstrip(" ")) != _name_key(right_part.rstrip(" ")):
            break
        count += 1
    return count
