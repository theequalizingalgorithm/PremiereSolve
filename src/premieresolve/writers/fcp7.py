from __future__ import annotations

from fractions import Fraction
import hashlib
import os
from pathlib import Path, PureWindowsPath
import re
import xml.etree.ElementTree as ET

from premieresolve.converters.report import (
    ConversionIssue,
    ConversionReport,
    IssueSeverity,
)
from premieresolve.model import (
    Clip,
    ClipKind,
    Marker,
    Project,
    Sequence,
    Time,
)
from premieresolve.validation import validate_project
from premieresolve.writers.resolve_transitions import placement


def write_fcp7_xml(
    project: Project,
    output_path: str | Path,
    *,
    source_warnings: tuple[str, ...] = (),
    allow_lossy: bool = False,
) -> ConversionReport:
    """Write supported editorial structure as Final Cut Pro 7 XML.

    This is an interchange export, not a native Resolve DRP/DRT writer.
    Unsupported mappings stop output unless the caller explicitly opts into
    lossy conversion.
    """
    destination = Path(output_path)
    report = ConversionReport(
        source_format=project.native_format or "shared-model",
        target_format="fcp7-xml",
    )
    for warning in source_warnings:
        _add_issue(
            report,
            IssueSeverity.UNSUPPORTED,
            "source-data-not-decoded",
            warning,
        )
    for issue in validate_project(project).errors:
        _add_issue(report, IssueSeverity.ERROR, issue.code, issue.message, issue.path)
    if not any(sequence.is_editorial for sequence in project.sequences):
        _add_issue(
            report,
            IssueSeverity.ERROR,
            "no-sequences",
            "The source project has no readable editorial sequences",
        )
    if project.bins:
        _add_issue(
            report,
            IssueSeverity.LOSS,
            "project-bins-not-exported",
            "FCP7 XML output does not preserve the source project-bin hierarchy",
        )
    if project.markers:
        _add_issue(
            report,
            IssueSeverity.LOSS,
            "project-markers-not-exported",
            "Project-level markers are not represented in this FCP7 export",
        )
    if project.sync_groups:
        _add_issue(
            report,
            IssueSeverity.LOSS,
            "sync-groups-not-exported",
            "Source synchronization groups are not represented in this FCP7 export",
        )
    if any(asset.audio_source_references for asset in project.assets):
        _add_issue(
            report,
            IssueSeverity.UNSUPPORTED,
            "custom-audio-references-not-exported",
            "Custom camera-audio source references and native sample offsets are not exported",
        )
    if destination.exists():
        _add_issue(
            report,
            IssueSeverity.ERROR,
            "output-exists",
            f"Refusing to overwrite existing output: {destination}",
        )
    if report.blocked(allow_lossy):
        return report

    root = ET.Element("xmeml", {"version": "5"})
    file_nodes: dict[str, ET.Element] = {}
    sequence_nodes: set[str] = set()
    for sequence_index, sequence in enumerate(project.sequences):
        if sequence.is_compound:
            continue
        _write_sequence(
            root,
            sequence,
            sequence_index,
            project,
            file_nodes,
            sequence_nodes,
            (),
            report,
        )
    if report.blocked(allow_lossy):
        return report

    ET.indent(root, space="  ")
    payload = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n'
        + ET.tostring(root, encoding="utf-8")
    )
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as stream:
            try:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            except OSError:
                stream.close()
                destination.unlink(missing_ok=True)
                raise
    except OSError as exc:
        _add_issue(
            report,
            IssueSeverity.ERROR,
            "output-write-failed",
            f"Could not write FCP7 XML output: {exc}",
        )
        return report

    report.output_path = str(destination)
    return report


def _write_sequence(
    root: ET.Element,
    sequence: Sequence,
    sequence_index: int,
    project: Project,
    file_nodes: dict[str, ET.Element],
    sequence_nodes: set[str],
    ancestors: tuple[str, ...],
    report: ConversionReport,
) -> None:
    location = f"sequences[{sequence_index}]"
    if sequence.is_multicam:
        _add_issue(
            report,
            IssueSeverity.UNSUPPORTED,
            "multicam-sequence-not-exported",
            f"Multicam sequence {sequence.name!r} cannot be represented faithfully",
            location,
        )
        return
    sequence_xml_id = f"sequence-{sequence_index + 1}"
    if sequence.id in sequence_nodes:
        ET.SubElement(root, "sequence", {"id": sequence_xml_id})
        return
    sequence_nodes.add(sequence.id)
    ancestors = (*ancestors, sequence.id)
    if sequence.zero_point is not None and sequence.zero_point.seconds != 0 and not sequence.start_timecode:
        _add_issue(
            report,
            IssueSeverity.LOSS,
            "sequence-zero-point-not-exported",
            f"Sequence timecode zero point for {sequence.name!r} is not mapped",
            location,
        )
    if sequence.record_origin is not None and sequence.record_origin.seconds != 0:
        _add_issue(
            report,
            IssueSeverity.LOSS,
            "sequence-record-origin-not-exported",
            f"The original timeline origin for {sequence.name!r} is not written as timecode",
            location,
        )
    if not _valid_fcp_rate(sequence.frame_rate):
        _add_issue(
            report,
            IssueSeverity.UNSUPPORTED,
            "unsupported-frame-rate",
            f"FCP7 XML frame-rate representation is not validated for {sequence.frame_rate}",
            location,
        )

    sequence_node = ET.SubElement(root, "sequence", {"id": sequence_xml_id})
    _text(sequence_node, "name", sequence.name)
    sequence_rate = _rate(sequence.frame_rate)
    sequence_rate_node = ET.SubElement(sequence_node, "rate")
    _write_rate(sequence_rate_node, sequence_rate)
    sequence_end = max(
        (
            clip.record_end.in_rate(sequence.frame_rate)
            for track in sequence.tracks
            for clip in track.clips
        ),
        default=Fraction(0),
    )
    sequence_duration = _frame_number(
        sequence_end,
        report,
        "sequence-duration-quantized",
        f"Sequence {sequence.name!r} duration is not on an exact frame boundary",
        location,
    )
    _text(sequence_node, "duration", str(sequence_duration))
    _write_timecode(sequence_node, sequence, location, report)
    for marker_index, marker in enumerate(sequence.markers):
        _write_marker(
            sequence_node,
            marker,
            sequence.frame_rate,
            f"{location}.markers[{marker_index}]",
            report,
        )
    media_node = ET.SubElement(sequence_node, "media")
    video_node = ET.SubElement(media_node, "video")
    format_node = ET.SubElement(video_node, "format")
    characteristics = ET.SubElement(format_node, "samplecharacteristics")
    _write_rate(ET.SubElement(characteristics, "rate"), sequence_rate)
    _text(characteristics, "width", str(sequence.width))
    _text(characteristics, "height", str(sequence.height))

    sequence_bus_ids = {
        track.output_bus_id for track in sequence.tracks if track.output_bus_id is not None
    }
    main_bus = next(
        (
            bus
            for bus in project.audio_buses
            if bus.kind == "main" and bus.id in sequence_bus_ids
        ),
        next((bus for bus in project.audio_buses if bus.kind == "main"), None),
    )
    has_audio_clips = any(
        track.kind.casefold() == "audio" and track.clips for track in sequence.tracks
    )
    audio_node: ET.Element | None = None
    if has_audio_clips:
        audio_node = ET.SubElement(media_node, "audio")
        if main_bus is None or not main_bus.channel_layout:
            _add_issue(
                report,
                IssueSeverity.LOSS,
                "audio-output-layout-unknown",
                f"Audio output layout for sequence {sequence.name!r} is not known",
                location,
            )
        else:
            _text(audio_node, "numOutputChannels", str(len(main_bus.channel_layout)))
        if main_bus is None or main_bus.sample_rate_hz is None:
            _add_issue(
                report,
                IssueSeverity.LOSS,
                "audio-output-rate-unknown",
                f"Audio output sample rate for sequence {sequence.name!r} is not known",
                location,
            )
        else:
            _text(audio_node, "samplerate", str(main_bus.sample_rate_hz))
    for kind, container in (("video", video_node), ("audio", audio_node)):
        if container is None:
            continue
        for track in sequence.tracks:
            if track.kind.casefold() not in {"video", "audio"}:
                _add_issue(
                    report,
                    IssueSeverity.UNSUPPORTED,
                    "track-kind-not-exported",
                    f"Track type {track.kind!r} is not supported",
                    f"{location}.tracks[{track.index}]",
                )
        tracks = [track for track in sequence.tracks if track.kind.casefold() == kind]
        for track_index, track in enumerate(tracks):
            track_node = ET.SubElement(container, "track")
            _text(track_node, "enabled", "TRUE" if track.enabled else "FALSE")
            _text(track_node, "locked", "FALSE")
            _text(track_node, "name", track.name or f"{kind.title()} {track_index + 1}")
            if track.muted or track.solo:
                _add_issue(
                    report,
                    IssueSeverity.LOSS,
                    "track-audio-state-not-exported",
                    f"Track mute/solo state is not preserved for {track.name or track.id!r}",
                    f"{location}.tracks[{track.index}]",
                )
            if track.output_bus_id is not None:
                _add_issue(
                    report,
                    IssueSeverity.LOSS,
                    "audio-bus-routing-not-exported",
                    f"Output bus routing for {track.name or track.id!r} is not mapped",
                    f"{location}.tracks[{track.index}]",
                )
            for clip_index, clip in enumerate(track.clips):
                clip_location = f"{location}.tracks[{track.index}].clips[{clip_index}]"
                if not _clip_supported(clip, project, report, clip_location):
                    continue
                if clip.kind is ClipKind.NESTED_SEQUENCE:
                    _write_nested_clip(
                        track_node, clip, sequence, project, clip_location,
                        file_nodes, sequence_nodes, ancestors, report,
                    )
                    continue
                _write_clip(
                    track_node,
                    clip,
                    track.kind.casefold(),
                    sequence,
                    project,
                    clip_location,
                    file_nodes,
                    report,
                )
            if track.transitions:
                _write_transitions(track_node, track, sequence.frame_rate, report)


def _write_transitions(node, track, rate, report):
    items = {item.get('id'): item for item in node.findall('clipitem')}
    for index, transition in enumerate(track.transitions):
        location = f'{track.id}.transitions[{index}]'
        try:
            spec = placement(transition, track, rate)
        except ValueError as exc:
            _add_issue(report, IssueSeverity.UNSUPPORTED, 'transition-not-exported', str(exc), location)
            continue
        sides = {param.name: str(param.value).casefold() in ('true', '1') for param in transition.parameters}
        neighbors = []
        for clip in track.clips:
            if clip.record_end.in_rate(rate) == spec.cut and sides.get('HasOutgoingClip', True):
                neighbors.append((items.get(f'clip-{_xml_id(clip.id)}'), 'end'))
            if clip.record_start.in_rate(rate) == spec.cut and sides.get('HasIncomingClip', True):
                neighbors.append((items.get(f'clip-{_xml_id(clip.id)}'), 'start'))
        if not neighbors or any(item is None for item, edge in neighbors):
            _add_issue(report, IssueSeverity.UNSUPPORTED, 'transition-missing-clip',
                       'Transition references an edit absent from the XML.', location)
            continue
        entry = ET.Element('transitionitem')
        _text(entry, 'start', str(spec.start))
        _text(entry, 'end', str(spec.start + spec.duration))
        _text(entry, 'alignment', ('start', 'end', 'center')[spec.alignment])
        _write_rate(ET.SubElement(entry, 'rate'), _rate(rate))
        effect = ET.SubElement(entry, 'effect')
        label = {'Cross Fade +3DB': 'Cross Fade (+3dB)', 'Cross Fade 0DB': 'Cross Fade (0dB)',
                 'Cross Fade -3DB': 'Cross Fade (-3dB)', 'Dip To Color Dissolve': 'Dip to Color Dissolve',
                 'Dip To White': 'Dip to Color Dissolve'}.get(spec.preset, spec.preset)
        _text(effect, 'name', label)
        _text(effect, 'effectid', label)
        _text(effect, 'effecttype', 'transition')
        _text(effect, 'mediatype', track.kind)
        if label == 'Dip to Color Dissolve':
            parameter = ET.SubElement(effect, 'parameter')
            _text(parameter, 'parameterid', 'color')
            _text(parameter, 'name', 'Color')
            color = ET.SubElement(parameter, 'value')
            _text(color, 'alpha', '255')
            for component in ('red', 'green', 'blue'):
                _text(color, component, '255' if spec.preset == 'Dip To White' else '0')
        incoming = next((item for item, edge in neighbors if edge == 'start'), None)
        offset = list(node).index(incoming) if incoming is not None else list(node).index(neighbors[0][0]) + 1
        node.insert(offset, entry)
        _add_issue(report, IssueSeverity.LOSS, 'transition-preset',
                   f'{transition.name} mapped to {label}; check alignment, handles and custom controls.', location)


def _clip_supported(
    clip: Clip,
    project: Project,
    report: ConversionReport,
    location: str,
) -> bool:
    if clip.kind is ClipKind.NESTED_SEQUENCE:
        target = next(
            (sequence for sequence in project.sequences if sequence.id == clip.nested_sequence_id),
            None,
        )
        if target is None or target.is_multicam:
            _add_issue(
                report,
                IssueSeverity.UNSUPPORTED,
                "nested-sequence-not-exported",
                f"Nested clip {clip.id!r} has no supported editorial sequence",
                location,
            )
            return False
    elif clip.kind is not ClipKind.MEDIA or clip.media_id is None:
        _add_issue(
            report,
            IssueSeverity.UNSUPPORTED,
            "non-media-clip-not-exported",
            f"{clip.kind.value} clip {clip.id!r} is not converted",
            location,
        )
        return False
    else:
        asset = next((item for item in project.assets if item.id == clip.media_id), None)
        if asset is None or not asset.path:
            _add_issue(
                report,
                IssueSeverity.UNSUPPORTED,
                "media-path-unavailable",
                f"Clip {clip.id!r} has no media path to export",
                location,
            )
            return False
        try:
            _path_url(asset.path)
        except ValueError as exc:
            _add_issue(
                report,
                IssueSeverity.UNSUPPORTED,
                "media-path-invalid",
                f"Media path for clip {clip.id!r} cannot be represented: {exc}",
                location,
            )
            return False
    if clip.effects or clip.transform is not None:
        _add_issue(
            report,
            IssueSeverity.LOSS,
            "clip-effects-not-exported",
            f"Effects or transform state on clip {clip.id!r} are not mapped",
            location,
        )
    if clip.audio_gain_db:
        _add_issue(report, IssueSeverity.LOSS, "clip-gain-not-exported",
                   f"Clip gain on {clip.id!r} is not mapped", location)
    if clip.audio_routing is not None or clip.selected_audio_channels or clip.sequence_output_channels:
        _add_issue(
            report,
            IssueSeverity.LOSS,
            "audio-routing-not-exported",
            f"Independent audio-channel routing on clip {clip.id!r} is not mapped",
            location,
        )
    return True


def _write_nested_clip(
    track_node: ET.Element,
    clip: Clip,
    sequence: Sequence,
    project: Project,
    location: str,
    file_nodes: dict[str, ET.Element],
    sequence_nodes: set[str],
    ancestors: tuple[str, ...],
    report: ConversionReport,
) -> None:
    target_index, target = next(
        (index, item)
        for index, item in enumerate(project.sequences)
        if item.id == clip.nested_sequence_id
    )
    if target.id in ancestors or len(ancestors) >= 64:
        _add_issue(
            report,
            IssueSeverity.ERROR,
            "nested-sequence-cycle-or-depth",
            f"Nested clip {clip.id!r} has a cycle or exceeds the supported nesting depth",
            location,
        )
        return
    _add_issue(
        report,
        IssueSeverity.LOSS,
        "nested-sequence-experimental",
        f"Nested XML for {clip.id!r} is experimental and has not been validated in an editor",
        location,
    )
    start = _frame_number(
        clip.record_start.in_rate(sequence.frame_rate), report, "timeline-time-quantized",
        f"Clip {clip.id!r} start is not on an exact sequence frame", location,
    )
    end = _frame_number(
        clip.record_end.in_rate(sequence.frame_rate), report, "timeline-time-quantized",
        f"Clip {clip.id!r} end is not on an exact sequence frame", location,
    )
    source_in_time = clip.source_in or Time(Fraction(0))
    source_out_time = clip.source_out or Time(
        source_in_time.seconds + clip.record_end.seconds - clip.record_start.seconds
    )
    if clip.source_in is None or clip.source_out is None:
        _add_issue(
            report, IssueSeverity.LOSS, "source-range-inferred",
            f"Source in/out for clip {clip.id!r} were incomplete; a default range was used",
            location,
        )
    _report_retiming(clip, source_in_time, source_out_time, location, report)
    source_in = _frame_number(
        source_in_time.in_rate(target.frame_rate), report, "source-time-quantized",
        f"Clip {clip.id!r} source in is not on an exact nested sequence frame", location,
    )
    source_out = _frame_number(
        source_out_time.in_rate(target.frame_rate), report, "source-time-quantized",
        f"Clip {clip.id!r} source out is not on an exact nested sequence frame", location,
    )
    if end <= start or source_out <= source_in:
        _add_issue(
            report, IssueSeverity.ERROR, "invalid-clip-range",
            f"Clip {clip.id!r} has an empty or negative exported time range", location,
        )
        return
    item = ET.SubElement(track_node, "clipitem", {"id": f"clip-{_xml_id(clip.id)}"})
    _text(item, "name", target.name)
    _text(item, "enabled", "TRUE" if clip.enabled else "FALSE")
    _text(item, "duration", str(source_out - source_in))
    _write_rate(ET.SubElement(item, "rate"), _rate(target.frame_rate))
    _text(item, "start", str(start))
    _text(item, "end", str(end))
    _text(item, "in", str(source_in))
    _text(item, "out", str(source_out))
    for marker_index, marker in enumerate(clip.markers):
        _write_marker(item, marker, target.frame_rate, f"{location}.markers[{marker_index}]", report)
    _write_sequence(
        item, target, target_index, project, file_nodes, sequence_nodes, ancestors, report
    )


def _report_retiming(
    clip: Clip, source_in: Time, source_out: Time, location: str, report: ConversionReport
) -> None:
    if clip.time_map or clip.time_map_error or source_out.seconds - source_in.seconds != clip.record_end.seconds - clip.record_start.seconds:
        _add_issue(
            report, IssueSeverity.LOSS, "clip-retiming-not-exported",
            f"Clip {clip.id!r} has retiming or different source and timeline durations; XML retiming is not mapped",
            location,
        )


def _write_clip(
    track_node: ET.Element,
    clip: Clip,
    kind: str,
    sequence: Sequence,
    project: Project,
    location: str,
    file_nodes: dict[str, ET.Element],
    report: ConversionReport,
) -> None:
    asset_id = clip.media_id
    if asset_id is None:
        return
    asset = next((item for item in project.assets if item.id == asset_id), None)
    if asset is None:
        return
    source_rate = asset.video_frame_rate or sequence.frame_rate
    if asset.video_frame_rate is None:
        _add_issue(
            report,
            IssueSeverity.LOSS,
            "media-rate-assumed",
            f"Source frame rate for {asset.name!r} is unknown; sequence rate was assumed",
            location,
        )
    elif not _valid_fcp_rate(source_rate):
        _add_issue(
            report,
            IssueSeverity.UNSUPPORTED,
            "unsupported-media-frame-rate",
            f"FCP7 XML frame-rate representation is not validated for {source_rate}",
            location,
        )

    start = _frame_number(
        clip.record_start.in_rate(sequence.frame_rate),
        report,
        "timeline-time-quantized",
        f"Clip {clip.id!r} start is not on an exact sequence frame",
        location,
    )
    end = _frame_number(
        clip.record_end.in_rate(sequence.frame_rate),
        report,
        "timeline-time-quantized",
        f"Clip {clip.id!r} end is not on an exact sequence frame",
        location,
    )
    source_in_time = clip.source_in or Time(Fraction(0))
    source_out_time = clip.source_out or Time(
        source_in_time.seconds + clip.record_end.seconds - clip.record_start.seconds
    )
    if clip.source_in is None or clip.source_out is None:
        _add_issue(
            report,
            IssueSeverity.LOSS,
            "source-range-inferred",
            f"Source in/out for clip {clip.id!r} were incomplete; a default range was used",
            location,
        )
    _report_retiming(clip, source_in_time, source_out_time, location, report)
    source_in = _frame_number(
        source_in_time.in_rate(source_rate),
        report,
        "source-time-quantized",
        f"Clip {clip.id!r} source in is not on an exact media frame",
        location,
    )
    source_out = _frame_number(
        source_out_time.in_rate(source_rate),
        report,
        "source-time-quantized",
        f"Clip {clip.id!r} source out is not on an exact media frame",
        location,
    )
    if end <= start or source_out <= source_in:
        _add_issue(
            report,
            IssueSeverity.ERROR,
            "invalid-clip-range",
            f"Clip {clip.id!r} has an empty or negative exported time range",
            location,
        )
        return

    item = ET.SubElement(
        track_node,
        "clipitem",
        {"id": f"clip-{_xml_id(clip.id)}"},
    )
    _text(item, "name", asset.name)
    _text(item, "enabled", "TRUE" if clip.enabled else "FALSE")
    _text(item, "duration", str(source_out - source_in))
    _write_rate(ET.SubElement(item, "rate"), _rate(source_rate))
    _text(item, "start", str(start))
    _text(item, "end", str(end))
    _text(item, "in", str(source_in))
    _text(item, "out", str(source_out))
    _text(item, "pixelaspectratio", "square")
    for marker_index, marker in enumerate(clip.markers):
        _write_marker(item, marker, source_rate, f"{location}.markers[{marker_index}]", report)
    file_ref = ET.SubElement(item, "file", {"id": f"file-{_xml_id(asset_id)}"})
    if asset_id not in file_nodes:
        file_nodes[asset_id] = file_ref
        file_rate = _rate(source_rate)
        _text(file_ref, "name", asset.name)
        _text(file_ref, "pathurl", _path_url(asset.path or ""))
        _write_rate(ET.SubElement(file_ref, "rate"), file_rate)
        _text(file_ref, "duration", str(max(source_out, 0)))
        file_media = ET.SubElement(file_ref, "media")
        if asset.width is not None and asset.height is not None:
            file_video = ET.SubElement(file_media, "video")
            sample = ET.SubElement(file_video, "samplecharacteristics")
            _write_rate(ET.SubElement(sample, "rate"), file_rate)
            _text(sample, "width", str(asset.width))
            _text(sample, "height", str(asset.height))
        elif kind == "video":
            _add_issue(
                report,
                IssueSeverity.LOSS,
                "source-dimensions-unknown",
                f"Video dimensions for {asset.name!r} are not known",
                location,
            )
        if asset.audio_channels:
            file_audio = ET.SubElement(file_media, "audio")
            _text(file_audio, "channelcount", str(len(asset.audio_channels)))
            if asset.audio_sample_rate is not None:
                _text(file_audio, "samplerate", str(asset.audio_sample_rate))
            else:
                _add_issue(
                    report,
                    IssueSeverity.LOSS,
                    "audio-sample-rate-unknown",
                    f"Audio sample rate for {asset.name!r} is not known",
                    location,
                )
        elif kind == "audio":
            _add_issue(
                report,
                IssueSeverity.LOSS,
                "audio-channel-count-unknown",
                f"Audio channel count for {asset.name!r} is not known",
                location,
            )
    else:
        file_ref.clear()
        file_ref.set("id", f"file-{_xml_id(asset_id)}")
        previous_duration = file_nodes[asset_id].find("duration")
        if previous_duration is not None:
            previous_duration_value = int(previous_duration.text or "0")
            previous_duration.text = str(max(previous_duration_value, source_out))


def _write_marker(
    parent: ET.Element,
    marker: Marker,
    rate: Fraction,
    location: str,
    report: ConversionReport,
) -> None:
    if (
        marker.native_type is not None
        or marker.location is not None
        or marker.target is not None
        or marker.custom_data is not None
    ):
        _add_issue(
            report,
            IssueSeverity.LOSS,
            "marker-native-metadata-not-exported",
            f"Native type/location/target/custom data for marker {marker.name!r} is not mapped",
            location,
        )
    marker_node = ET.SubElement(parent, "marker")
    _text(marker_node, "name", marker.name)
    _text(marker_node, "comment", marker.comment or "")
    marker_in = _frame_number(
        marker.time.in_rate(rate),
        report,
        "marker-time-quantized",
        f"Marker {marker.name!r} is not on an exact frame boundary",
        location,
    )
    _text(marker_node, "in", str(marker_in))
    if marker.duration is not None:
        marker_out = _frame_number(
            (marker.time.seconds + marker.duration.seconds) * rate,
            report,
            "marker-time-quantized",
            f"Marker {marker.name!r} end is not on an exact frame boundary",
            location,
        )
        _text(marker_node, "out", str(marker_out))
    if marker.color:
        _text(marker_node, "color", marker.color)


def _write_timecode(
    sequence_node: ET.Element,
    sequence: Sequence,
    location: str,
    report: ConversionReport,
) -> None:
    label = sequence.start_timecode if sequence.start_timecode is not None else "00:00:00:00"
    try:
        frame, drop_frame = _timecode_frame(label, sequence.frame_rate)
    except ValueError as exc:
        _add_issue(
            report,
            IssueSeverity.ERROR,
            "invalid-sequence-timecode",
            f"Sequence {sequence.name!r} has an invalid start timecode: {exc}",
            location,
        )
        return
    timecode = ET.SubElement(sequence_node, "timecode")
    rate = _rate(sequence.frame_rate)
    _write_rate(ET.SubElement(timecode, "rate"), rate)
    _text(timecode, "string", label)
    _text(timecode, "frame", str(frame))
    _text(timecode, "displayformat", "DF" if drop_frame else "NDF")


def _timecode_frame(label: str, rate: Fraction) -> tuple[int, bool]:
    match = re.fullmatch(r"([0-9]{2}):([0-9]{2}):([0-9]{2})([:;])([0-9]{2})", label)
    if match is None:
        raise ValueError(f"{label!r} must use HH:MM:SS:FF or HH:MM:SS;FF")
    hours, minutes, seconds, separator, frames = match.groups()
    hours, minutes, seconds, frames = map(int, (hours, minutes, seconds, frames))
    nominal = _rate(rate)[0]
    if hours > 23 or minutes > 59 or seconds > 59 or frames >= nominal:
        raise ValueError(f"{label!r} is out of range for {rate} fps")
    drop_frame = separator == ";"
    dropped_per_minute = {
        Fraction(30_000, 1_001): 2,
        Fraction(60_000, 1_001): 4,
    }.get(rate, 0)
    if drop_frame and not dropped_per_minute:
        raise ValueError(f"drop-frame timecode is not supported at {rate} fps")
    if drop_frame and minutes % 10 and seconds == 0 and frames < dropped_per_minute:
        raise ValueError(f"{label!r} is a skipped drop-frame label")
    total_minutes = hours * 60 + minutes
    result = ((hours * 3600 + minutes * 60 + seconds) * nominal) + frames
    if drop_frame:
        result -= dropped_per_minute * (total_minutes - total_minutes // 10)
    return result, drop_frame


def _rate(frame_rate: Fraction) -> tuple[int, bool]:
    nominal = max(1, (frame_rate.numerator * 2 + frame_rate.denominator) // (2 * frame_rate.denominator))
    return nominal, frame_rate != nominal


def _valid_fcp_rate(frame_rate: Fraction) -> bool:
    return frame_rate in {
        Fraction(24),
        Fraction(25),
        Fraction(30),
        Fraction(50),
        Fraction(60),
        Fraction(24_000, 1_001),
        Fraction(30_000, 1_001),
        Fraction(60_000, 1_001),
    }


def _write_rate(node: ET.Element, rate: tuple[int, bool]) -> None:
    timebase, ntsc = rate
    _text(node, "timebase", str(timebase))
    _text(node, "ntsc", "TRUE" if ntsc else "FALSE")


def _frame_number(
    value: Fraction,
    report: ConversionReport,
    code: str,
    message: str,
    location: str,
) -> int:
    if value.denominator == 1:
        return value.numerator
    _add_issue(report, IssueSeverity.LOSS, code, message, location)
    numerator, denominator = value.numerator, value.denominator
    if numerator >= 0:
        return (2 * numerator + denominator) // (2 * denominator)
    return -((2 * -numerator + denominator) // (2 * denominator))


def _path_url(path: str) -> str:
    windows_path = PureWindowsPath(path)
    if windows_path.drive:
        if not windows_path.is_absolute():
            raise ValueError(f"Media path is not absolute and requires relinking: {path!r}")
        return windows_path.as_uri()
    local_path = Path(path).expanduser()
    if not local_path.is_absolute():
        raise ValueError(f"Media path is not absolute and requires relinking: {path!r}")
    return local_path.resolve().as_uri()


def _xml_id(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def _text(parent: ET.Element, tag: str, value: str) -> ET.Element:
    child = ET.SubElement(parent, tag)
    child.text = value
    return child


def _add_issue(
    report: ConversionReport,
    severity: IssueSeverity,
    code: str,
    message: str,
    location: str | None = None,
) -> None:
    issue = ConversionIssue(severity, code, message, location)
    if issue not in report.issues:
        report.issues.append(issue)


