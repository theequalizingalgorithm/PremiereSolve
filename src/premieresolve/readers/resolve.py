from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction
import math
import re
import struct
from pathlib import Path
import zipfile
import xml.etree.ElementTree as ET

from premieresolve.converters.report import SourceOmission
from premieresolve.detect import detect_format
from premieresolve.formats import ProjectFormat, UnsupportedFormatError
from premieresolve.model import (
    AudioSourceReference, Clip, ClipKind, MediaAsset, MulticamAngle, MulticamSource, Project,
    EffectParameter, Keyframe, ProjectBin, Sequence, SyncGroup, Time, Track, Transform, Transition,
)
from premieresolve.readers.resolve_audio import (
    _audio_payload, _field_bytes, decode_selector_address, read_audio_info_channel_count, read_audio_info_frame_count,
    read_audio_info_sample_rate,
    read_audio_pool_path, read_audio_selector_words, read_custom_audio_groups,
    read_keyed_dictionary, read_media_pool_path,
)
from premieresolve.readers.resolve_markers import _decompress, _fields, _library_decoder, read_timeline_markers
from premieresolve.readers.resolve_grades import GradeReader
from premieresolve.readers.resolve_retime import decode_time_map
from premieresolve.versions import read_resolve_version

_MAX_XML_BYTES = 128 * 1024 * 1024
_NAMESPACE = re.compile(rb"(<\/?[\w.-]+)::")


@dataclass(frozen=True, slots=True)
class ResolveReadResult:
    project: Project
    warnings: tuple[str, ...]


def read_resolve_project(path: str | Path) -> ResolveReadResult:
    source = Path(path)
    kind = detect_format(source)
    if kind not in {ProjectFormat.RESOLVE_PROJECT, ProjectFormat.RESOLVE_TIMELINE}:
        raise UnsupportedFormatError("Input is not a Resolve project or timeline")
    warnings = ["Resolve timeline timecode labels are not decoded."]
    grades = GradeReader()
    documents: list[ET.Element] = []
    project_xml: bytes | None = None
    with zipfile.ZipFile(source) as archive:
        for member in archive.infolist():
            if not member.filename.lower().endswith(".xml"):
                continue
            if member.filename == "project.xml" and member.file_size <= _MAX_XML_BYTES:
                project_xml = archive.read(member)
            if member.file_size > _MAX_XML_BYTES:
                raise ValueError(f"Resolve XML member exceeds size limit: {member.filename}")
            try:
                payload = archive.read(member)
                documents.append(ET.fromstring(_NAMESPACE.sub(rb"\1__", payload)))
            except (ET.ParseError, OSError, zipfile.BadZipFile, RuntimeError) as exc:
                raise ValueError(f"Cannot read Resolve XML member {member.filename}: {exc}") from exc

    sequence_records: dict[str, ET.Element] = {}
    names: dict[str, str] = {}
    source_names: dict[str, str] = {}
    source_records: dict[str, ET.Element] = {}
    nested_sequences: dict[str, str] = {}
    multicam_sequences: dict[str, str] = {}
    multicam_records: dict[str, ET.Element] = {}
    track_records: dict[str, list[ET.Element]] = {}
    marker_blobs: dict[str, list[str]] = {}
    multicam_track_angles: dict[str, dict[str, str]] = {}
    folder_records: dict[str, ET.Element] = {}
    sequence_folders: dict[str, str] = {}
    clip_markers_present = False
    for root in documents:
        for folder in root.iter("Sm2MpFolder"):
            folder_id = folder.get("DbId")
            if folder_id:
                if folder_id in folder_records:
                    warnings.append(f"Resolve folder {folder_id!r} is duplicated; first retained.")
                else:
                    folder_records[folder_id] = folder
        for marker_blob in root.iter("Sm2SequenceLockableBlob"):
            owner = marker_blob.findtext("BlobOwner")
            fields = marker_blob.findtext("FieldsBlob")
            if owner and fields:
                marker_blobs.setdefault(owner, []).append(fields)
            else:
                warnings.append("Resolve timeline marker blob has no owner or data.")
        if any((item.text or "").strip() for item in root.iter("MarkersBA")):
            clip_markers_present = True
        for tag in ("Sm2MpVideoClip", "Sm2MpAudioClip"):
            for pool_item in root.iter(tag):
                source_id, source_name = pool_item.get("DbId"), pool_item.findtext("Name")
                if source_id and source_name:
                    previous = source_names.setdefault(source_id, source_name)
                    source_records.setdefault(source_id, pool_item)
                    if previous != source_name:
                        warnings.append(
                            f"Media {source_id!r} has conflicting media-pool names; first retained."
                        )
        for timeline in root.iter("Sm2MpTimelineClip"):
            handle = timeline.find("TimelineSharedHandle/Sm2Timeline")
            if handle is not None and handle.get("DbId"):
                names[handle.get("DbId", "")] = timeline.findtext("Name") or "Timeline"
                if timeline.findtext("MpFolder"):
                    sequence_folders[handle.get("DbId", "")] = timeline.findtext("MpFolder", "")
        for compound in root.iter("Sm2MpCompoundClip"):
            sequence = compound.find("Sequence/Sm2Sequence")
            compound_id = compound.get("DbId")
            sequence_id = None if sequence is None else sequence.get("DbId")
            if compound_id and sequence_id:
                nested_sequences[compound_id] = sequence_id
                names[compound_id] = compound.findtext("Name") or "Compound clip"
                if compound.findtext("MpFolder"):
                    sequence_folders[compound_id] = compound.findtext("MpFolder", "")
        for multicam in root.iter("Sm2MpMulticamClip"):
            sequence = multicam.find("Sequence/Sm2Sequence")
            source_id = multicam.get("DbId")
            sequence_id = None if sequence is None else sequence.get("DbId")
            if source_id and sequence_id:
                multicam_sequences[source_id] = sequence_id
                multicam_records[source_id] = multicam
                names[source_id] = multicam.findtext("Name") or "Multicam"
                if multicam.findtext('MpFolder'):
                    sequence_folders[source_id] = multicam.findtext('MpFolder')
        for record in root.iter("Sm2Sequence"):
            if record.get("DbId"):
                sequence_records[record.get("DbId", "")] = record
        for track in root.iter("Sm2TiTrack"):
            sequence_id = track.findtext("Sequence")
            if sequence_id:
                track_records.setdefault(sequence_id, []).append(track)

    assets: dict[str, MediaAsset] = {
        source_id: MediaAsset(
            id=source_id,
            name=name,
            raw_metadata=ET.tostring(source_records[source_id], encoding="utf-8"),
        )
        for source_id, name in source_names.items()
    }
    pool_audio_paths = 0
    for source_id, record in source_records.items():
        if record.tag != "Sm2MpAudioClip":
            continue
        paths: set[str] = set()
        invalid = False
        for info in record.iter("BtAudioInfo"):
            text = info.findtext("Clip")
            if not text:
                continue
            try:
                paths.add(read_audio_pool_path(text))
            except ValueError as exc:
                warnings.append(
                    f"Media {source_names[source_id]!r}: audio-pool path not decoded: {exc}."
                )
                invalid = True
        if len(paths) > 1:
            warnings.append(
                f"Media {source_names[source_id]!r}: conflicting audio-pool paths; none retained."
            )
        elif paths and not invalid:
            assets[source_id] = replace(assets[source_id], path=next(iter(paths)))
            pool_audio_paths += 1
        rates: set[int] = set()
        counts: set[int] = set()
        for info in record.iter("BtAudioInfo"):
            if info.findtext("TracksBA"):
                try:
                    rates.add(read_audio_info_sample_rate(info.findtext("TracksBA") or ""))
                    counts.add(read_audio_info_channel_count(info.findtext("TracksBA") or ""))
                except ValueError as exc:
                    warnings.append(
                        f"Media {source_names[source_id]!r}: audio sample rate not decoded: {exc}."
                    )
        if len(rates) == 1:
            assets[source_id] = replace(assets[source_id], audio_sample_rate=rates.pop())
        if len(counts) == 1:
            assets[source_id] = replace(assets[source_id], audio_channel_count=counts.pop())
        for info in record.iter("BtAudioInfo"):
            if info.findtext("TracksBA"):
                try:
                    frames = read_audio_info_frame_count(info.findtext("TracksBA") or "")
                except ValueError:
                    continue
                assets[source_id] = replace(assets[source_id], audio_frame_count=frames)
                break
    if pool_audio_paths:
        warnings.append(
            f"Recovered {pool_audio_paths} audio-pool paths; "
            "verify media identity and relinking."
        )
    for source_id, record in source_records.items():
        if record.tag != "Sm2MpVideoClip":
            continue
        for info in record.iter("BtVideoInfo"):
            video = _read_video_info(info)
            if video is None:
                warnings.append(f"Media {source_names[source_id]!r}: video geometry or time not decoded.")
                continue
            width, height, rate, frames = video
            existing = assets[source_id]
            assets[source_id] = replace(
                existing,
                width=existing.width or width,
                height=existing.height or height,
                video_frame_rate=existing.video_frame_rate or rate,
                frame_count=existing.frame_count or frames,
            )
            break
    for source_id, record in source_records.items():
        if record.tag != "Sm2MpVideoClip":
            continue
        # A camera can carry its own embedded audio, described by BtAudioInfo records.
        for info in record.iter("BtAudioInfo"):
            if not info.findtext("TracksBA"):
                continue
            try:
                rate = read_audio_info_sample_rate(info.findtext("TracksBA") or "")
                channels = read_audio_info_channel_count(info.findtext("TracksBA") or "", embedded=True)
                frames = read_audio_info_frame_count(info.findtext("TracksBA") or "")
            except ValueError:
                continue
            existing = assets[source_id]
            assets[source_id] = replace(
                existing,
                audio_sample_rate=existing.audio_sample_rate or rate,
                audio_channel_count=existing.audio_channel_count or channels,
                audio_frame_count=existing.audio_frame_count or frames,
            )
            break
    audio_info_assets: dict[str, str] = {}
    ambiguous_audio_info: set[str] = set()
    for source_id, record in source_records.items():
        for info in record.iter("BtAudioInfo"):
            info_id = info.get("DbId")
            if not info_id:
                continue
            previous = audio_info_assets.get(info_id)
            if previous is not None and previous != source_id:
                ambiguous_audio_info.add(info_id)
            else:
                audio_info_assets[info_id] = source_id
    linked_audio_groups: dict[str, tuple[dict[int, AudioSourceReference], ...]] = {}
    for info_id in ambiguous_audio_info:
        audio_info_assets.pop(info_id, None)
    if ambiguous_audio_info:
        warnings.append("Some Resolve audio-info identifiers have conflicting media owners.")
    for source_id, record in source_records.items():
        if record.tag != "Sm2MpVideoClip" or record.findtext("AudioSource") != "AUDIO_SOURCE_CUSTOM":
            continue
        try:
            groups = read_custom_audio_groups(
                record.findtext("FieldsBlob") or "", audio_info_assets
            )
        except ValueError as exc:
            warnings.append(
                f"Media {source_names[source_id]!r}: custom audio references not decoded: {exc}."
            )
            continue
        linked_audio_groups[source_id] = groups
        references = tuple(reference for group in groups for reference in group.values())
        assets[source_id] = replace(assets[source_id], audio_source_references=references)
        if not references or any(reference.media_id is None for reference in references):
            warnings.append(
                f"Media {source_names[source_id]!r}: some custom audio references "
                "could not be associated with media-pool items."
            )
        warnings.append(
            "Resolve custom audio references contain recording offsets; "
            "channel routing and synchronization are not verified."
        )
    sequences: list[Sequence] = []
    sync_groups = []
    decode_links = None

    def decompress_links(data):
        nonlocal decode_links
        if decode_links is None:
            try:
                import zstandard
            except ImportError:
                decode_links = _library_decoder()
            else:
                decode_links = _decompress
        return decode_links(data)

    if clip_markers_present:
        warnings.append(SourceOmission("Resolve clip markers are not decoded."))
    for sequence_id, record in sequence_records.items():
        if sequence_id not in track_records:
            warnings.append(f"Timeline {sequence_id}: no matching timeline tracks found.")
            continue
        rate = _decode_rate(record.findtext("FrameRate"))
        width, height = _decode_resolution(record.findtext("Resolution"), record.findtext('FieldsBlob'))
        name = names.get(record.findtext("Parent") or "", f"Timeline {sequence_id}")
        origin = _sequence_origin(record.findtext("MediaExtents"), rate)
        if origin is None:
            warnings.append(
                f"Timeline {name!r}: position origin is unknown; exported positions "
                "may contain a large leading gap."
            )
        markers = ()
        blobs = marker_blobs.pop(sequence_id, [])
        if len(blobs) > 1:
            warnings.append(f"Timeline {name!r}: conflicting marker blobs were not decoded.")
        elif blobs:
            try:
                markers, marker_warnings = read_timeline_markers(blobs[0], rate)
            except ValueError as exc:
                warnings.append(f"Timeline {name!r}: markers could not be decoded: {exc}.")
            else:
                warnings.extend(f"Timeline {name!r}: {warning}" for warning in marker_warnings)
                if markers:
                    if origin is None:
                        warnings.append(
                            f"Timeline {name!r}: Resolve markers use timeline-relative positions; "
                            "their alignment with clips is unverified because timeline origin is unknown."
                        )
                    else:
                        warnings.append(
                            f"Timeline {name!r}: marker alignment with the interpreted "
                            "timeline origin is unverified."
                        )
        tracks: list[Track] = []
        link_records = {}
        link_members = {}
        invalid_links = 0
        track_counts = {"video": 0, "audio": 0}
        split_audio_clips = 0
        for track in track_records[sequence_id]:
            track_type = track.findtext("Type")
            if track_type not in {"0", "1"}:
                warnings.append(SourceOmission(f"Timeline {name!r}: unsupported track type {track_type!r}."))
                continue
            track_kind = "video" if track_type == "0" else "audio"
            index = track_counts[track_kind]
            track_counts[track_kind] += 1
            lanes: dict[int, list[Clip]] = {}
            for entry in track.findall("Items/Element"):
                for item in entry:
                    if item.tag == "Sm2TiTransition":
                        continue
                    identity = item.get('DbId')
                    if identity and item.findtext('FieldsBlob') and item.tag in (
                            'Sm2TiAudioClip', 'Sm2TiVideoClip', 'Sm2TiGenerator'):
                        try:
                            peers = _link_peers(item, decompress_links, strict=False)
                        except ValueError:
                            invalid_links += 1
                        else:
                            if peers:
                                link_records[identity] = peers | {identity}
                    generated_kind = None
                    if item.tag == "Sm2TiGenerator":
                        generated_kind = ClipKind.TITLE if item.findtext("PrettyType") == "Rich" else ClipKind.GENERATOR
                    elif item.tag == "Sm2TiVideoClip" and not item.findtext("MediaRef"):
                        generated_kind = {"Adjustment Clip": ClipKind.ADJUSTMENT,
                                          "Fusion Title": ClipKind.TITLE}.get(item.findtext("PrettyType"))
                    if generated_kind is not None:
                        generator = _read_generator(item, rate, generated_kind)
                        if generator is None:
                            warnings.append(SourceOmission(
                                f"Timeline {name!r} {track_kind} track {index + 1}: "
                                "generator item has no valid timing; omitted."
                            ))
                            continue
                        if generated_kind == ClipKind.ADJUSTMENT:
                            generator = _with_motion(generator, item, rate, warnings)
                            generator = grades.read(generator, item)
                        elif generated_kind == ClipKind.TITLE and item.findtext("PrettyType") == "Rich":
                            generator = _with_motion(generator, item, rate, warnings)
                            try:
                                generator = _read_rich_title(generator, item)
                            except (ValueError, struct.error) as exc:
                                warnings.append(SourceOmission(f"{generator.id}: unreadable Rich title: {exc}."))
                        if origin is not None:
                            generator = _shift_to_origin(generator, origin, rate, name, warnings)
                        lanes.setdefault(0, []).append(generator)
                        link_members[identity] = [generator]
                        continue
                    if item.tag not in {"Sm2TiVideoClip", "Sm2TiAudioClip"}:
                        warnings.append(SourceOmission(
                            f"Timeline {name!r} {track_kind} track {index + 1}: "
                            f"unsupported item {item.tag}."
                        ))
                        continue
                    clip = _read_clip(
                        item, rate, assets, warnings, name, nested_sequences, source_names,
                        multicam_sequences, sequence_records,
                    )
                    if clip is None:
                        continue
                    if item.findtext('Name'):
                        clip = replace(clip, instance_name=item.findtext('Name'))
                    if item.tag == "Sm2TiVideoClip":
                        clip = _with_motion(clip, item, rate, warnings)
                        clip = grades.read(clip, item)
                    if _parse_int(item.findtext("Flags"), 0) & 2:
                        clip = replace(clip, enabled=False)
                    routes = None
                    if item.tag == "Sm2TiAudioClip":
                        clip = _with_audio_levels(clip, item, rate, warnings)
                        routes = _read_audio_routes(
                            item, clip, rate, assets, linked_audio_groups, warnings, name,
                        )
                        if routes and len(routes) > 1:
                            split_audio_clips += 1
                    for lane, routed in routes or [(0, clip)]:
                        if origin is not None:
                            routed = _shift_to_origin(routed, origin, rate, name, warnings)
                        lanes.setdefault(lane, []).append(routed)
                        link_members.setdefault(identity, []).append(routed)
            flags = _parse_int(track.findtext("Flags"), 0)
            angle = None
            if sequence_id in multicam_sequences.values() and track.findtext("FieldsBlob"):
                try:
                    raw = track.findtext("FieldsBlob") or ""
                    if len(raw) > _MAX_XML_BYTES * 2:
                        raise ValueError("track metadata exceeds size limit")
                    identifier = read_keyed_dictionary(bytes.fromhex(raw)).get("AngleId")
                    if not isinstance(identifier, str) or not identifier.strip():
                        raise ValueError("angle identifier is missing")
                    angle = identifier
                except ValueError as exc:
                    warnings.append(
                        f"Multicam {name!r} {track_kind} track {index + 1}: "
                        f"angle identifier could not be decoded: {exc}."
                    )
            transitions = _track_transitions(track, track_kind, origin or 0, rate, lanes, warnings,
                                             f"Timeline {name!r} {track_kind} track {index + 1}")
            for lane in sorted(lanes or {0: []}):
                if lane:
                    lane_index = track_counts[track_kind]
                    track_counts[track_kind] += 1
                else:
                    lane_index = index
                tracks.append(
                    Track(
                        id=(track.get("DbId") or f"{sequence_id}:{track_kind}:{index}")
                        + (f":lane{lane}" if lane else ""),
                        kind=track_kind,
                        index=lane_index,
                        name=track.findtext("UserDefinedName") or None,
                        enabled=not bool(flags & 2),
                        clips=tuple(lanes.get(lane, [])),
                        transitions=transitions if not lane else (),
                        multicam_audio_lane=(angle, lane) if angle and track_kind == "audio" else None,
                    )
                )
            if angle and track_kind == "video":
                multicam_track_angles.setdefault(sequence_id, {})[tracks[-1].id] = angle
        for members in sorted(set(link_records.values()), key=min):
            if any(link_records.get(member) != members or not link_members.get(member) for member in members):
                invalid_links += 1
                continue
            clips = [clip for member in sorted(members) for clip in link_members[member]]
            start = min(clip.record_start.seconds for clip in clips)
            sync_groups.append(SyncGroup(
                id=f'{sequence_id}:link:{min(members)}', member_ids=tuple(clip.id for clip in clips),
                offsets=tuple((clip.id, clip.record_start.seconds - start) for clip in clips),
            ))
        if invalid_links:
            warnings.append(SourceOmission(f'Timeline {name!r}: {invalid_links} incomplete or unreadable '
                                           'linked-selection records; no links inferred from timing.'))
        if split_audio_clips:
            warnings.append(
                f"Timeline {name!r}: {split_audio_clips} audio clip(s) carry several recording "
                "channels; each channel is placed on its own track. Stereo pairing and the "
                "left/right relationship of the original clip are approximate; verify in the destination."
            )
        sequences.append(
            Sequence(
                id=sequence_id,
                name=name,
                frame_rate=rate,
                width=width,
                height=height,
                tracks=tuple(tracks),
                markers=markers,
                is_multicam=sequence_id in multicam_sequences.values(),
                is_compound=sequence_id in nested_sequences.values(),
                record_origin=None if origin is None else Time.at_rate(origin, rate),
            )
        )
    if grades.failed:
        warnings.append(SourceOmission(f"Could not decode {grades.failed} active grade records; check LUTs in Resolve."))
    if marker_blobs:
        warnings.append(
            "Resolve timeline markers belonging to unreadable sequences were not decoded."
        )
    if not sequences:
        raise ValueError(
            "No supported Resolve timeline with frame rate, resolution and tracks was found."
        )
    sequences_by_id = {sequence.id: sequence for sequence in sequences}
    for sequence_index, sequence in enumerate(sequences):
        updated_tracks: list[Track] = []
        for track in sequence.tracks:
            updated_clips: list[Clip] = []
            for clip in track.clips:
                if clip.multicam_source_id and clip.raw_native_data:
                    source_id = multicam_sequences.get(clip.multicam_source_id)
                    source_sequence = sequences_by_id.get(source_id or "")
                    if source_sequence is not None and source_sequence.record_origin is not None:
                        item = ET.fromstring(clip.raw_native_data)
                        duration = clip.record_end.frames - clip.record_start.frames
                        source_range = _multicam_source_range(
                            item, sequence.frame_rate, duration, source_sequence.record_origin
                        )
                        if source_range is not None:
                            clip = replace(clip, source_in=source_range[0], source_out=source_range[1])
                            warnings.append(
                                f"Timeline {sequence.name!r}: some multicam source trims "
                                "were interpreted from compact maps and a matching source clock; "
                                "verify them in Premiere."
                            )
                updated_clips.append(clip)
            updated_tracks.append(replace(track, clips=tuple(updated_clips)))
        sequences[sequence_index] = replace(sequence, tracks=tuple(updated_tracks))
    for source_id, record in source_records.items():
        if record.tag != "Sm2MpVideoClip" or assets[source_id].path:
            continue
        try:
            candidates = {read_media_pool_path(text) for info in record.iter("BtVideoInfo")
                          if (text := info.findtext("Clip"))}
        except ValueError:
            continue
        if len(candidates) == 1:
            assets[source_id] = replace(assets[source_id], path=candidates.pop())
    missing_pool_paths = sum(
        not assets[source_id].path for source_id in source_names
    )
    if missing_pool_paths:
        used = {clip.media_id for sequence in sequences for track in sequence.tracks for clip in track.clips}
        for source_id, asset in assets.items():
            if source_id in used and not asset.path:
                warnings.append(f"Media {asset.name!r} retains its media-pool identity but requires relinking.")
        warnings.append(
            f"{missing_pool_paths} media-pool items have no decoded source path; "
            "relink candidates by name require verification, and their usage may be unknown."
        )
    sequence_ids = {sequence.id for sequence in sequences}
    angle_names: dict[str, set[str]] = {}
    for sequence in sequences:
        for track in sequence.tracks:
            for clip in track.clips:
                if clip.multicam_source_id and clip.selected_video_angle:
                    angle_names.setdefault(clip.multicam_source_id, set()).add(clip.selected_video_angle)
    multicams = []
    for source_id, sequence_id in multicam_sequences.items():
        if sequence_id not in sequence_ids:
            warnings.append(f"Multicam {names[source_id]!r}: source sequence was not decoded.")
        source_sequence = next((s for s in sequences if s.id == sequence_id), None)
        angle_assets: dict[str, set[str]] = {}
        angle_tracks: dict[str, int] = {}
        if source_sequence is not None:
            for track in source_sequence.tracks:
                angle = multicam_track_angles.get(sequence_id, {}).get(track.id)
                if angle is None:
                    continue
                angle_tracks[angle] = angle_tracks.get(angle, 0) + 1
                angle_assets.setdefault(angle, set()).update(
                    clip.media_id for clip in track.clips if clip.media_id is not None
                )
        all_angles = angle_names.get(source_id, set()) | set(angle_tracks)
        if any(
            angle_tracks.get(angle) != 1 or len(angle_assets.get(angle, set())) != 1
            for angle in all_angles
        ):
            warnings.append(
                f"Multicam {names[source_id]!r}: some angle-to-media links are missing or ambiguous."
            )
        multicams.append(MulticamSource(
            id=source_id,
            name=names[source_id],
            angles=tuple(
                MulticamAngle(
                    id=angle, name=angle,
                    video_asset_id=next(iter(angle_assets[angle]))
                    if angle_tracks.get(angle) == 1 and len(angle_assets.get(angle, set())) == 1
                    else None,
                )
                for angle in sorted(all_angles)
            ),
            raw_native_data=ET.tostring(multicam_records[source_id], encoding="utf-8"),
            sequence_id=sequence_id if sequence_id in sequence_ids else None,
        ))
    bins = _read_bins(folder_records, source_records, sequences, sequence_records,
                      sequence_folders, warnings)
    return ResolveReadResult(
        Project(
            id="resolve-project",
            name=source.stem,
            assets=tuple(assets.values()),
            sequences=tuple(sequences),
            bins=bins,
            multicam_sources=tuple(multicams),
            sync_groups=tuple(sync_groups),
            native_format=kind.value,
            source_version=read_resolve_version(project_xml),
        ),
        tuple(dict.fromkeys(warnings)),
    )


def _read_bins(
    folders: dict[str, ET.Element], source_records: dict[str, ET.Element],
    sequences: list[Sequence], sequence_records: dict[str, ET.Element],
    sequence_folders: dict[str, str], warnings: list[str],
) -> tuple[ProjectBin, ...]:
    parents: dict[str, str | None] = {}
    for folder_id, record in folders.items():
        parent = record.findtext("MpFolder") or None
        if parent is not None and parent not in folders:
            warnings.append(f"Resolve folder {folder_id!r} has an unknown parent; treated as root.")
            parent = None
        parents[folder_id] = parent
    processed: set[str] = set()
    for folder_id in folders:
        seen: set[str] = set()
        current: str | None = folder_id
        while current is not None and current not in processed:
            if current in seen:
                warnings.append(f"Resolve folder {current!r} has a cyclic parent; treated as root.")
                parents[current] = None
                break
            seen.add(current)
            current = parents[current]
        processed.update(seen)
    asset_ids: dict[str, list[str]] = {folder: [] for folder in folders}
    for source_id, record in source_records.items():
        folder = record.findtext("MpFolder")
        if folder in asset_ids:
            asset_ids[folder].append(source_id)
        elif folder:
            warnings.append(f"Media {source_id!r} references an unknown Resolve folder.")
    sequence_ids: dict[str, list[str]] = {folder: [] for folder in folders}
    for sequence in sequences:
        record = sequence_records[sequence.id]
        folder = sequence_folders.get(record.findtext("Parent") or "")
        if folder in sequence_ids:
            sequence_ids[folder].append(sequence.id)
        elif folder:
            warnings.append(f"Timeline {sequence.name!r} references an unknown Resolve folder.")
    children: dict[str, list[str]] = {folder: [] for folder in folders}
    for folder, parent in parents.items():
        if parent is not None:
            children[parent].append(folder)
    return tuple(
        ProjectBin(
            id=folder_id, name=record.findtext("Name") or folder_id,
            parent_id=parents[folder_id], asset_ids=tuple(asset_ids[folder_id]),
            sequence_ids=tuple(sequence_ids[folder_id]),
            bin_ids=tuple(children[folder_id]),
        )
        for folder_id, record in folders.items()
    )


def _link_peers(item, decompress=_decompress, *, strict=True):
    payload = _field_bytes(_audio_payload(item.findtext('FieldsBlob'), decompress=decompress), 1)
    if item.tag != 'Sm2TiGenerator':
        if not strict and not any((number, wire) == (1, 2) for number, wire, _ in _fields(payload)):
            return frozenset()
        payload = _field_bytes(payload, 1)
    records = [value for number, wire, value in _fields(payload) if (number, wire) == (1, 2)]
    peers = read_keyed_dictionary(records[0]) if records else {}
    if (len(records) > 1 or not all(isinstance(peer, str) and peer for peer in peers.values())
            or len(set(peers.values())) != len(peers) or item.get('DbId') in peers.values()
            or set(peers) != {str(index) for index in range(len(peers))}):
        raise ValueError('Invalid Resolve linked selection')
    return frozenset(peers.values())


def _read_multicam_angle(text: str | None) -> str:
    if not text or len(text) > 32 * 1024 * 1024:
        raise ValueError("angle metadata is missing or exceeds the size limit")
    try:
        data = bytes.fromhex(text)
    except ValueError as exc:
        raise ValueError("angle metadata is not hexadecimal") from exc
    if len(data) < 9:
        raise ValueError("angle metadata is truncated")
    version, length = struct.unpack_from(">II", data)
    if version != 2 or length != len(data) - 8:
        raise ValueError("unsupported angle metadata envelope")
    if data[8] == 0x80:
        payload = data[9:]
    elif data[8] == 0x81:
        payload = _decompress(data[9:])
    else:
        raise ValueError("unsupported angle metadata compression")
    outer = [value for number, wire, value in _fields(payload) if (number, wire) == (1, 2)]
    if len(outer) != 1 or not isinstance(outer[0], bytes):
        raise ValueError("unsupported angle metadata structure")
    names = [value for number, wire, value in _fields(outer[0]) if (number, wire) == (3, 2)]
    if len(names) != 1 or not isinstance(names[0], bytes):
        raise ValueError("selected angle name is missing or ambiguous")
    try:
        name = names[0].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("selected angle name is not UTF-8") from exc
    if not name.strip():
        raise ValueError("selected angle name is empty")
    return name


def _motion_values(data: bytes, origin: Fraction, rate: Fraction, *, limit=100) -> EffectParameter:
    curved = set()
    if len(data) == 11 and data[:3] == b"\x0a\x09\x11":
        values = [(0, struct.unpack_from("<d", data, 3)[0])]
    else:
        if len(data) < 20 or int.from_bytes(data[:4], "big", signed=True) != 4 - len(data):
            raise ValueError("unknown motion data")
        values = []
        offset = 4
        while offset < len(data):
            frame, mode, value = struct.unpack_from("<iId", data, offset)
            if mode not in (0x000c0000, 0x000d0000) or (values and frame <= values[-1][0]):
                raise ValueError("unsupported motion keys")
            if mode == 0x000d0000:
                curved.add(frame)
            offset += 64 if mode == 0x000d0000 else 16
            if offset > len(data):
                raise ValueError("truncated motion keys")
            values.append((frame, value))
    if any(not math.isfinite(value) or abs(value) > limit for _, value in values):
        raise ValueError("invalid motion value")
    keys = tuple(Keyframe(Time.at_rate(frame - origin, rate), value,
                          'resolve:curved' if frame in curved else 'linear')
                 for frame, value in values) if len(values) > 1 else ()
    return EffectParameter("", values[0][1], keys)


def _effect_blocks(text: str):
    data = bytes.fromhex(text)
    if len(data) < 9 or struct.unpack_from(">II", data) != (2, len(data) - 8) or data[8] not in (128, 129):
        raise ValueError("unknown effect envelope")
    payload = _decompress(data[9:]) if data[8] == 129 else data[9:]
    for number, wire, block in _fields(payload):
        if (number, wire) != (1, 2):
            raise ValueError("unknown effect block")
        yield _fields(block)


def _dissolve_progress(text, duration, rate, kind, slot):
    block, = _effect_blocks(text)
    slots = [raw for number, wire, raw in block if (number, wire) == (9, 2)]
    if (block[:2] != [(1, 0, kind), (7, 0, 2)] or len(slots) != 5
            or [index for index, raw in enumerate(slots) if raw] != [slot]):
        raise ValueError('custom dissolve controls')
    identifier, curve = _fields(slots[slot])
    if identifier != (1, 0, 139) or curve[:2] != (10, 2) or len(curve[2]) != 36:
        raise ValueError('unsupported progress curve')
    keys = _motion_values(curve[2], 0, rate, limit=1).keyframes
    if tuple(key.time.in_rate(rate) for key in keys) != (0, duration):
        raise ValueError('progress keys do not match transition span')
    return tuple(key.value for key in keys)


def _track_transitions(track, kind, origin, rate, lanes, warnings, location):
    items = track.findall('Items/Element/*')
    result = []
    audio = {'Cross Fade 0DB': 'Constant Gain', 'Cross Fade +3DB': 'Constant Power',
             'Cross Fade -3DB': 'Exponential Fade'}
    video = {'Cross Dissolve': ('Cross Dissolve', 18, 4), 'Dip To Color Dissolve': ('Dip to Black', 22, 3)}
    for index, item in enumerate(items):
        if item.tag != 'Sm2TiTransition':
            continue
        preset = item.findtext('PrettyType')
        try:
            if (item.findtext('Position') != '2' or not 0 < index < len(items) - 1
                    or set(lanes) != {0} or _parse_int(item.findtext('Flags'), 0) & 2):
                raise ValueError('requires two active sides on one lane')
            start = _parse_frame_position(item.findtext('Start')) - origin
            duration = _parse_frame_position(item.findtext('Duration'))
            previous, following = items[index - 1], items[index + 1]
            cut = _parse_frame_position(following.findtext('Start')) - origin
            if (not start <= cut <= start + duration or start < 0
                    or _parse_frame_position(previous.findtext('Start')) +
                    _parse_frame_position(previous.findtext('Duration')) != origin + cut
                    or sum(clip.record_end.in_rate(rate) == cut for clip in lanes[0]) != 1
                    or sum(clip.record_start.in_rate(rate) == cut for clip in lanes[0]) != 1):
                raise ValueError('no unique adjacent clip pair')
            if kind == 'video' and preset in video:
                name, effect, slot = video[preset]
                progress = _dissolve_progress(item.findtext('EffectFiltersBA') or '', duration, rate, effect, slot)
            elif kind == 'audio' and preset in audio and not item.findtext('EffectFiltersBA'):
                name, progress = audio[preset], (0.0, 1.0)
            else:
                raise ValueError('unsupported preset or controls')
            result.append(Transition(name, Time.at_rate(start, rate), Time.at_rate(start + duration, rate),
                                     native_identifier=preset, alignment=Time.at_rate(cut - start, rate),
                                     progress=progress))
        except (ValueError, struct.error) as exc:
            warnings.append(SourceOmission(f'{location}: {preset} transition omitted: {exc}.'))
    return tuple(result)


def _with_audio_levels(clip: Clip, item: ET.Element, rate: Fraction, warnings: list[str]) -> Clip:
    text = item.findtext("EffectFiltersBA")
    if not text:
        return clip
    values = {}
    keys = ()
    try:
        for fields in _effect_blocks(text):
            if (1, 0, 124) not in fields:
                warnings.append(SourceOmission("Unsupported Resolve audio filters were not transferred."))
                continue
            for field, kind, raw in fields:
                if (field, kind) != (9, 2) or not raw:
                    continue
                parts = _fields(raw)
                if not parts or parts[0][:2] != (1, 0):
                    raise ValueError("invalid audio parameter")
                identifier = parts[0][2]
                if identifier == 95 and len(parts) == 2 and parts[1][:2] == (10, 2):
                    data = parts[1][2]
                    if (95 in values or not 36 <= len(data) <= 1600004 or (len(data) - 4) % 16
                            or int.from_bytes(data[:4], 'big', signed=True) != 4 - len(data)):
                        raise ValueError('invalid volume envelope')
                    points = []
                    for frame, mode, level in struct.iter_unpack('<iId', data[4:]):
                        if (mode != 0xc0000 or not -150 <= level <= 60
                                or (points and frame <= points[-1].time.in_rate(rate))):
                            raise ValueError('unsupported volume key')
                        points.append(Keyframe(Time.at_rate(frame, rate), level))
                    keys = tuple(points)
                    values[95] = 0.0
                    continue
                if identifier in (99, 100):
                    warnings.append(SourceOmission("Custom audio fade curves approximated with linear levels."))
                    continue
                if identifier not in (95, 97, 98) or len(parts) != 2 or parts[1][:2] != (3, 2):
                    warnings.append(SourceOmission("Unsupported Resolve audio automation was not transferred."))
                    continue
                encoded = parts[1][2]
                if len(encoded) != 11 or encoded[:3] != b"\x0a\x09\x11":
                    raise ValueError("invalid audio level")
                value = struct.unpack_from("<d", encoded, 3)[0]
                if not math.isfinite(value) or identifier in values:
                    raise ValueError("invalid or duplicate audio parameter")
                values[identifier] = value
        gain = values.get(95, 0.0)
        if not -150 <= gain <= 60:
            raise ValueError("invalid clip gain")
        duration = clip.record_end.in_rate(rate) - clip.record_start.in_rate(rate)
        incoming, outgoing = (Fraction(values.get(key, 0)) for key in (97, 98))
        if min(incoming, outgoing) < 0 or incoming + outgoing > duration:
            warnings.append(SourceOmission(f"{clip.id}: invalid or overlapping fades not transferred."))
            return replace(clip, audio_gain_db=gain, audio_level_keys=keys)
        return replace(clip, audio_gain_db=gain, audio_level_keys=keys,
                       fade_in=Time.at_rate(incoming, rate) if incoming else None,
                       fade_out=Time.at_rate(outgoing, rate) if outgoing else None)
    except (ValueError, struct.error) as exc:
        warnings.append(SourceOmission(f"{clip.id}: could not map Resolve audio levels: {exc}."))
        return clip


def _with_motion(clip: Clip, item: ET.Element, rate: Fraction, warnings: list[str]) -> Clip:
    text = item.findtext("EffectFiltersBA")
    if not text:
        return clip
    try:
        origin = _parse_frame_position(item.findtext("In") or "0")
        params = {}
        for fields in _effect_blocks(text):
            if clip.kind == ClipKind.TITLE and (1, 0, 48) in fields:
                continue
            if (1, 0, 4) not in fields:
                warnings.append(SourceOmission(f"{clip.id}: non-motion filter not transferred."))
                continue
            for field, kind, raw in fields:
                if (field, kind) != (9, 2) or not raw:
                    continue
                identifier = None
                try:
                    parts = _fields(raw)
                    if not parts or parts[0][:2] != (1, 0):
                        raise ValueError('missing parameter ID')
                    identifier = parts[0][2]
                    if identifier not in (40, 41, 42, 43, 47):
                        continue
                    if len(parts) != 2 or parts[1][:2] not in ((3, 2), (10, 2)):
                        raise ValueError('unknown motion parameter')
                    if identifier in params:
                        raise ValueError('multiple controls for the same axis')
                    axis_data = _motion_values(parts[1][2], origin, rate, limit=32767 if identifier == 47 else 100)
                    if any(key.interpolation != 'linear' for key in axis_data.keyframes):
                        warnings.append(SourceOmission(f'{clip.id}: Resolve motion {identifier} easing linearized.'))
                    params[identifier] = axis_data
                except (ValueError, struct.error) as exc:
                    warnings.append(SourceOmission(f'{clip.id}: could not map Resolve motion {identifier}: {exc}.'))
        if not params:
            return clip
        def axis(identifier, name, default):
            return replace(params[identifier], name=name) if identifier in params else EffectParameter(name, default)
        if set(params) == {47}:
            return replace(clip, transform=Transform(rotation=(axis(47, 'Resolve Rotation', 0),)))
        return replace(clip, transform=Transform(
            position=(axis(40, "Resolve X", 0), axis(41, "Resolve Y", 0)),
            scale=(axis(42, "Resolve Zoom X", 1), axis(43, "Resolve Zoom Y", 1)),
            rotation=(axis(47, 'Resolve Rotation', 0),) if 47 in params else (),
        ))
    except (ValueError, struct.error) as exc:
        warnings.append(SourceOmission(f"{clip.id}: could not map Resolve motion: {exc}."))
        return clip


def _rich_string(data: bytes) -> tuple[str, float | None]:
    if len(data) < 12 or data[4:8] != b"\x0b\xb1\x00\x00" or int.from_bytes(data[:4], "little") != len(data):
        raise ValueError("unknown text format")
    offset = data.index(b"\x38\x04\x00", 12, 80) + 3
    lines = []
    while True:
        block_size, size = struct.unpack_from("<II", data, offset)
        end = offset + 4 + size
        if size < 4 or size % 2 or block_size != size + 10 or end + 6 > len(data):
            raise ValueError("invalid text length")
        lines.append(data[offset + 8:end].decode("utf-16-le"))
        offset = end + 6
        if data[offset:offset + 4] == b"K\x00\x00\x00":
            break
    text = "\r".join(lines)
    if not text.strip() or any(char in "\ufffe\uffff" or (ord(char) < 32 and char not in "\r\n\t") for char in text):
        raise ValueError("empty or invalid title")
    font_size = None
    if offset + 8 <= len(data):
        position = offset + 4 + struct.unpack_from("<I", data, offset + 4)[0]
        if offset + 8 <= position <= len(data) - 4:
            value, = struct.unpack_from("<f", data, position)
            if 1 <= value <= 2000:
                font_size = value
    return text, font_size


def _read_rich_title(clip: Clip, item: ET.Element) -> Clip:
    center = clip.title_center
    text = None
    size = None
    for fields in _effect_blocks(item.findtext("EffectFiltersBA") or ""):
        if (1, 0, 48) not in fields:
            continue
        for number, wire, raw in fields:
            if (number, wire) != (9, 2) or not raw:
                continue
            parts = _fields(raw)
            if not parts or parts[0][:2] != (1, 0) or parts[0][2] not in (15, 17):
                continue
            current = next((value for tag, kind, value in parts if (tag, kind) == (3, 2)), None)
            if not current:
                continue
            if parts[0][2] == 17:
                if len(current) == 20 and current.startswith(b"\x0a\x12\x3a\x10"):
                    horizontal, vertical = struct.unpack_from(">dd", current, 4)
                    if math.isfinite(horizontal) and math.isfinite(vertical):
                        center = horizontal, 1 - vertical
                continue
            for tag, kind in ((1, 2), (8, 2)):
                nested = _fields(current)
                if len(nested) != 1 or nested[0][:2] != (tag, kind):
                    raise ValueError("unsupported rich text envelope")
                current = nested[0][2]
            text, size = _rich_string(current)
    if text is None:
        raise ValueError("missing active text")
    return replace(clip, title_text=text, title_center=center, title_size=size)


def _read_generator(item: ET.Element, rate: Fraction, kind: ClipKind) -> Clip | None:
    """Keep native data and timing even when a generator cannot be translated."""
    try:
        start = _parse_frame_position(item.findtext("Start") or "0")
        duration = _parse_frame_position(item.findtext("Duration"))
    except ValueError:
        return None
    if duration <= 0:
        return None
    return Clip(
        id=item.get("DbId") or f"generator:{start}:{duration}",
        instance_name=item.findtext('Name'),
        media_id=None,
        record_start=Time.at_rate(start, rate),
        record_end=Time.at_rate(start + duration, rate),
        kind=kind,
        enabled=not bool(_parse_int(item.findtext("Flags"), 0) & 2),
        raw_native_data=ET.tostring(item, encoding="utf-8"),
    )


def _shift_to_origin(
    clip: Clip, origin: int, rate: Fraction, sequence_name: str, warnings: list[str],
) -> Clip:
    clip = replace(
        clip,
        record_start=Time.at_rate(clip.record_start.frames - origin, rate),
        record_end=Time.at_rate(clip.record_end.frames - origin, rate),
    )
    if clip.record_start.frames < 0:
        warnings.append(
            f"Timeline {sequence_name!r}: a clip starts before the interpreted "
            "timeline origin; verify the source project."
        )
    return clip


def _read_audio_routes(
    item: ET.Element,
    base: Clip,
    rate: Fraction,
    assets: dict[str, MediaAsset],
    linked_audio_groups: dict[str, tuple[dict[int, AudioSourceReference], ...]],
    warnings: list[str],
    sequence_name: str,
) -> list[tuple[int, Clip]] | None:
    """Split a camera-audio clip into one clip per routed recording channel.

    Each selector word names a physical channel of a recording, and each word becomes
    its own lane (native track position) so clips from different recordings never
    overlap. Returns None when the clip keeps its camera audio instead.
    """
    groups = linked_audio_groups.get(base.media_id or "")
    raw = item.findtext("VirtualAudioTrackBA")
    asset = assets.get(base.media_id or "")
    if groups is None and raw and asset and asset.audio_channel_count == 2:
        try:
            addresses = [decode_selector_address(word) for word in read_audio_selector_words(raw)]
            if len(addresses) > 2 or any(linked or group != 0 or local > 1
                                         for linked, group, local in addresses):
                raise ValueError('not a direct stereo stream selector')
        except ValueError as exc:
            warnings.append(SourceOmission(f'{sequence_name!r}, {asset.name!r}: stereo selector not mapped: {exc}.'))
            return None
        channels = tuple(local for _, _, local in addresses)
        if channels == (0, 1):
            return None
        return [(0, replace(base, selected_audio_channels=channels))]
    if groups is None and asset and (asset.audio_channel_count or 0) > 2:
        try:
            words = read_audio_selector_words(raw or "")
            if len(words) != 1:
                raise ValueError("expected a single mono source group")
            linked, group, local = decode_selector_address(words[0])
            if linked or local != 0 or group >= asset.audio_channel_count:
                raise ValueError("selector is not a discrete source group")
        except ValueError as exc:
            warnings.append(f"{sequence_name!r}, {asset.name!r}: unresolved audio selector: {exc}.")
            return None
        return [(0, replace(base, selected_audio_channels=(group,)))]
    if groups is None or not raw or base.source_in is None:
        return None
    label = item.findtext("Name") or base.id
    try:
        addresses = [decode_selector_address(word) for word in read_audio_selector_words(raw)]
    except ValueError as exc:
        warnings.append(
            f"Timeline {sequence_name!r}, clip {label!r}: audio channel selector not decoded: {exc}; "
            "camera audio retained."
        )
        return None
    if not all(linked for linked, _, _ in addresses):
        warnings.append(
            f"Timeline {sequence_name!r}, clip {label!r}: multicam audio selection is not decoded; "
            "camera audio retained."
        )
        return None
    routes: list[tuple[int, Clip]] = []
    unresolved = []
    for lane, (_, group, local) in enumerate(addresses):
        reference = groups[group].get(local) if group < len(groups) else None
        recording = assets.get(reference.media_id) if reference and reference.media_id else None
        if (recording is None or not recording.audio_sample_rate or
                (recording.audio_channel_count and (reference.native_channel_index or 0) >= recording.audio_channel_count)):
            unresolved.append(f'{group}:{local}')
            continue
        offset = Fraction(reference.native_sample_offset or 0, recording.audio_sample_rate) * rate
        source_in = base.source_in.in_rate(rate) + offset
        record_start = base.record_start.frames
        if source_in < 0:
            # Native sample offsets that precede the recording are placed as a later start.
            record_start -= source_in
            source_in = Fraction(0)
        duration = base.record_end.frames - record_start
        if duration <= 0:
            warnings.append(
                f"Timeline {sequence_name!r}, clip {label!r}: audio channel {group}:{local} "
                "starts after its clip ends; route omitted."
            )
            continue
        routes.append((lane, replace(
            base, id=f"{base.id}:{lane}",
            media_id=reference.media_id,
            instance_name=None if asset and base.instance_name == asset.name else base.instance_name,
            audio_level_keys=tuple(replace(key, time=Time.at_rate(key.time.in_rate(rate) + offset, rate))
                                   for key in base.audio_level_keys),
            record_start=Time.at_rate(record_start, rate),
            record_end=Time.at_rate(record_start + duration, rate),
            source_in=Time.at_rate(source_in, rate),
            source_out=Time.at_rate(source_in + duration, rate),
            selected_audio_channels=(reference.native_channel_index or 0,),
        )))
    if unresolved:
        action = 'unresolved lanes omitted' if routes else 'camera audio retained'
        warnings.append(SourceOmission(
            f"Timeline {sequence_name!r}, clip {label!r}: cannot verify recording, channel or sample rate "
            f"for {', '.join(unresolved)}; {action}."
        ))
    return routes


def _curve_range(item, duration, clock, extent):
    if _parse_frame_position(item.findtext('In') or '0') != 0:
        raise ValueError('Nonzero time-map origin')
    points = decode_time_map(bytes.fromhex(item.findtext('MediaTimemapBA')), duration, clock, extent)
    positions = [position for _, position in points]
    shift = 1 / clock if len(points) == 2 and positions[0] > positions[1] else 0
    return points, (Time(min(positions) + shift), Time(max(positions) + shift))


def _read_clip(
    item: ET.Element,
    rate: Fraction,
    assets: dict[str, MediaAsset],
    warnings: list[str],
    sequence_name: str,
    nested_sequences: dict[str, str],
    source_names: dict[str, str],
    multicam_sequences: dict[str, str],
    sequence_records=None,
) -> Clip | None:
    clip_id = item.get("DbId") or ""
    media_id = item.findtext("MediaRef") or ""
    existing = assets.get(media_id)
    media_path = item.findtext("MediaFilePath") or (existing.path if existing else "") or ""
    start_text = item.findtext("Start")
    if start_text is None or not start_text.strip():
        warnings.append(SourceOmission(
            f"Timeline {sequence_name!r}: skipped clip "
            f"{item.findtext('Name') or clip_id!r} with a missing start position."
        ))
        return None
    duration_text = item.findtext("Duration")
    try:
        start = _parse_frame_position(start_text)
        duration = _parse_frame_position(duration_text)
    except ValueError as exc:
        warnings.append(SourceOmission(
            f"Timeline {sequence_name!r}: skipped clip "
            f"{item.findtext('Name') or clip_id!r} with invalid start or duration: {exc}."
        ))
        return None
    if not clip_id or not media_id or duration <= 0:
        warnings.append(SourceOmission(
            f"Timeline {sequence_name!r}: skipped a clip with incomplete source or timing at frame {start}."
        ))
        return None
    trim_value = item.findtext("In")
    if media_id in multicam_sequences:
        angle = None
        audio_lane = None
        try:
            selection = _read_multicam_angle(item.findtext("FieldsBlob"))
            if item.tag == "Sm2TiVideoClip":
                angle = selection
            else:
                words = read_audio_selector_words(item.findtext("VirtualAudioTrackBA") or "")
                if len(words) != 1:
                    raise ValueError("expected one audio selector")
                linked, group, local = decode_selector_address(words[0])
                if linked or group != 0:
                    raise ValueError("unsupported multicam audio group")
                audio_lane = (selection, local)
        except ValueError as exc:
            warnings.append(
                f"Timeline {sequence_name!r}, multicam clip "
                f"{item.findtext('Name') or clip_id!r}: angle not decoded or selector unsupported: {exc}."
            )
        warnings.append(
            f"Timeline {sequence_name!r}: multicam clips retain their source and cuts, "
            "but source trims, angle-to-media mapping and audio routing are not verified."
        )
        return Clip(
            id=clip_id,
            media_id=None,
            record_start=Time.at_rate(start, rate),
            record_end=Time.at_rate(start + duration, rate),
            selected_video_angle=angle,
            selected_audio_lane=audio_lane,
            multicam_source_id=media_id,
            kind=ClipKind.MULTICAM,
            raw_native_data=ET.tostring(item, encoding="utf-8"),
        )
    if media_id in nested_sequences:
        source_range = _identity_source_range(item, rate, duration)
        time_map = ()
        time_map_error = None
        if (item.findtext('MediaTimemapBA') or '').startswith('00000001'):
            try:
                child = (sequence_records or {}).get(nested_sequences[media_id])
                clock = _decode_rate(item.findtext('MediaFrameRate'))
                if child is None or _decode_rate(child.findtext('FrameRate')) != clock:
                    raise ValueError('Missing or inconsistent compound clock')
                _, extent = struct.unpack('<dd', bytes.fromhex(child.findtext('MediaExtents', '')))
                if not math.isfinite(extent) or extent <= 0:
                    raise ValueError('Invalid compound duration')
                time_map, source_range = _curve_range(item, duration / rate, clock, Fraction(extent))
            except (ValueError, TypeError, struct.error, OverflowError) as exc:
                time_map_error = str(exc)
                warnings.append(SourceOmission(f'{clip_id}: unreadable compound retime: {exc}.'))
        elif source_range is None:
            if trim_value and trim_value.strip() not in {"", "0"}:
                warnings.append(
                    f"Timeline {sequence_name!r}, clip {item.findtext('Name') or clip_id!r}: "
                    f"source In={trim_value!r} cannot be decoded safely; XML export "
                    "will infer a zero source in-point."
                )
            warnings.append(
                f"Timeline {sequence_name!r}: compound clip {item.findtext('Name') or clip_id!r} "
                "is identified as a nested sequence, but its source trim is not decoded."
            )
        return Clip(
            id=clip_id,
            media_id=None,
            record_start=Time.at_rate(start, rate),
            record_end=Time.at_rate(start + duration, rate),
            source_in=None if source_range is None else source_range[0],
            source_out=None if source_range is None else source_range[1],
            nested_sequence_id=nested_sequences[media_id],
            time_map=time_map, time_map_error=time_map_error,
            kind=ClipKind.NESTED_SEQUENCE,
        )
    if not media_path and existing is None:
        warnings.append(SourceOmission(
            f"Timeline {sequence_name!r}: skipped clip {item.findtext('Name') or clip_id!r} "
            "with an unsupported source or missing media path."
        ))
        return None
    if media_path and not (Path(media_path).is_absolute() or re.match(r"^[A-Za-z]:[\\/]", media_path)):
        warnings.append(
            f"Timeline {sequence_name!r}: media path {media_path!r} is relative and requires relinking."
        )
    video_rate = None
    rate_field = item.findtext("MediaFrameRate")
    if item.tag == "Sm2TiVideoClip" and rate_field:
        try:
            video_rate = _decode_rate(rate_field)
        except ValueError:
            warnings.append(f"Media {media_id!r}: source frame rate is not decoded.")
    asset = MediaAsset(
        id=media_id,
        name=source_names.get(media_id) or item.findtext("Name") or media_id,
        path=media_path or None,
        video_frame_rate=video_rate,
        start_time=_parse_media_start(item.findtext("MediaStartTime")),
    )
    if existing is not None and existing.path and asset.path and existing.path != asset.path:
        warnings.append(f"Media {media_id!r} has conflicting paths; first path retained.")
    if existing is None:
        assets[media_id] = asset
    else:
        if video_rate is not None and existing.video_frame_rate not in (None, video_rate):
            warnings.append(f"Media {media_id!r} has conflicting source frame rates; first retained.")
        assets[media_id] = replace(
            existing,
            path=existing.path or asset.path,
            video_frame_rate=existing.video_frame_rate or video_rate,
            start_time=existing.start_time if existing.start_time is not None else asset.start_time,
        )
    source_range = _identity_source_range(item, rate, duration)
    time_map = ()
    time_map_error = None
    encoded = item.findtext('MediaTimemapBA') or ''
    if source_range is None and encoded.startswith('00000001'):
        try:
            media = assets[media_id]
            clock = _decode_rate(rate_field)
            if media.frame_count and media.video_frame_rate:
                extent = media.frame_count / media.video_frame_rate
            elif media.audio_frame_count and media.audio_sample_rate:
                extent = Fraction(media.audio_frame_count, media.audio_sample_rate)
            else:
                raise ValueError('Missing source duration')
            time_map, source_range = _curve_range(item, duration / rate, clock, extent)
        except (ValueError, TypeError, struct.error, OverflowError) as exc:
            time_map_error = str(exc)
            warnings.append(SourceOmission(f'{clip_id}: unreadable Resolve retime: {exc}.'))
    if source_range is None and item.tag == "Sm2TiAudioClip":
        source_range = _linear_audio_trim(item, rate, duration)
        if source_range:
            warnings.append(SourceOmission(
                f"{clip_id}: mapped retimed audio source start; playback remains at normal speed."
            ))
    if source_range is None and trim_value and trim_value.strip() not in {"", "0"}:
        warnings.append(
            f"Timeline {sequence_name!r}, clip {item.findtext('Name') or clip_id!r}: "
            f"source In={trim_value!r} cannot be decoded safely; export "
            "will infer a zero source in-point."
        )
    return Clip(
        id=clip_id,
        media_id=media_id,
        record_start=Time.at_rate(start, rate),
        record_end=Time.at_rate(start + duration, rate),
        time_map=time_map, time_map_error=time_map_error,
        source_in=None if source_range is None else source_range[0],
        source_out=None if source_range is None else source_range[1],
    )


def _read_video_info(info: ET.Element) -> tuple[int, int, Fraction, int] | None:
    """Return (width, height, frame rate, frame count) from a BtVideoInfo record, or None.

    Use explicit geometry rather than inferring pixel dimensions from storage size.
    """
    try:
        geometry = read_keyed_dictionary(bytes.fromhex(info.findtext("Geometry") or ""))
        time_record = read_keyed_dictionary(bytes.fromhex(info.findtext("Time") or ""))
        resolution = geometry.get("Resolution")
        rate_bytes = time_record.get("FrameRate")
        frames = time_record.get("NumFrames")
        if not isinstance(resolution, bytes):
            return None
        if not (isinstance(rate_bytes, bytes) and isinstance(frames, int)):
            return None
        width, height = _decode_resolution(resolution.hex())
        rate = _decode_rate(rate_bytes[:8].hex())
    except (ValueError, TypeError):
        return None
    if frames <= 0:
        return None
    return width, height, rate, frames


def _decode_rate(value: str | None) -> Fraction:
    try:
        raw = bytes.fromhex(value or "")
        number = struct.unpack("<d", raw[:8])[0]
        if not 1 <= number <= 240:
            raise ValueError("frame rate out of range")
        for nominal in (24, 30, 48, 60, 120):
            fractional = Fraction(nominal * 1000, 1001)
            if abs(number - float(fractional)) < 0.0001:
                return fractional
        return Fraction(str(number)).limit_denominator(100_000)
    except (ValueError, struct.error, OverflowError) as exc:
        raise ValueError("Resolve timeline frame rate is not supported") from exc


def _sequence_origin(value: str | None, rate: Fraction) -> int | None:
    if not value:
        return None
    try:
        start, duration = struct.unpack("<dd", bytes.fromhex(value))
        if not math.isfinite(start) or not math.isfinite(duration) or start < 0 or duration < 0:
            return None
        frames = Fraction.from_float(start) * rate
        nearest = round(frames)
        if abs(frames - nearest) > Fraction(1, 10_000):
            return None
        return nearest
    except (ValueError, struct.error, OverflowError):
        return None


def _decode_resolution(value: str | None, fields_blob: str | None = None) -> tuple[int, int]:
    try:
        raw = bytes.fromhex(value or "")
        if raw == bytes(16) and fields_blob:
            setup = read_keyed_dictionary(bytes.fromhex(fields_blob)).get('SequenceSetup')
            if not isinstance(setup, bytes):
                raise ValueError('missing sequence setup')
            version, _, _, size, timing = struct.unpack_from('>5Q', setup)
            if version != 3 or (timing, size) not in ((5, 92), (6, 100)) or len(setup) < 32 + size:
                raise ValueError('unsupported sequence setup')
            raw = setup[40:56]
        width, height = struct.unpack(">QQ", raw)
        if not (0 < width <= 65536 and 0 < height <= 65536):
            raise ValueError("resolution out of range")
        return width, height
    except (ValueError, struct.error) as exc:
        raise ValueError("Resolve timeline resolution is not supported") from exc


def _parse_int(value: str | None, default: int) -> int:
    try:
        return int(value) if value else default
    except ValueError as exc:
        raise ValueError(f"Invalid Resolve integer value: {value!r}") from exc


def _parse_media_start(value: str | None) -> Fraction | None:
    """Return the media timecode origin in seconds, or None when it is absent or invalid."""
    if value is None or not value.strip():
        return None
    try:
        seconds = Fraction(value.strip())
    except (ValueError, ZeroDivisionError):
        return None
    return seconds if seconds >= 0 else None


def _parse_frame_position(value: str | None) -> Fraction:
    if value is None or not value.strip():
        raise ValueError("missing frame position")
    parts = value.strip().split("|")
    if len(parts) == 1:
        try:
            return Fraction(int(parts[0]))
        except ValueError as exc:
            raise ValueError("invalid integer frame position") from exc
    if len(parts) != 2:
        raise ValueError("invalid fractional frame position")
    try:
        whole = int(parts[0])
        payload = bytes.fromhex(parts[1])
        if len(payload) != 8:
            raise ValueError("invalid fraction length")
        fractional = struct.unpack("<d", payload)[0]
        if not math.isfinite(fractional) or not 0 <= fractional < 1:
            raise ValueError("fraction outside [0, 1)")
        return Fraction(whole) + Fraction.from_float(fractional)
    except (ValueError, struct.error) as exc:
        raise ValueError("invalid fractional frame position") from exc


def _linear_audio_trim(item: ET.Element, rate: Fraction, duration: Fraction) -> tuple[Time, Time] | None:
    try:
        mapping = read_keyed_dictionary(bytes.fromhex(item.findtext("MediaTimemapBA") or ""))
        keys = mapping.get("KeyframesBA")
        if (mapping.get("DbType") != "Sm2TimeMap" or not isinstance(keys, bytes)
                or len(keys) != 23 or not keys.startswith(b"\x80\x0a\x00\x0a\x12\x09") or keys[14] != 17):
            return None
        extent, source = struct.unpack_from("<dxd", keys, 6)
        limit = mapping.get("LastValidYOffset")
        if (not 0 < extent < math.inf or not 0 < source < math.inf
                or extent != mapping.get("XMax") or not isinstance(limit, (int, float))
                or not 0 <= limit - source < 1 / rate):
            return None
        start = _parse_frame_position(item.findtext("In") or "0") / rate
        length = duration / rate
        offset = start * Fraction(source) / Fraction(extent)
        if start < 0 or start + length > extent or offset + length > source:
            return None
        return Time(offset), Time(offset + length)
    except (ValueError, struct.error, OverflowError):
        return None


def _identity_source_range(
    item: ET.Element, timeline_rate: Fraction, duration: Fraction
) -> tuple[Time, Time] | None:
    start_clock = item.findtext("MediaStartTime")
    in_element = item.find("In")
    encoded_map = item.findtext("MediaTimemapBA")
    # MediaStartTime is the media's timecode origin. The source In is measured
    # from the start of the file, as the validated V8 output confirms.
    if start_clock is None or in_element is None or not encoded_map:
        return None
    try:
        if not math.isfinite(float(start_clock)):
            return None
    except ValueError:
        return None
    try:
        payload = bytes.fromhex(encoded_map)
        if not payload or payload[0] != 2 or len(payload) not in {9, 41}:
            return None
        values = struct.unpack(">" + "d" * ((len(payload) - 1) // 8), payload[1:])
        if not all(math.isfinite(value) for value in values) or values[0] < 0:
            return None
        source_rate = _decode_rate(item.findtext("MediaFrameRate"))
        if len(values) == 5:
            # A 1x map repeats the media length. Resolve may store the start entry up to one
            # source frame earlier (a constant sub-frame offset); anything larger is a retime.
            sub_frame = 0 <= values[0] - values[2] < 1 / float(source_rate)
            if not (
                math.isclose(values[1], 0, abs_tol=1e-9)
                and math.isclose(values[3], 0, abs_tol=1e-9)
                and math.isclose(values[4], values[0], rel_tol=1e-9, abs_tol=1e-9)
                and (sub_frame or math.isclose(values[2], values[0], rel_tol=1e-9, abs_tol=1e-9))
            ):
                return None
        raw_in = (in_element.text or "").strip()
        start = _parse_frame_position(raw_in) if raw_in else Fraction(0)
        if start < 0 or duration <= 0:
            return None
        end = start + duration
        max_end = Fraction.from_float(values[0]) + Fraction(1, source_rate) + Fraction(1, 1_000_000)
        if end / timeline_rate > max_end:
            return None
        return Time.at_rate(start, timeline_rate), Time.at_rate(end, timeline_rate)
    except (ValueError, struct.error, OverflowError):
        return None


def _multicam_source_range(
    item: ET.Element, timeline_rate: Fraction, duration: Fraction, source_origin: Time,
) -> tuple[Time, Time] | None:
    clock = item.findtext("MediaStartTime")
    in_element = item.find("In")
    encoded = item.findtext("MediaTimemapBA")
    if clock is None or in_element is None or not encoded:
        return None
    try:
        clock_seconds = Fraction(clock)
        if abs(clock_seconds - source_origin.seconds) > Fraction(1, 1_000_000):
            return None
        data = bytes.fromhex(encoded)
        if len(data) != 41 or data[0] != 2:
            return None
        maximum, first_offset, secondary, second_offset, last = struct.unpack(">5d", data[1:])
        if not all(math.isfinite(value) for value in (maximum, first_offset, secondary, second_offset, last)):
            return None
        source_rate = _decode_rate(item.findtext("MediaFrameRate"))
        if (
            maximum <= 0 or first_offset != 0 or second_offset != 0
            or maximum != last or secondary < 0 or secondary > maximum
            or maximum - secondary > float(Fraction(1, 2) / source_rate)
        ):
            return None
        raw_in = (in_element.text or "").strip()
        start = _parse_frame_position(raw_in) if raw_in else Fraction(0)
        if start < 0 or duration <= 0:
            return None
        end = start + duration
        if end / timeline_rate > Fraction.from_float(maximum) + 1 / source_rate:
            return None
        return Time.at_rate(start, timeline_rate), Time.at_rate(end, timeline_rate)
    except (ValueError, ZeroDivisionError, struct.error, OverflowError):
        return None
