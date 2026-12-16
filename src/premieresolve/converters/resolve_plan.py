"""Plan native Resolve project and timeline dependencies from Premiere identities."""
from dataclasses import asdict, dataclass
from graphlib import CycleError, TopologicalSorter

from premieresolve.model import Project, Sequence
from premieresolve.validation import validate_project


@dataclass(frozen=True, slots=True)
class TimelineDependencies:
    editorial_id: str
    sequence_ids: tuple[str, ...]
    multicam_ids: tuple[str, ...]
    media_ids: tuple[str, ...]
    sync_group_ids: tuple[str, ...]
    bus_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ResolvePlan:
    project: Project
    sequence_order: tuple[str, ...]
    timelines: tuple[TimelineDependencies, ...]

    def inventory(self) -> dict[str, object]:
        sequences = {sequence.id: sequence for sequence in self.project.sequences}
        return {
            "stage": "planning-only",
            "bins": [asdict(folder) for folder in self.project.bins],
            "audio_buses": [asdict(bus) for bus in self.project.audio_buses],
            "media": [{
                "id": asset.id, "name": asset.name, "path": asset.path,
                "proxies": [asdict(proxy) for proxy in asset.proxies],
                "start_seconds": str(asset.start_time) if asset.start_time is not None else None,
                "video_rate": str(asset.video_frame_rate) if asset.video_frame_rate else None,
                "frames": asset.frame_count, "sample_rate": asset.audio_sample_rate,
                "samples": asset.audio_frame_count, "channels": asset.audio_channel_count,
                "audio_references": [asdict(reference) for reference in asset.audio_source_references],
            } for asset in self.project.assets],
            "multicams": [{
                "id": source.id, "sequence_id": source.sequence_id,
                "angles": [asdict(angle) for angle in source.angles],
            } for source in self.project.multicam_sources],
            "sequences": [_sequence_inventory(sequences[key]) for key in self.sequence_order],
            "timeline_dependencies": [asdict(timeline) for timeline in self.timelines],
            "sync_groups": [{"id": group.id, "members": group.member_ids,
                             "offset_seconds": {key: str(value) for key, value in group.offsets}}
                            for group in self.project.sync_groups],
        }


def _sequence_inventory(sequence: Sequence) -> dict[str, object]:
    tracks = []
    for track in sequence.tracks:
        entries = []
        for clip in track.clips:
            entry = {
                "id": clip.id, "name": clip.instance_name, "kind": clip.kind.value,
                "enabled": clip.enabled, "media_id": clip.media_id,
                "nested_id": clip.nested_sequence_id, "multicam_id": clip.multicam_source_id,
                "record_frames": [str(time.in_rate(sequence.frame_rate))
                                  for time in (clip.record_start, clip.record_end)],
                "source_seconds": [str(time.seconds) if time is not None else None
                                   for time in (clip.source_in, clip.source_out)],
                "effects": [effect.native_identifier or effect.name for effect in clip.effects],
            }
            if track.kind == "audio":
                entry.update(gain_db=clip.audio_gain_db, source_channels=clip.selected_audio_channels,
                             sequence_outputs=clip.sequence_output_channels,
                             needs_signal_trace=not bool(clip.media_id and clip.selected_audio_channels))
            elif clip.title_text:
                entry["text"] = clip.title_text
            elif clip.multicam_source_id:
                entry["selected_angle"] = clip.selected_video_angle
            entries.append(entry)
        tracks.append({
            "id": track.id, "name": track.name, "kind": track.kind, "index": track.index,
            "muted": track.muted, "output_bus_id": track.output_bus_id, "clips": entries,
            "transitions": [{"name": transition.name, "identifier": transition.native_identifier,
                             "record_frames": [str(time.in_rate(sequence.frame_rate)) for time in
                                               (transition.record_start, transition.record_end)],
                             "alignment_frames": str(transition.alignment.in_rate(sequence.frame_rate))
                             if transition.alignment else None} for transition in track.transitions],
        })
    return {
        "id": sequence.id, "name": sequence.name, "editorial": sequence.is_editorial,
        "rate": str(sequence.frame_rate), "size": [sequence.width, sequence.height],
        "zero_seconds": str(sequence.zero_point.seconds) if sequence.zero_point else None,
        "markers": [{"name": marker.name, "note": marker.comment, "color": marker.color,
                     "frame": str(marker.time.in_rate(sequence.frame_rate)),
                     "duration_frames": str(marker.duration.in_rate(sequence.frame_rate)) if marker.duration else None}
                    for marker in sequence.markers],
        "tracks": tracks,
    }


def plan_resolve(project: Project) -> ResolvePlan:
    """Order sources before consumers and retain alternative angles and associated audio."""
    if project.native_format != "prproj":
        raise ValueError("Resolve planning requires a Premiere project")
    validation = validate_project(project)
    if validation.errors:
        error = validation.errors[0]
        raise ValueError(f"{error.path}: {error.message}")
    assets = {asset.id: asset for asset in project.assets}
    multicams = {source.id: source for source in project.multicam_sources}
    dependencies = {}
    media = {}
    sources = {}
    groups = {}
    buses = {}
    links = {}
    for group in project.sync_groups:
        for member in group.member_ids:
            links.setdefault(member, set()).add(group.id)
    for sequence in project.sequences:
        key = sequence.id
        clips = [clip for track in sequence.tracks for clip in track.clips]
        children = dict.fromkeys(sequence.nested_sequence_ids)
        media[key] = {clip.media_id for clip in clips if clip.media_id}
        sources[key] = {clip.multicam_source_id for clip in clips if clip.multicam_source_id}
        groups[key] = {group for clip in clips for group in links.get(clip.id, ())}
        buses[key] = {track.output_bus_id for track in sequence.tracks if track.output_bus_id}
        for clip in clips:
            if clip.nested_sequence_id:
                children[clip.nested_sequence_id] = None
        for source_id in sorted(sources[key]):
            source = multicams[source_id]
            if not source.sequence_id:
                raise ValueError(f"Multicam {source_id!r} has no source sequence")
            children[source.sequence_id] = None
            for angle in source.angles:
                media[key].update(asset for asset in (angle.video_asset_id, angle.audio_asset_id) if asset)
                if angle.sync_group_id:
                    groups[key].add(angle.sync_group_id)
        dependencies[key] = tuple(children)
    try:
        order = tuple(TopologicalSorter(dependencies).static_order())
    except CycleError as exc:
        raise ValueError(f"Cyclic Premiere sequence dependencies: {exc.args[1]}") from exc

    timelines = []
    for sequence in project.sequences:
        if not sequence.is_editorial:
            continue
        required = {sequence.id}
        for key in reversed(order):
            if key in required:
                required.update(dependencies[key])
        required_media = {asset for key in required for asset in media[key]}
        pending = list(required_media)
        while pending:
            for reference in assets[pending.pop()].audio_source_references:
                if reference.media_id is None:
                    raise ValueError(f"Unresolved associated audio {reference.native_media_ref!r}")
                if reference.media_id not in required_media:
                    required_media.add(reference.media_id)
                    pending.append(reference.media_id)
        timelines.append(TimelineDependencies(
            sequence.id, tuple(key for key in order if key in required),
            tuple(sorted({source for key in required for source in sources[key]})),
            tuple(sorted(required_media)),
            tuple(sorted({group for key in required for group in groups[key]})),
            tuple(sorted({bus for key in required for bus in buses[key]})),
        ))
    return ResolvePlan(project, order, tuple(timelines))
