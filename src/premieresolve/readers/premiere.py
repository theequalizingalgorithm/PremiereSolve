from __future__ import annotations

import gzip
import base64
import struct
from dataclasses import dataclass, replace
from fractions import Fraction
import json
import math
from pathlib import Path, PureWindowsPath
import xml.etree.ElementTree as ET

from premieresolve.graphics import decode_source_text
from premieresolve.model import (
    AudioChannel,
    AudioBus,
    Clip,
    ClipKind,
    Effect,
    EffectParameter,
    Keyframe,
    Marker,
    MediaAsset,
    MediaProxy,
    MulticamAngle,
    MulticamSource,
    Project,
    ProjectBin,
    Sequence,
    SyncGroup,
    Time,
    Track,
    Transform,
    Transition,
)
from premieresolve.versions import premiere_fingerprint

TICKS_PER_SECOND = 254_016_000_000
_MAX_PROJECT_XML_BYTES = 512 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class PremiereReadResult:
    project: Project
    warnings: tuple[str, ...] = ()


class _ObjectGraph:
    def __init__(self, root: ET.Element):
        self.by_id: dict[str, ET.Element] = {}
        self.by_uid: dict[str, ET.Element] = {}
        self.binary_values: dict[str, bytes] = {}
        for value in root.iter('StartKeyframeValue'):
            identity = value.get('BinaryHash')
            if identity and value.text and value.text.strip():
                try:
                    decoded = base64.b64decode(''.join(value.text.split()), validate=True)
                except ValueError:
                    continue
                if self.binary_values.setdefault(identity, decoded) != decoded:
                    raise ValueError('Conflicting Premiere binary values')
        for element in root:
            object_id = element.get("ObjectID")
            if object_id is not None:
                if object_id in self.by_id:
                    raise ValueError(f"Duplicate Premiere ObjectID {object_id!r}")
                self.by_id[object_id] = element
            object_uid = element.get("ObjectUID")
            if object_uid is not None:
                if object_uid in self.by_uid:
                    raise ValueError(f"Duplicate Premiere ObjectUID {object_uid!r}")
                self.by_uid[object_uid] = element

    def resolve(self, reference: ET.Element | None) -> ET.Element | None:
        if reference is None:
            return None
        object_id = reference.get("ObjectRef")
        object_uid = reference.get("ObjectURef")
        if object_id is not None:
            resolved = self.by_id.get(object_id)
            if resolved is None:
                raise ValueError(f"Premiere project has dangling ObjectRef {object_id!r}")
            return resolved
        if object_uid is not None:
            resolved = self.by_uid.get(object_uid)
            if resolved is None:
                raise ValueError(f"Premiere project has dangling ObjectURef {object_uid!r}")
            return resolved
        raise ValueError(f"<{reference.tag}> has no ObjectRef or ObjectURef")


def read_premiere_project(path: str | Path) -> PremiereReadResult:
    """Read the well-understood timeline subset of a native PRPROJ."""
    source_path = Path(path)
    if not source_path.is_file():
        raise FileNotFoundError(source_path)
    try:
        with gzip.open(source_path, "rb") as stream:
            xml_bytes = stream.read(_MAX_PROJECT_XML_BYTES + 1)
    except (OSError, EOFError) as exc:
        raise ValueError(f"Could not decompress Premiere project: {exc}") from exc
    if len(xml_bytes) > _MAX_PROJECT_XML_BYTES:
        raise ValueError("Premiere project XML exceeds the 512 MiB reader limit")
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise ValueError(f"Could not parse Premiere project XML: {exc}") from exc
    if root.tag != "PremiereData":
        raise ValueError("Premiere project XML root is not <PremiereData>")
    del xml_bytes

    graph = _ObjectGraph(root)
    warnings: list[str] = []
    media_by_id: dict[str, MediaAsset] = {}
    multicam_sequences = _multicam_sequences(root, graph, warnings)
    audio_buses, audio_bus_by_group = _read_audio_buses(root, graph, warnings)
    sequences = _read_sequences(
        root,
        graph,
        media_by_id,
        warnings,
        set(multicam_sequences.values()),
        set(multicam_sequences),
        audio_bus_by_group,
    )
    multicams = _read_multicam_sources(
        multicam_sequences, sequences, media_by_id, warnings
    )
    angles_by_source = {
        source.id: {angle.id for angle in source.angles} for source in multicams
    }
    for sequence_index, sequence in enumerate(sequences):
        tracks: list[Track] = []
        for track in sequence.tracks:
            clips: list[Clip] = []
            for clip in track.clips:
                if (
                    clip.selected_video_angle is not None
                    and clip.selected_video_angle not in angles_by_source.get(
                        clip.multicam_source_id or "", set()
                    )
                ):
                    warnings.append(
                        f"Sequence {sequence.name!r}: multicam selected track is unavailable."
                    )
                    clip = replace(clip, selected_video_angle=None)
                clips.append(clip)
            tracks.append(replace(track, clips=tuple(clips)))
        sequences[sequence_index] = replace(sequence, tracks=tuple(tracks))
    sync_groups = _read_sync_groups(root, graph, warnings)
    bins = _read_bins(root, graph, media_by_id, sequences, warnings)
    _collect_source_media(root, graph, media_by_id, warnings)
    _recording_channels(root, media_by_id, sequences, warnings)
    project_record = graph.resolve(root.find("Project"))
    project_id = (
        project_record.get("ObjectUID")
        if project_record is not None and project_record.get("ObjectUID")
        else "premiere-project"
    )
    video_stream = next((el for el in root.iter() if el.tag == "VideoStream" and el.get("Version")), None)
    fingerprint = {"VideoStream": video_stream.get("Version")} if video_stream is not None else {}
    project = Project(
        id=project_id,
        name=source_path.stem,
        assets=tuple(media_by_id.values()),
        sequences=tuple(sequences),
        bins=tuple(bins),
        multicam_sources=tuple(multicams),
        audio_buses=tuple(audio_buses),
        sync_groups=tuple(sync_groups),
        native_format="prproj",
        native_version=root.get("Version"),
        source_version=premiere_fingerprint(fingerprint) if fingerprint else None,
    )
    return PremiereReadResult(project, tuple(dict.fromkeys(warnings)))


def _read_audio_buses(
    root: ET.Element,
    graph: _ObjectGraph,
    warnings: list[str],
) -> tuple[list[AudioBus], dict[str, str]]:
    buses_by_id: dict[str, AudioBus] = {}
    bus_by_group: dict[str, str] = {}
    for sequence in root:
        if sequence.tag != "Sequence":
            continue
        sequence_name = sequence.findtext("Name") or "Sequence"
        for group_reference in sequence.findall("TrackGroups/TrackGroup/Second"):
            group = graph.resolve(group_reference)
            if group is None or group.tag != "AudioTrackGroup":
                continue
            group_id = _stable_object_id(group)
            master_track = graph.resolve(group.find("MasterTrack"))
            bus_id = _stable_object_id(master_track) if master_track is not None else ""
            if not group_id or not bus_id:
                warnings.append(
                    f"Sequence {sequence_name!r}: audio master bus has no stable identifier"
                )
                continue
            bus_by_group[group_id] = bus_id
            panner = graph.resolve(
                None if master_track is None else master_track.find("AudioTrack/Panner")
            )
            layout_text = (
                None
                if panner is None
                else panner.findtext("PanProcessor/AudioComponent/AudioChannelLayout")
            )
            labels = _parse_audio_channel_labels(
                layout_text, warnings, f"Sequence {sequence_name!r} master bus"
            )
            frame_ticks = _integer(group.findtext("TrackGroup/FrameRate"))
            sample_rate = None
            if frame_ticks is not None and frame_ticks > 0:
                rate = Fraction(TICKS_PER_SECOND, frame_ticks)
                if rate.denominator == 1:
                    sample_rate = rate.numerator
                else:
                    warnings.append(
                        f"Sequence {sequence_name!r} master bus has a non-integer sample rate"
                    )
            if not labels:
                warnings.append(
                    f"Sequence {sequence_name!r} master bus channel layout is unknown"
                )
            bus = AudioBus(
                id=bus_id,
                name=f"{sequence_name} Main",
                channel_layout=tuple(
                    label if label is not None else f"channel-{index + 1}"
                    for index, label in enumerate(labels)
                ),
                kind="main",
                sample_rate_hz=sample_rate,
            )
            buses_by_id.setdefault(bus_id, bus)
    return list(buses_by_id.values()), bus_by_group


def _audio_effects(owner, graph, warnings, location):
    if owner is None:
        return ()
    chain = graph.resolve(owner.find('ComponentOwner/Components'))
    if chain is None:
        return ()
    effects = []
    for reference in chain.findall('ComponentChain/Components/Component'):
        component = graph.resolve(reference)
        if component is None or component.tag == 'AudioMeter':
            continue
        core = component.find('AudioComponent/Component')
        identifier = component.findtext('FilterMatchName') or component.tag
        controls = []
        if core is not None:
            for ref in core.findall('Params/Param'):
                record = graph.resolve(ref)
                if record is None:
                    continue
                control = _read_effect_parameter(record, warnings, location)
                encoded = (record.findtext('Keyframes') or '').split(';')
                if len(control.keyframes) != sum(bool(key.strip()) for key in encoded):
                    raise ValueError(f'{location}: malformed audio automation on {control.name}')
                current = record.findtext('CurrentValue')
                controls.append(replace(control, units=record.findtext('UnitsString'),
                                        current_value=_parse_parameter_value(current) if current else None))
        enabled = core is None or (core.findtext('Enabled') not in ('false', '0')
                                   and core.findtext('Bypass') not in ('true', '1')
                                   and core.findtext('Disabled') not in ('true', '1'))
        for control in controls:
            if control.name == 'Bypass' and not control.keyframes:
                state = control.current_value if control.current_value is not None else control.value
                if state in ('true', 1):
                    enabled = False
        effects.append(Effect(component.findtext('AudioComponent/Component/DisplayName') or identifier,
                              native_identifier=identifier, parameters=tuple(controls), enabled=enabled,
                              raw_native_data=ET.tostring(component, encoding='utf-8')))
    return tuple(effects)


def _direct_patch(track, graph, previous=None):
    panner = graph.resolve(track.find('AudioTrack/Panner'))
    if panner is None or panner.tag != 'StereoTo16ChannelPanProcessor':
        return (), None
    processor = panner.find('DirectPanProcessor')
    if processor is None:
        return (), None
    try:
        rows = json.loads(processor.findtext('Matrix') or 'null')
        if not isinstance(rows, list) or len(rows) != 2:
            return (), None
        matrix = []
        for channel, outputs in rows:
            if (type(channel) is not int or channel not in (0, 1) or not isinstance(outputs, list)
                    or any(type(output) is not int or not 0 <= output < 32 for output in outputs)):
                return (), None
            matrix.append((channel, tuple(outputs)))
        if len({channel for channel, outputs in matrix}) != 2:
            return (), None
    except (TypeError, ValueError):
        return (), None
    parameter = graph.resolve(processor.find('PanProcessor/AudioComponent/Component/Params/Param'))
    balance = None
    if (parameter is not None and parameter.findtext('Name') == 'Balance'
            and not parameter.findtext('Keyframes')):
        if (parameter.findtext('IsInverted') == 'true' and parameter.find('CurrentValue') is None
                and parameter.find('StartKeyframe') is None and previous is not None
                and previous.kind == 'audio' and previous.static_balance == 0
                and previous.direct_audio_matrix == tuple(matrix)):
            return tuple(matrix), 1.0
        try:
            value = float(parameter.findtext('CurrentValue') or '')
            initial = float((parameter.findtext('StartKeyframe') or '').split(',')[1])
            if value == initial and 0 <= value <= 1:
                balance = value
        except (ValueError, IndexError):
            pass
    return tuple(matrix), balance


def _read_sequences(
    root: ET.Element,
    graph: _ObjectGraph,
    media_by_id: dict[str, MediaAsset],
    warnings: list[str],
    multicam_sequence_ids: set[str],
    multicam_master_ids: set[str],
    audio_bus_by_group: dict[str, str],
) -> list[Sequence]:
    sequences: list[Sequence] = []
    sequence_ids = {
        element.get("ObjectUID")
        for element in root
        if element.tag == "Sequence" and element.get("ObjectUID") is not None
    }
    for sequence_element in root:
        if sequence_element.tag != "Sequence" or sequence_element.get("ObjectUID") is None:
            continue
        track_list: list[Track] = []
        master_effects = ()
        timebase: int | None = None
        width = height = 0
        groups = sequence_element.findall("TrackGroups/TrackGroup")
        for group_reference in groups:
            group = graph.resolve(group_reference.find("Second"))
            if group is None:
                continue
            group_type = group.tag
            if group_type not in {"VideoTrackGroup", "AudioTrackGroup"}:
                continue
            group_timebase = _integer(group.findtext("TrackGroup/FrameRate"))
            if group_type == "VideoTrackGroup" and group_timebase:
                timebase = group_timebase
                rectangle = _parse_rectangle(group.findtext("FrameRect"))
                if rectangle is not None:
                    width, height = rectangle
            kind = "video" if group_type == "VideoTrackGroup" else "audio"
            if kind == "audio":
                master = graph.resolve(group.find('MasterTrack'))
                if master is not None:
                    master_effects = _audio_effects(master.find('AudioTrack'), graph, warnings, 'Master audio')
                warnings.append(
                    f"Sequence {sequence_element.findtext('Name') or 'Sequence'!r}: "
                    "only explicit direct output patches are decoded; verify mixer routing"
                )
            for track_position, track_ref in enumerate(
                group.findall("TrackGroup/Tracks/Track")
            ):
                track_element = graph.resolve(track_ref)
                if track_element is None:
                    continue
                track_index = _integer(track_ref.get("Index"), track_position)
                previous = track_list[-1] if track_list and track_list[-1].index == track_index - 1 else None
                matrix, balance = _direct_patch(track_element, graph, previous) if kind == 'audio' else ((), None)
                inserts = _audio_effects(track_element.find('AudioTrack'), graph, warnings,
                                         f'Audio track {track_index + 1}') if kind == 'audio' else ()
                fader_mute = any(effect.enabled and effect.native_identifier == 'AudioFader'
                                 and param.name == 'Mute' and not param.keyframes
                                 and (param.current_value if param.current_value is not None else param.value) in ('true', 1)
                                 for effect in inserts for param in effect.parameters)
                clips = _read_track_clips(
                    track_element, kind, graph, media_by_id, warnings,
                    sequence_element.findtext("Name") or "Sequence",
                    track_index,
                    sequence_ids,
                    multicam_master_ids,
                )
                track_list.append(
                    Track(
                        id=f"{sequence_element.get('ObjectUID')}:{kind}:{track_index}",
                        kind=kind,
                        index=track_index,
                        direct_audio_matrix=matrix,
                        static_balance=balance,
                        audio_effects=inserts,
                        name=track_element.findtext("ClipTrack/Track/Node/Properties/MZ.TrackName")
                        or f"{kind.title()} {track_index + 1}",
                        muted=fader_mute or track_element.findtext("ClipTrack/Track/IsMuted") in {"true", "1"},
                        transitions=_read_transitions(track_element, graph, warnings),
                        output_bus_id=(
                            audio_bus_by_group.get(_stable_object_id(group))
                            if kind == "audio"
                            else None
                        ),
                        clips=tuple(clips),
                    )
                )
        if timebase is None or width <= 0 or height <= 0:
            warnings.append(
                f"Sequence {sequence_element.findtext('Name') or '<unnamed>'!r} "
                "has incomplete frame-rate or frame-size metadata"
            )
            continue
        frame_rate = Fraction(TICKS_PER_SECOND, timebase)
        sequences.append(
            Sequence(
                id=sequence_element.get("ObjectUID") or "",
                name=sequence_element.findtext("Name") or "Untitled sequence",
                frame_rate=frame_rate,
                width=width,
                height=height,
                tracks=tuple(track_list),
                master_audio_effects=master_effects,
                markers=_read_markers(
                    sequence_element,
                    graph,
                    warnings,
                    sequence_element.findtext("Name") or "Sequence",
                ),
                is_multicam=sequence_element.get("ObjectUID") in multicam_sequence_ids,
                zero_point=_time_from_ticks(
                    sequence_element.findtext("Node/Properties/MZ.ZeroPoint")
                ),
            )
        )
    return sequences


def _read_transitions(track: ET.Element, graph: _ObjectGraph, warnings: list[str]) -> tuple[Transition, ...]:
    transitions = []
    for reference in track.findall("ClipTrack/TransitionItems/TrackItems/TrackItem"):
        item = graph.resolve(reference)
        core = item.find("TransitionTrackItem") if item is not None else None
        start = _time_from_ticks(core.findtext("TrackItem/Start", "0")) if core is not None else None
        end = _time_from_ticks(core.findtext("TrackItem/End")) if core is not None else None
        if core is None or start is None or end is None or end.seconds <= start.seconds:
            warnings.append(f"Skipped transition {reference.get('ObjectRef')!r} with invalid timing")
            continue
        identifier = core.findtext("MatchName")
        parameters = []
        for tag in ('HasOutgoingClip', 'HasIncomingClip', 'FadeShapeValue'):
            value = item.findtext(tag) if tag == 'FadeShapeValue' else core.findtext(tag)
            if value is not None:
                parameters.append(EffectParameter(tag, _parse_parameter_value(value)))
        component = graph.resolve(item.find('VideoFilterComponent'))
        if component is not None:
            for param in component.findall('Component/Params/Param'):
                record = graph.resolve(param)
                if record is not None:
                    control = _read_effect_parameter(record, warnings, identifier or 'Transition')
                    if control is not None:
                        parameters.append(control)
        transitions.append(Transition(
            core.findtext("DisplayName") or identifier or "Unknown transition", start, end,
            native_identifier=identifier, alignment=_time_from_ticks(core.findtext("Alignment")), parameters=tuple(parameters),
        ))
    return tuple(transitions)


def _multicam_sequences(
    root: ET.Element, graph: _ObjectGraph, warnings: list[str]
) -> dict[str, str]:
    """Map Premiere multicam master clips to their hidden angle sequences."""
    result: dict[str, str] = {}
    conflicting_masters: set[str] = set()
    for master in root:
        multicam_enabled = (
            master.findtext("Node/Properties/Source.Monitor.Multicam.Enabled") or ""
        ).casefold()
        if (
            master.tag != "MasterClip"
            or multicam_enabled not in {"true", "1"}
        ):
            continue
        master_id = _stable_object_id(master)
        if not master_id:
            continue
        for clip_reference in master.findall("Clips/Clip"):
            clip = graph.resolve(clip_reference)
            core = None if clip is None else clip.find("Clip")
            source = graph.resolve(None if core is None else core.find("Source"))
            sequence_source = (
                None if source is None else source.find("SequenceSource/Sequence")
            )
            sequence = graph.resolve(sequence_source)
            sequence_id = None if sequence is None else sequence.get("ObjectUID")
            if sequence_id:
                result[master_id] = sequence_id
                break
    for subclip in root.findall("SubClip"):
        clip = graph.resolve(subclip.find("Clip"))
        core = None if clip is None else clip.find("Clip")
        if core is None or (core.findtext("IsMulticam") or "").casefold() not in {"true", "1"}:
            continue
        master = graph.resolve(subclip.find("MasterClip"))
        source = graph.resolve(core.find("Source"))
        reference = None if source is None else source.find("SequenceSource/Sequence")
        sequence = graph.resolve(reference)
        master_id = "" if master is None else _stable_object_id(master)
        sequence_id = None if sequence is None else sequence.get("ObjectUID")
        if not master_id or not sequence_id:
            warnings.append("Premiere multicam clip has no readable master or source sequence.")
        elif master_id in conflicting_masters:
            continue
        elif master_id in result and result[master_id] != sequence_id:
            warnings.append("Premiere multicam master has conflicting source sequences.")
            result.pop(master_id)
            conflicting_masters.add(master_id)
        else:
            result[master_id] = sequence_id
    return result


def _read_multicam_sources(
    multicam_sequences: dict[str, str],
    sequences: list[Sequence],
    media_by_id: dict[str, MediaAsset],
    warnings: list[str],
) -> list[MulticamSource]:
    sequences_by_id = {sequence.id: sequence for sequence in sequences}
    sources: list[MulticamSource] = []
    for master_id, sequence_id in multicam_sequences.items():
        sequence = sequences_by_id.get(sequence_id)
        angles: list[MulticamAngle] = []
        if sequence is not None:
            for track in sequence.tracks:
                if track.kind != "video":
                    continue
                angle_clip = next(
                    (clip for clip in track.clips if clip.media_id is not None), None
                )
                asset = media_by_id.get(angle_clip.media_id or "") if angle_clip else None
                angles.append(
                    MulticamAngle(
                        id=f"{master_id}:angle:{track.index}",
                        name=asset.name if asset is not None else track.name or "Camera",
                        video_asset_id=angle_clip.media_id if angle_clip else None,
                    )
                )
                if sum(clip.media_id is not None for clip in track.clips) > 1:
                    warnings.append(
                        f"Multicam source {sequence.name!r} angle track "
                        f"{track.index + 1} contains edits that are not decoded"
                    )
        if not angles:
            warnings.append(
                f"Multicam source {sequence.name if sequence else master_id!r} "
                "has no readable video angles"
            )
        sources.append(
            MulticamSource(
                id=master_id,
                name=sequence.name if sequence is not None else "Multicam",
                angles=tuple(angles),
                sequence_id=sequence.id if sequence is not None else None,
            )
        )
    return sources


def _read_sync_groups(
    root: ET.Element,
    graph: _ObjectGraph,
    warnings: list[str],
) -> list[SyncGroup]:
    groups: list[SyncGroup] = []
    for sequence in root:
        if sequence.tag != "Sequence":
            continue
        links = sequence.findall(
            "PersistentGroupContainer/LinkContainer/Links/Link"
        )
        for link_reference in links:
            link = graph.resolve(link_reference)
            if link is None:
                continue
            track_items = link.findall("TrackItemGroup/TrackItems/TrackItem")
            starts: list[tuple[str, int]] = []
            for track_item_reference in track_items:
                item = graph.resolve(track_item_reference)
                if item is None:
                    continue
                timeline = item.find("ClipTrackItem/TrackItem")
                start = (
                    None
                    if timeline is None
                    else _integer(timeline.findtext("Start"), 0)
                )
                item_id = _stable_object_id(item)
                if start is None or not item_id:
                    continue
                starts.append((item_id, start))
            if len(starts) < 2:
                continue
            start_by_member: dict[str, int] = {}
            for item_id, start in starts:
                previous = start_by_member.get(item_id)
                if previous is not None and previous != start:
                    warnings.append(
                        f"Sequence {sequence.findtext('Name') or 'Sequence'!r} "
                        "has conflicting offsets for a linked item"
                    )
                    continue
                start_by_member[item_id] = start
            member_ids = tuple(start_by_member)
            if len(member_ids) < 2:
                continue
            zero = min(start_by_member.values())
            offsets = tuple(
                (item_id, Fraction(start - zero, TICKS_PER_SECOND))
                for item_id, start in start_by_member.items()
            )
            group_id = _stable_object_id(link)
            if not group_id:
                warnings.append(
                    f"Sequence {sequence.findtext('Name') or 'Sequence'!r} "
                    "contains a link group without an identifier"
                )
                continue
            groups.append(
                SyncGroup(
                    id=group_id,
                    member_ids=member_ids,
                    offsets=offsets,
                )
            )
    if groups:
        warnings.append(
            "Premiere linked track-item groups were read as sync groups from "
            "timeline start offsets; other sync mechanisms remain unverified"
        )
    return groups


MARKER_COLORS = {
    'Blue': 0xFF362CD2, 'Cyan': 0xFF2BA1D0, 'Green': 0xFF40BA55,
    'Yellow': 0xFFFFD700, 'Red': 0xFFE53935, 'Pink': 0xFFFF80B5,
    'Purple': 0xFF9650CE, 'Fuchsia': 0xFFFF00FF, 'Rose': 0xFFFF4070,
    'Lavender': 0xFFBFA6FF, 'Sky': 0xFF87CEEB, 'Mint': 0xFF7FEAC0,
    'Lemon': 0xFFD6F419, 'Sand': 0xFFE4CA95, 'Cocoa': 0xFF986747,
    'Cream': 0xFFFFFDD0,
}


def _marker_color(data: dict) -> str | None:
    if data.get("mColor") is not None:
        return str(data["mColor"])
    cues = data.get("mCuePointList")
    if not isinstance(cues, list):
        return None
    for cue in cues:
        if not isinstance(cue, dict) or not str(cue.get("mKey")).startswith("keywordExtDVAv1_"):
            continue
        try:
            value = json.loads(cue.get("mValue"))
        except (TypeError, ValueError):
            continue
        if isinstance(value, dict) and isinstance(value.get("color"), int):
            return next((name for name, code in MARKER_COLORS.items() if code == value["color"]),
                        str(value["color"]))
    return None


def _read_markers(
    owner: ET.Element,
    graph: _ObjectGraph,
    warnings: list[str],
    owner_name: str,
) -> tuple[Marker, ...]:
    collection = graph.resolve(owner.find("MarkerOwner/Markers"))
    if collection is None:
        return ()
    markers: list[Marker] = []
    for marker_reference in collection.findall("Markers/Marker/Second"):
        record = graph.resolve(marker_reference)
        raw = None if record is None else record.findtext("DVAMarker")
        try:
            decoded = json.loads(raw or "")
            data = decoded.get("DVAMarker") if isinstance(decoded, dict) else None
            if not isinstance(data, dict):
                raise ValueError("marker payload is not an object")
            start_ticks = int(data["mStartTime"]["ticks"])
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            warnings.append(f"{owner_name}: skipped a marker with unsupported data")
            continue
        duration_value = data.get("mDuration")
        duration = None
        if isinstance(duration_value, dict) and duration_value.get("ticks") is not None:
            try:
                duration_ticks = int(duration_value["ticks"])
                if duration_ticks < 0:
                    raise ValueError("negative marker duration")
                duration = Time(Fraction(duration_ticks, TICKS_PER_SECOND))
            except (TypeError, ValueError):
                warnings.append(f"{owner_name}: marker duration is invalid")
        markers.append(
            Marker(
                time=Time(Fraction(start_ticks), Fraction(TICKS_PER_SECOND)),
                name=str(data.get("mName", "")),
                color=_marker_color(data),
                duration=duration,
                comment=(
                    None if data.get("mComment") is None else str(data["mComment"])
                ),
                native_type=(
                    None if data.get("mType") is None else str(data["mType"])
                ),
                location=(
                    None if data.get("mLocation") is None else str(data["mLocation"])
                ),
                target=(
                    None if data.get("mTarget") is None else str(data["mTarget"])
                ),
            )
        )
    return tuple(markers)


_MOTION_CONTROLS = {
    'AE.ADBE Motion': {1: 'Position', 2: 'Scale', 3: 'Scale Width', 5: 'Rotation', 6: 'Anchor Point'},
    'AE.ADBE Geometry2': {1: 'Anchor Point', 2: 'Position', 3: 'Scale Height', 4: 'Scale Width', 7: 'Rotation'},
}


def _read_clip_effects(
    item: ET.Element,
    graph: _ObjectGraph,
    warnings: list[str],
    owner_name: str,
) -> tuple[tuple[Effect, ...], Transform | None]:
    chain = graph.resolve(
        item.find("ClipTrackItem/ComponentOwner/Components")
    )
    if chain is None:
        return (), None
    effects: list[Effect] = []
    transform_parameters: dict[str, list[EffectParameter]] = {
        "position": [],
        "scale": [],
        "rotation": [],
        "anchor": [],
        "opacity": [],
    }
    has_transform = False
    uniform_scale = None
    for component_reference in chain.findall("ComponentChain/Components/Component"):
        component = graph.resolve(component_reference)
        if component is None:
            continue
        display_name = component.findtext("Component/DisplayName") or "Unknown effect"
        native_identifier = component.findtext("MatchName")
        enabled = (component.findtext('Component/Bypass') not in ('true', '1')
                   and component.findtext('Component/Disabled') not in ('true', '1')
                   and component.findtext('Component/Enabled') not in ('false', '0'))
        is_motion = (
            display_name.casefold() == "motion"
            or native_identifier in ("AE.ADBE Motion", "AE.ADBE Geometry2")
        )
        parameters: list[EffectParameter] = []
        for parameter_reference in component.findall("Component/Params/Param"):
            record = graph.resolve(parameter_reference)
            if record is None:
                continue
            parameter = _read_effect_parameter(record, warnings, owner_name)
            if parameter is None:
                continue
            binary = record.find('StartKeyframeValue')
            if binary is not None:
                data = graph.binary_values.get(binary.get('BinaryHash'))
                if data is None and binary.text:
                    try:
                        data = base64.b64decode(''.join(binary.text.split()), validate=True)
                    except ValueError:
                        warnings.append(f'{owner_name}: unreadable binary effect parameter')
                parameter = replace(parameter, binary_value=data)
            if native_identifier == "AE.ADBE Text" and parameter.name == "Source Text":
                parameter = replace(parameter, value=decode_source_text(base64.b64encode(parameter.binary_value or b'').decode()))
            if native_identifier == 'AE.ADBE Lumetri' and parameter.parameter_id in (4, 24, 47, 95):
                data = parameter.binary_value
                if data:
                    try:
                        if parameter.parameter_id == 47:
                            wheels = struct.unpack('<12d', data)
                            if not all(map(math.isfinite, wheels)):
                                raise ValueError('Invalid wheel values')
                            parameter = replace(parameter, name='Color Wheels & Match', value=wheels)
                        else:
                            path = data.decode('utf-16-le').rstrip('\0') if data != b'\xfe\xfe' else ''
                            label = {4: 'Input LUT', 24: 'Creative Look', 95: 'Input LUT name'}[parameter.parameter_id]
                            parameter = replace(parameter, name=label, value=path)
                    except (ValueError, struct.error):
                        warnings.append(f'{owner_name}: undecoded Lumetri parameter {parameter.parameter_id}')
            parameters.append(parameter)
            if not enabled:
                continue
            if is_motion and parameter.parameter_id == (11 if native_identifier == 'AE.ADBE Geometry2' else 4):
                uniform_scale = parameter.value in ('true', 1, '1')
                continue
            canonical = _MOTION_CONTROLS.get(native_identifier, {}).get(parameter.parameter_id)
            if canonical:
                parameter = replace(parameter, name=canonical)
            normalized_name = parameter.name.casefold().replace("_", " ")
            target = None
            if "position" in normalized_name:
                target = "position"
            elif "scale" in normalized_name:
                target = "scale"
            elif "rotation" in normalized_name:
                target = "rotation"
            elif "anchor" in normalized_name:
                target = "anchor"
            elif "opacity" in normalized_name:
                target = "opacity"
            if target is not None and (is_motion or target == "opacity"):
                transform_parameters[target].append(parameter)
                has_transform = True
        effects.append(
            Effect(
                name=display_name,
                native_identifier=native_identifier,
                enabled=enabled,
                parameters=tuple(parameters),
                raw_native_data=ET.tostring(component, encoding="utf-8"),
            )
        )
    transform = (
        Transform(
            position=tuple(transform_parameters["position"]),
            scale=tuple(transform_parameters["scale"]),
            rotation=tuple(transform_parameters["rotation"]),
            anchor=tuple(transform_parameters["anchor"]),
            opacity=tuple(transform_parameters["opacity"]),
            uniform_scale=uniform_scale,
        )
        if has_transform
        else None
    )
    return tuple(effects), transform


def _read_effect_parameter(
    record: ET.Element,
    warnings: list[str],
    owner_name: str,
) -> EffectParameter | None:
    name = record.findtext("Name") or f"Parameter {record.findtext('ParameterID') or '?'}"
    start_fields = (record.findtext("StartKeyframe") or "").split(",")
    value = _parse_parameter_value(start_fields[1]) if len(start_fields) > 1 else None
    keyframes: list[Keyframe] = []
    encoded_keyframes = record.findtext("Keyframes") or ""
    for encoded in encoded_keyframes.split(";"):
        encoded = encoded.strip()
        if not encoded:
            continue
        fields = encoded.split(",")
        if len(fields) < 2:
            warnings.append(f"{owner_name}: skipped malformed keyframe for {name!r}")
            continue
        time_ticks = _integer(fields[0])
        if time_ticks is None:
            warnings.append(f"{owner_name}: skipped keyframe with invalid time for {name!r}")
            continue
        keyframes.append(
            Keyframe(
                time=Time(Fraction(time_ticks), Fraction(TICKS_PER_SECOND)),
                value=_parse_parameter_value(fields[1]),
                interpolation=(
                    f"premiere:{fields[2]}" if len(fields) > 2 else "unknown"
                ),
            )
        )
    if keyframes:
        warnings.append(
            f"{owner_name}: keyframe interpolation and temporal handles for "
            f"{name!r} are preserved in raw parameter data but not normalized"
        )
    return EffectParameter(
        name=name,
        value=value,
        keyframes=tuple(keyframes),
        raw_native_data=ET.tostring(record, encoding="utf-8"),
        parameter_id=_integer(record.findtext('ParameterID')),
    )


def _parse_parameter_value(value: str) -> int | float | str:
    try:
        if any(character in value.casefold() for character in (".", "e")):
            return float(value)
        return int(value)
    except ValueError:
        return value


def _read_track_clips(
    track: ET.Element,
    kind: str,
    graph: _ObjectGraph,
    media_by_id: dict[str, MediaAsset],
    warnings: list[str],
    sequence_name: str,
    track_index: int,
    sequence_ids: set[str],
    multicam_master_ids: set[str],
) -> list[Clip]:
    clips: list[Clip] = []
    item_refs = track.findall("ClipTrack/ClipItems/TrackItems/TrackItem")
    for item_index, item_ref in enumerate(item_refs):
        item = graph.resolve(item_ref)
        if item is None:
            continue
        clip_track = item.find("ClipTrackItem")
        timeline = None if clip_track is None else clip_track.find("TrackItem")
        if timeline is None:
            warnings.append(f"{sequence_name} {kind} track {track_index + 1}: skipped an unknown track item")
            continue
        start = _integer(timeline.findtext("Start"))
        if start is None:
            start = 0
        end = _integer(timeline.findtext("End"))
        if end is None or end <= start:
            warnings.append(f"{sequence_name} {kind} track {track_index + 1}: skipped a track item with invalid timing")
            continue
        subclip = graph.resolve(None if clip_track is None else clip_track.find("SubClip"))
        if subclip is None:
            warnings.append(f"{sequence_name} {kind} track {track_index + 1}: skipped a track item without a subclip")
            continue
        source_clip = graph.resolve(subclip.find("Clip"))
        core = None if source_clip is None else source_clip.find("Clip")
        master_clip = graph.resolve(subclip.find("MasterClip"))
        master_id = _stable_object_id(master_clip) if master_clip is not None else ""
        clip_multicam = "" if core is None else (core.findtext("IsMulticam") or "").casefold()
        master_multicam = (
            "" if master_clip is None
            else (master_clip.findtext("Node/Properties/Source.Monitor.Multicam.Enabled") or "").casefold()
        )
        multicam_source_id = master_id if (
            master_id in multicam_master_ids
            and (clip_multicam in {"true", "1"} or (
                not clip_multicam and master_multicam in {"true", "1"}
            ))
        ) else None
        unresolved_multicam = (
            clip_multicam in {"true", "1"} and multicam_source_id is None
        )
        source = graph.resolve(None if core is None else core.find("Source"))
        media = None if source is None else graph.resolve(source.find("MediaSource/Media"))
        sequence_source = None if source is None else source.find("SequenceSource/Sequence")
        nested_sequence = graph.resolve(sequence_source)
        nested_sequence_id = (
            nested_sequence.get("ObjectUID")
            if nested_sequence is not None and multicam_source_id is None and not unresolved_multicam
            else None
        )
        if nested_sequence_id not in sequence_ids:
            nested_sequence_id = None
        media_id: str | None = None
        path = None
        if (
            media is not None
            and nested_sequence_id is None
            and multicam_source_id is None
            and not unresolved_multicam
        ):
            media_id = _stable_object_id(media)
            path = media.findtext("FilePath") or media.findtext("ActualMediaFilePath")
            if path and path.strip().isdigit():
                media_id = None
            name = (master_clip.findtext("Name") if master_clip is not None else None) or (
                media.findtext("Title") or subclip.findtext("Name") or _basename(path) or f"Media {media_id}"
            )
            if media_id is not None and media_id not in media_by_id:
                media_by_id[media_id] = _media_asset(media, graph, name, warnings)
        if multicam_source_id is not None:
            name = subclip.findtext("Name") or (
                master_clip.findtext("Name") if master_clip is not None else "Multicam"
            )
        elif nested_sequence_id is not None:
            name = subclip.findtext("Name") or "Nested sequence"
        else:
            name = subclip.findtext("Name") or "Generated clip"

        if multicam_source_id is not None:
            clip_kind = ClipKind.MULTICAM
        elif unresolved_multicam:
            clip_kind = ClipKind.GENERATOR
            warnings.append(
                f"{sequence_name} {kind} track {track_index + 1}: "
                "multicam source could not be resolved and is not converted"
            )
        elif nested_sequence_id is not None:
            clip_kind = ClipKind.NESTED_SEQUENCE
        elif source_clip is not None and source_clip.findtext("AdjustmentLayer") in {"true", "1"}:
            clip_kind = ClipKind.ADJUSTMENT
            media_id = None
        else:
            clip_kind = ClipKind.MEDIA if media_id is not None else _generator_kind(name)
        if core is None:
            source_in = source_out = None
        else:
            source_in = _time_from_ticks(core.findtext("InPoint"))
            source_out = _time_from_ticks(core.findtext("OutPoint"))
        record_start = _time_from_ticks(str(start))
        record_end = _time_from_ticks(str(end))
        if record_start is None or record_end is None:
            warnings.append(
                f"{sequence_name} {kind} track {track_index + 1}: skipped an item with invalid timing"
            )
            continue
        clip_id = _stable_object_id(item) or f"{sequence_name}:{kind}:{track_index}:{item_index}"
        selected_angle = None
        channels = []
        gain_db = 0.0
        silent = False
        if kind == "audio" and source_clip is not None and source is not None:
            try:
                amplitude = float(source_clip.findtext('Gain', '1'))
                silent = amplitude == 0
                gain_db = 0.0 if silent else 20 * math.log10(amplitude)
                if not math.isfinite(gain_db):
                    raise ValueError
            except ValueError:
                warnings.append(f"{sequence_name} audio clip {clip_id}: unsupported gain; check level")
                gain_db = 0.0
            for reference in source_clip.findall("SecondaryContents/SecondaryContentItem"):
                content = graph.resolve(reference)
                if content is None or graph.resolve(content.find("Content")) is not source:
                    channels.clear()
                    break
                index = _integer(content.findtext("ChannelIndex"))
                if index is None or index < 0:
                    channels.clear()
                    break
                channels.append(index)
        if multicam_source_id and kind == "video" and core is not None:
            selected_index = _integer(core.findtext("SelectedTrackIndex"))
            if selected_index is not None and selected_index >= 0:
                selected_angle = f"{multicam_source_id}:angle:{selected_index}"
        location = f"{sequence_name} clip {name!r}"
        if kind == 'audio':
            effects, transform = _audio_effects(clip_track, graph, warnings, location), None
        else:
            effects, transform = _read_clip_effects(item, graph, warnings, location)
        title_text = None
        if path == "1196574294":
            title_text = next((parameter.value for effect in effects if effect.native_identifier == "AE.ADBE Text"
                               for parameter in effect.parameters if parameter.name == "Source Text"), None)
            if title_text:
                clip_kind = ClipKind.TITLE
        clips.append(
            Clip(
                id=clip_id,
                enabled=not silent and clip_track.findtext("IsMuted") not in {"true", "1"},
                media_id=media_id,
                record_start=record_start,
                record_end=record_end,
                source_in=source_in,
                source_out=source_out,
                selected_video_angle=selected_angle,
                selected_audio_channels=tuple(channels) if media_id else (),
                sequence_output_channels=tuple(channels) if nested_sequence_id or multicam_source_id else (),
                audio_gain_db=gain_db,
                instance_name=subclip.findtext("Name"),
                scale_to_frame_policy=_integer(source_clip.findtext('ScaleToFramePolicy')) if source_clip is not None else None,
                nested_sequence_id=nested_sequence_id,
                multicam_source_id=multicam_source_id,
                transform=transform,
                effects=effects,
                markers=(
                    _read_markers(
                        core,
                        graph,
                        warnings,
                        f"{sequence_name} clip {name!r}",
                    )
                    if core is not None
                    else ()
                ),
                kind=clip_kind,
                title_text=title_text,
            )
        )
        if multicam_source_id is not None:
            warnings.append(
                f"{sequence_name} {kind} track {track_index + 1} clip {name!r}: "
                "multicam angle mapping is experimental and audio routing is not yet decoded"
            )
        if kind == "audio":
            warnings.append(
                f"{sequence_name} audio track {track_index + 1} clip {name!r}: "
                "track routing and sync outside linked track-item groups are not yet decoded"
            )
    return clips


def _read_bins(
    root: ET.Element,
    graph: _ObjectGraph,
    media_by_id: dict[str, MediaAsset],
    sequences: list[Sequence],
    warnings: list[str],
) -> list[ProjectBin]:
    project = graph.resolve(root.find("Project"))
    root_item = graph.resolve(None if project is None else project.find("RootProjectItem"))
    if root_item is None:
        warnings.append("Premiere project bin hierarchy is not available")
        return []
    sequence_ids = {sequence.id for sequence in sequences}
    bins: list[ProjectBin] = []

    def item_name(item: ET.Element) -> str:
        return (
            item.findtext("Name")
            or item.findtext("ProjectItem/Name")
            or "Untitled bin"
        )

    def walk(item: ET.Element, parent_id: str | None) -> str | None:
        item_id = item.get("ObjectUID") or item.get("ObjectID")
        is_bin = item.tag in {"RootProjectItem", "BinProjectItem", "SmartBinProjectItem"}
        if not is_bin:
            return item_id
        if item_id is None:
            warnings.append("A Premiere bin has no stable object identifier")
            return None
        name = item_name(item)
        child_assets: list[str] = []
        child_sequences: list[str] = []
        child_bins: list[str] = []
        container = item.find("ProjectItemContainer/Items")
        if container is not None:
            for child_ref in container.findall("Item"):
                child = graph.resolve(child_ref)
                if child is None:
                    continue
                child_id = walk(child, item_id)
                if child.tag in {"BinProjectItem", "SmartBinProjectItem"}:
                    if child_id is not None:
                        child_bins.append(child_id)
                    continue
                sequence_id, media = _project_item_source(child, graph)
                if sequence_id in sequence_ids:
                    child_sequences.append(sequence_id)
                elif media is not None:
                    asset_id = _stable_object_id(media)
                    if not asset_id:
                        warnings.append(
                            f"Project item {item_name(child)!r} points to media without an identifier"
                        )
                        continue
                    path = media.findtext("FilePath") or media.findtext("ActualMediaFilePath")
                    if path and path.strip().isdigit():
                        continue
                    if asset_id:
                        if asset_id not in media_by_id:
                            media_by_id[asset_id] = _media_asset(media, graph, item_name(child), warnings)
                        child_assets.append(asset_id)
        bins.append(
            ProjectBin(
                id=item_id,
                name=name,
                parent_id=parent_id,
                asset_ids=tuple(child_assets),
                sequence_ids=tuple(child_sequences),
                bin_ids=tuple(child_bins),
            )
        )
        return item_id

    walk(root_item, None)
    return bins


def _project_item_source(
    item: ET.Element,
    graph: _ObjectGraph,
) -> tuple[str | None, ET.Element | None]:
    master = graph.resolve(item.find("MasterClip"))
    if master is None:
        return None, None
    for clip_ref in master.findall("Clips/Clip"):
        clip_holder = graph.resolve(clip_ref)
        core = None if clip_holder is None else clip_holder.find("Clip")
        if core is None:
            continue
        sequence_ref = core.find("Source/SequenceSource/Sequence")
        source = graph.resolve(core.find("Source")) if sequence_ref is None else None
        if sequence_ref is None and source is not None:
            sequence_ref = source.find("SequenceSource/Sequence")
        if sequence_ref is not None:
            target = graph.resolve(sequence_ref)
            if target is not None:
                return target.get("ObjectUID"), None
        media = None if source is None else graph.resolve(source.find("MediaSource/Media"))
        if media is not None:
            return None, media
    return None, None


def _time_from_ticks(text: str | None) -> Time | None:
    value = _integer(text)
    if value is None:
        return None
    return Time(Fraction(value), Fraction(TICKS_PER_SECOND))


def _stable_object_id(element: ET.Element) -> str:
    return element.get("ObjectUID") or element.get("ObjectID") or ""


def _media_path(media: ET.Element) -> str | None:
    path = media.findtext("FilePath") or media.findtext("ActualMediaFilePath")
    if path and path.strip().isdigit():
        return None
    return path[2:] if path and path.startswith("///") else path


def _collect_source_media(root: ET.Element, graph: _ObjectGraph, assets: dict[str, MediaAsset],
                          warnings: list[str]) -> None:
    """Include sources outside visible bins and attach proxies by explicit object reference."""
    for source in root:
        if source.tag not in {"AudioMediaSource", "VideoMediaSource"}:
            continue
        media = graph.resolve(source.find("MediaSource/Media"))
        if media is None:
            continue
        asset_id = _stable_object_id(media)
        if asset_id not in assets:
            path = _media_path(media)
            if not path or media.findtext("IsProxy") in {"1", "true"}:
                continue
            name = media.findtext("Title") or _basename(path) or asset_id
            assets[asset_id] = _media_asset(media, graph, name, warnings)
        references = [(source.find("MediaSource/Content/ProxyMedia"), None, None)]
        for item in source.findall("MediaSource/Content/AudioProxies/AudioProxyItem"):
            mapping = graph.resolve(item)
            if mapping is not None:
                references.append((mapping.find("ProxyMedia"), _integer(mapping.findtext("OriginalSecondaryIndex")),
                                   _integer(mapping.findtext("ProxyStreamIndex"))))
        for reference, original_index, stream_index in references:
            proxy = graph.resolve(reference)
            if proxy is None:
                continue
            attached = MediaProxy(_stable_object_id(proxy), _media_path(proxy), original_index, stream_index)
            asset = assets[asset_id]
            if attached not in asset.proxies:
                assets[asset_id] = replace(asset, proxies=(*asset.proxies, attached))


def _recording_channels(root, assets, sequences, warnings):
    recordings = {}
    for media in root.findall('Media'):
        asset = assets.get(_stable_object_id(media))
        if not asset or not asset.path or not asset.path.lower().endswith(('.wav', '.bwf')):
            continue
        key = (asset.path, media.findtext('FileKey'), asset.audio_sample_rate, asset.audio_frame_count)
        stream = _integer(media.findtext('StreamNumber', '0'))
        recordings.setdefault(key, []).append((stream, asset))
    labels = {}
    for sequence in sequences:
        for track in sequence.tracks:
            if track.kind != 'audio':
                continue
            for clip in track.clips:
                asset = assets.get(clip.media_id)
                name = (clip.instance_name or '').strip()
                if asset and name and name not in (asset.name, _basename(asset.path)):
                    labels.setdefault(asset.id, set()).add(name)
    for entries in recordings.values():
        indices = {index for index, asset in entries}
        if len(indices) < 2 or any(asset.audio_channel_count != 1 for index, asset in entries):
            continue
        if indices != set(range(len(indices))) or len(indices) > 64:
            warnings.append('Incomplete WAV stream inventory; physical channel names could not be assigned.')
            continue
        candidates = [set() for index in indices]
        for index, asset in entries:
            candidates[index].update(labels.get(asset.id, ()))
        names = tuple(next(iter(values)) if len(values) == 1 else '' for values in candidates)
        if any(len(values) > 1 for values in candidates):
            warnings.append('Conflicting WAV channel names; kept individual clip names instead.')
        for index, asset in entries:
            assets[asset.id] = replace(asset, recording_channel_index=index, audio_channel_names=names,
                                       audio_channel_count=len(names))


def _stream_count(stream: ET.Element | None) -> int | None:
    if stream is None:
        return None
    duration = _integer(stream.findtext("Duration"))
    period = _integer(stream.findtext("FrameRate"))
    if duration is None or duration <= 0 or not period or period < 0 or duration % period:
        return None
    return duration // period


def _media_asset(
    media: ET.Element,
    graph: _ObjectGraph,
    name: str,
    warnings: list[str],
) -> MediaAsset:
    path = _media_path(media)
    video_stream = graph.resolve(media.find("VideoStream"))
    frame_ticks = (
        None
        if video_stream is None
        else _integer(video_stream.findtext("FrameRate"))
    )
    video_frame_rate = (
        Fraction(TICKS_PER_SECOND, frame_ticks)
        if frame_ticks is not None and frame_ticks > 0
        else None
    )
    dimensions = (
        None
        if video_stream is None
        else _parse_rectangle(video_stream.findtext("FrameRect"))
    )
    audio_stream = graph.resolve(media.find("AudioStream"))
    audio_frame_ticks = (
        None
        if audio_stream is None
        else _integer(audio_stream.findtext("FrameRate"))
    )
    sample_rate = None
    if audio_frame_ticks is not None and audio_frame_ticks > 0:
        sample_rate_fraction = Fraction(TICKS_PER_SECOND, audio_frame_ticks)
        if sample_rate_fraction.denominator == 1:
            sample_rate = sample_rate_fraction.numerator
        else:
            warnings.append(
                f"Media {name!r} has an audio sample rate that cannot be represented as an integer"
            )
    audio_channels: tuple[AudioChannel, ...] = ()
    audio_layout = None if audio_stream is None else audio_stream.findtext("AudioChannelLayout")
    if audio_layout:
        labels = _parse_audio_channel_labels(
            audio_layout, warnings, f"Media {name!r}"
        )
        audio_channels = tuple(
            AudioChannel(index=index, name=label)
            for index, label in enumerate(labels)
        )
    use_alternate = media.findtext("UseAlternateStart") in {"1", "true"}
    start = _time_from_ticks(media.findtext("AlternateStart" if use_alternate else "Start"))
    samples = _stream_count(audio_stream)
    if samples is None and sample_rate and video_stream is not None and audio_stream is not None:
        duration = _integer(audio_stream.findtext('Duration'))
        if duration and duration > 0 and duration == _integer(video_stream.findtext('Duration')):
            samples = round(Fraction(duration, audio_frame_ticks)) or None
            warnings.append(f'Media {name!r}: shared A/V duration rounded to nearest audio sample')
    return MediaAsset(
        id=_stable_object_id(media),
        start_time=start.seconds if start is not None else None,
        frame_count=_stream_count(video_stream),
        audio_frame_count=samples,
        name=name,
        path=path,
        video_frame_rate=video_frame_rate,
        width=None if dimensions is None else dimensions[0],
        height=None if dimensions is None else dimensions[1],
        audio_channels=audio_channels,
        audio_channel_count=len(audio_channels) or None,
        audio_sample_rate=sample_rate,
    )


def _parse_audio_channel_labels(
    raw: str | None,
    warnings: list[str],
    context: str,
) -> tuple[str | None, ...]:
    if not raw:
        return ()
    try:
        layout_data = json.loads(raw)
        if not isinstance(layout_data, list):
            raise ValueError("audio channel layout is not a list")
        labels: list[str | None] = []
        for channel in layout_data:
            if not isinstance(channel, dict):
                raise ValueError("audio channel entry is not an object")
            label = channel.get("channellabel")
            labels.append(None if label is None else str(label))
        return tuple(labels)
    except (json.JSONDecodeError, TypeError, ValueError):
        warnings.append(f"{context} has an unreadable audio channel layout")
        return ()


def _generator_kind(name: str) -> ClipKind:
    normalized = name.casefold()
    if "adjustment layer" in normalized:
        return ClipKind.ADJUSTMENT
    return ClipKind.GENERATOR


def _basename(path: str | None) -> str | None:
    if path is None:
        return None
    windows_path = PureWindowsPath(path)
    if windows_path.drive:
        return windows_path.name
    return Path(path).name


def _integer(value: str | None, default: int | None = None) -> int | None:
    if value is None or not value.strip():
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _parse_rectangle(value: str | None) -> tuple[int, int] | None:
    if value is None:
        return None
    parts = value.split(",")
    if len(parts) != 4:
        return None
    try:
        width, height = int(parts[2]), int(parts[3])
    except ValueError:
        return None
    return (width, height) if width > 0 and height > 0 else None
