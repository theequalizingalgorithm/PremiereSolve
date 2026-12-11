from __future__ import annotations

from collections import Counter
from pathlib import PurePosixPath, PureWindowsPath

from premieresolve.model import Project


def media_inventory(project: Project) -> dict[str, object]:
    """Summarize source identities and their timeline usage for a private handoff."""
    uses: dict[str, Counter[tuple[str, str, str]]] = {}
    assets_by_id = {asset.id: asset for asset in project.assets}
    asset_bins: dict[str, list[dict[str, str]]] = {}
    for folder in project.bins:
        for asset_id in folder.asset_ids:
            asset_bins.setdefault(asset_id, []).append({"id": folder.id, "name": folder.name})
    referenced_by: dict[str, list[dict[str, object]]] = {}
    for asset in project.assets:
        for reference in asset.audio_source_references:
            if reference.media_id is not None:
                referenced_by.setdefault(reference.media_id, []).append({
                    "source_id": asset.id,
                    "source_name": asset.name,
                    "source_group": reference.source_group,
                    "channel_slot": reference.channel_slot,
                    "native_sample_offset": reference.native_sample_offset,
                })
    for sequence in project.sequences:
        for track in sequence.tracks:
            for clip in track.clips:
                if clip.media_id is not None:
                    uses.setdefault(clip.media_id, Counter())[
                        (sequence.id, sequence.name, track.kind)
                    ] += 1

    filenames: Counter[str] = Counter(
        _filename(asset.path).casefold()
        for asset in project.assets if asset.path and _filename(asset.path)
    )
    assets = []
    for asset in project.assets:
        filename = _filename(asset.path) if asset.path else None
        assets.append({
            "source_id": asset.id,
            "source_name": asset.name,
            "original_path": asset.path,
            "filename": filename,
            "duplicate_filename": bool(filename and filenames[filename.casefold()] > 1),
            "bins": asset_bins.get(asset.id, []),
            "audio_source_references": [
                {
                    "native_media_ref": reference.native_media_ref,
                    "media_id": reference.media_id,
                    "media_name": (
                        assets_by_id[reference.media_id].name
                        if reference.media_id in assets_by_id else None
                    ),
                    "media_path": (
                        assets_by_id[reference.media_id].path
                        if reference.media_id in assets_by_id else None
                    ),
                    "source_group": reference.source_group,
                    "channel_slot": reference.channel_slot,
                    "native_channel_index": reference.native_channel_index,
                    "native_sample_offset": reference.native_sample_offset,
                }
                for reference in asset.audio_source_references
            ],
            "referenced_by": referenced_by.get(asset.id, []),
            "uses": [
                {
                    "sequence_id": sequence_id,
                    "sequence_name": sequence_name,
                    "track_kind": kind,
                    "clip_count": count,
                }
                for (sequence_id, sequence_name, kind), count in uses.get(asset.id, {}).items()
            ],
        })
    return {
        "project_name": project.name,
        "source_format": project.native_format,
        "media_count": len(assets),
        "media": assets,
        "bins": [
            {"id": folder.id, "name": folder.name, "parent_id": folder.parent_id,
             "child_ids": list(folder.bin_ids), "sequence_ids": list(folder.sequence_ids)}
            for folder in project.bins
        ],
        "notice": (
            "This inventory contains private project names and media paths. "
            "A matching name or path alone does not establish media identity."
        ),
    }


def _filename(path: str) -> str:
    if "\\" in path or PureWindowsPath(path).drive:
        return PureWindowsPath(path).name
    return PurePosixPath(path).name
