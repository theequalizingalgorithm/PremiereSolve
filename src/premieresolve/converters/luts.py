from collections import Counter
from dataclasses import replace
import math
import os
from pathlib import Path
import sys

from premieresolve.converters.relink import _name_key, _SKIPPED_DIRECTORIES
from premieresolve.model import Project


def installed_lut_folders() -> list[Path]:
    if sys.platform == "darwin":
        bases = [Path("/Library/Application Support"), Path.home() / "Library/Application Support"]
    elif sys.platform == "win32":
        bases = [Path(os.environ[key]) for key in ("APPDATA", "PROGRAMDATA", "CommonProgramFiles") if os.environ.get(key)]
    else:
        bases = [Path.home() / ".local/share", Path("/opt/resolve")]
    return [base / suffix for base in bases for suffix in (
        "Adobe/Common/LUTs", "Adobe/LUTs", "Blackmagic Design/DaVinci Resolve/LUT", "LUT",
    )]


def check_cube(path: Path) -> None:
    if path.suffix.lower() != ".cube" or not path.is_file() or path.stat().st_size > 128 * 1024 * 1024:
        raise ValueError("Choose a readable .cube file up to 128 MB")
    size = rows = 0
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            parts = line.partition("#")[0].split()
            if not parts or parts[0] == "TITLE":
                continue
            if parts[0] == "LUT_3D_SIZE" and len(parts) == 2 and not size:
                size = int(parts[1])
                if not 2 <= size <= 129:
                    raise ValueError("Unsupported 3D cube size")
                continue
            if parts[0] in ("DOMAIN_MIN", "DOMAIN_MAX", "LUT_3D_INPUT_RANGE"):
                if len(parts) != (3 if parts[0] == "LUT_3D_INPUT_RANGE" else 4) or not all(
                    math.isfinite(float(value)) for value in parts[1:]
                ):
                    raise ValueError("Invalid cube domain")
                continue
            if not size or len(parts) != 3 or not all(math.isfinite(float(value)) for value in parts):
                raise ValueError("Expected a 3D cube with RGB rows")
            rows += 1
    if not size or rows != size ** 3:
        raise ValueError("Incorrect number of RGB rows")


def grade_items(project: Project):
    for sequence in project.sequences:
        for track in sequence.tracks:
            if track.kind == "video":
                for clip in track.clips:
                    if clip.grade_version or clip.lut_names:
                        yield sequence, track, clip


def link_luts(project: Project, source: Path, folders, overrides: dict[str, str]):
    items = list(grade_items(project))
    if not items:
        return project, []
    counts = Counter(name for _, _, clip in items for name in clip.lut_names if clip.id not in overrides)
    matches = {_name_key(name): set() for name in counts if name not in overrides}
    roots = [source.parent / "LUTs", *folders, *installed_lut_folders()]
    if matches:
        for root in dict.fromkeys([source.parent, *roots]):
            if not root.is_dir():
                continue
            for directory, children, files in os.walk(root):
                if root == source.parent and root not in folders:
                    children.clear()
                else:
                    children[:] = [name for name in children if name not in _SKIPPED_DIRECTORIES]
                for name in files:
                    if name.lower().endswith(".cube") and _name_key(name) in matches:
                        matches[_name_key(name)].add(Path(directory) / name)
    report = []
    links = {}
    checked = {}
    counts.update(clip.id for _, _, clip in items if clip.id in overrides)
    for key, count in counts.items():
        candidates = [Path(overrides[key])] if key in overrides else sorted(matches[_name_key(key)])
        state = "ambiguous" if candidates else "missing"
        if len(candidates) == 1:
            path = candidates[0]
            if path not in checked:
                try:
                    check_cube(path)
                    checked[path] = "linked"
                except (OSError, ValueError):
                    checked[path] = "invalid or unreadable"
            state = checked[path]
            if state == "linked":
                links[key] = str(path.absolute())
        report.append({"name": key, "clips": count, "status": state, "path": links.get(key),
                       "candidates": [str(path) for path in candidates]})

    def bind(clip):
        if clip.id in overrides:
            return replace(clip, lut_paths=(links[clip.id],) if clip.id in links else ())
        if clip.lut_names:
            paths = tuple(links[name] for name in clip.lut_names if name in links)
            return replace(clip, lut_paths=paths if len(paths) == len(clip.lut_names) else ())
        return clip

    sequences = tuple(replace(sequence, tracks=tuple(
        replace(track, clips=tuple(bind(clip) for clip in track.clips)) if track.kind == "video" else track
        for track in sequence.tracks)) for sequence in project.sequences)
    return replace(project, sequences=sequences), sorted(report, key=lambda entry: entry["name"])
