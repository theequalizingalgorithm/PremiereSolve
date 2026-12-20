"""Source signal paths, independent of any destination's mixer or angle format."""
from dataclasses import asdict, dataclass
from fractions import Fraction

from premieresolve.model import Clip, Project, Sequence


def speaker_layout(labels):
    roles = tuple(label.strip().upper() for label in labels)
    if len(set(roles)) != len(roles):
        return None
    if set(roles) == {'L', 'R', 'C', 'LFE', 'LS', 'RS'}:
        return '5.1'
    if set(roles) == {'L', 'R', 'C', 'LFE', 'LS', 'RS', 'LRS', 'RRS'}:
        return '7.1'
    return None


@dataclass(frozen=True, slots=True)
class Contribution:
    track: int
    channel: int
    clip_id: str | None
    start: Fraction
    end: Fraction
    mode: str
    inactive: str | None = None


@dataclass(frozen=True, slots=True)
class OutputRoute:
    output: int
    contributors: tuple[Contribution, ...]
    unresolved: tuple[str, ...]
    unpatched: bool = False

    @property
    def status(self):
        if self.unresolved:
            return 'unresolved'
        if self.unpatched:
            return 'declared-unpatched'
        if not self.contributors:
            return 'unassigned'
        active = [item for item in self.contributors if not item.inactive]
        if not active:
            return 'inactive'
        if all(item.mode == 'empty' for item in active):
            return 'explicit-empty-track'
        return 'routed'

    def inventory(self):
        return dict(output=self.output, status=self.status, unresolved=self.unresolved, contributors=[
            dict(asdict(item), start=str(item.start), end=str(item.end)) for item in self.contributors])


def trace_output(sequence: Sequence, cut: Clip, output: int) -> OutputRoute:
    if cut.source_in is None or cut.source_out is None or cut.time_map or cut.time_map_error:
        return OutputRoute(output, (), ('unknown time domain',))
    start, end = cut.source_in.seconds, cut.source_out.seconds
    if start >= end:
        return OutputRoute(output, (), ('unknown time domain',))
    tracks = [track for track in sequence.tracks if track.kind == 'audio']
    solo = any(track.solo for track in tracks)
    contributions = []
    unknown = []
    for track in tracks:
        inactive = ('disabled track' if not track.enabled else 'muted track' if track.muted else
                    'other track soloed' if solo and not track.solo else None)
        matrix = track.direct_audio_matrix
        balance = track.static_balance
        direct = balance is None and {side for side, _ in matrix} != {0, 1}
        for item in track.clips or (None,):
            left = max(start, item.record_start.seconds) if item else start
            right = min(end, item.record_end.seconds) if item else end
            if right <= left:
                continue
            muted = inactive or ('disabled clip' if item and not item.enabled else None)
            if not matrix and item and not muted:
                unknown.append('missing matrix')
            for side, outputs in matrix:
                if output not in outputs or (not direct and balance == 1 - side):
                    continue
                if item is None:
                    if balance == .5 and matrix == ((0, (0,)), (1, (1,))) and not any(lane.clips for lane in tracks):
                        contributions.append(Contribution(track.index, side, None, left, right, 'empty', muted))
                        continue
                    if balance != side and not direct:
                        continue
                    channel, mode = (side if direct else 0), 'empty'
                else:
                    width = len(item.selected_audio_channels or item.sequence_output_channels)
                    if direct and side < width:
                        channel, mode = side, 'direct'
                    elif balance == .5 and width == 2:
                        channel, mode = side, 'stereo'
                    elif balance is not None and width == 1:
                        channel, mode = 0, 'hard-pan' if balance == side else 'mono'
                    else:
                        if not muted:
                            unknown.append('unknown channel layout or balance')
                        continue
                contributions.append(Contribution(track.index, channel, item.id if item else None,
                                                  left, right, mode, muted))
    unpatched = (not contributions and not unknown and bool(tracks)
                 and 0 <= output < (sequence.audio_output_count or 0)
                 and all(track.direct_audio_matrix and all(output not in destinations
                         for _, destinations in track.direct_audio_matrix) for track in tracks))
    return OutputRoute(output, tuple(contributions), tuple(dict.fromkeys(unknown)), unpatched)


def signal_graph(project: Project):
    """Link processing stages to the controls in the source inventory, not a rendered mix."""
    sequences = {sequence.id: sequence for sequence in project.sequences}
    sources = {source.id: source.sequence_id for source in project.multicam_sources}
    media = {asset.id: asset for asset in project.assets}
    bus_specs = {bus.id: bus for bus in project.audio_buses}
    nodes = []
    edges = []

    def node(key, stage, **properties):
        nodes.append(dict(id=key, stage=stage, **properties))
        return key

    def connect(source, target, **properties):
        edges.append(dict(source=source, target=target, **properties))

    def processing(owner, previous, effects):
        for index, effect in enumerate(effects):
            automation = [dict(parameter=param.name, parameter_id=param.parameter_id,
                               clock='source' if owner[0] == 'clip' else 'sequence',
                               keys=[dict(seconds=str(key.time.seconds), value=key.value,
                                          interpolation=key.interpolation) for key in param.keyframes])
                          for param in effect.parameters if param.keyframes]
            current = node((*owner, 'effect', index), 'effect', enabled=effect.enabled,
                           controls=[dict(parameter=param.name, parameter_id=param.parameter_id,
                                          initial=param.value, current=param.current_value, units=param.units)
                                     for param in effect.parameters],
                           automation=automation,
                           identifier=effect.native_identifier or effect.name)
            connect(previous, current)
            previous = current
        return previous

    for asset in project.assets:
        node(('media', asset.id), 'recording', stream_channel=asset.recording_channel_index,
             labels=asset.audio_channel_names, channels=asset.audio_channel_count,
             channel_layout=[asdict(channel) for channel in asset.audio_channels])
        for reference in asset.audio_source_references:
            if reference.media_id in media:
                connect(('media', reference.media_id), ('media', asset.id),
                        reference=asdict(reference))
    for sequence in project.sequences:
        master = node(('master', sequence.id), 'master')
        terminal = node(('output', sequence.id), 'sequence-output')
        connect(processing(master, master, sequence.master_audio_effects), terminal)
        buses = {}
        for track in sequence.tracks:
            if track.kind != 'audio':
                continue
            lane = node(('track', sequence.id, track.id), 'track', index=track.index,
                        enabled=track.enabled, muted=track.muted, solo=track.solo)
            patch = node((*lane, 'patch'), 'patch', matrix=track.direct_audio_matrix,
                         balance=track.static_balance, explicit=bool(track.direct_audio_matrix))
            connect(processing(lane, lane, track.audio_effects), patch)
            bus_id = track.output_bus_id
            if bus_id not in buses:
                spec = bus_specs.get(bus_id)
                bus = node(('bus', sequence.id, bus_id), 'bus', assigned=spec is not None,
                           layout=(speaker_layout(spec.channel_layout) or spec.layout_kind) if spec else None,
                           channels=spec.channel_layout if spec else ())
                buses[bus_id] = bus
                connect(bus, master, routing='master' if spec and spec.kind == 'main' else 'unresolved')
            spec = bus_specs.get(bus_id)
            layout = spec.channel_layout if spec else ()
            connect(patch, buses[bus_id], assignments=[dict(input=side, output=output,
                    label=layout[output] if 0 <= output < len(layout) else None)
                    for side, outputs in track.direct_audio_matrix for output in outputs])
            for clip in track.clips:
                child = clip.nested_sequence_id or sources.get(clip.multicam_source_id)
                source = ('output', child) if child in sequences else ('media', clip.media_id)
                selection = node(('clip', sequence.id, track.id, clip.id), 'selection', enabled=clip.enabled,
                                 record=[str(clip.record_start.seconds), str(clip.record_end.seconds)])
                if not child and clip.media_id not in media:
                    source = node((*selection, 'unknown'), 'unresolved-source')
                routes = [trace_output(sequences[child], clip, output).inventory()
                          for output in clip.sequence_output_channels] if child in sequences else []
                channels = clip.sequence_output_channels if child else clip.selected_audio_channels
                asset = media.get(clip.media_id)
                physical = channels if asset else ()
                if asset and asset.recording_channel_index is not None:
                    physical = (asset.recording_channel_index,) if channels == (0,) else ()
                connect(source, selection, channels=channels, physical_channels=physical,
                        source_seconds=[str(time.seconds) if time else None for time in (clip.source_in, clip.source_out)],
                        routes=routes, routing=asdict(clip.audio_routing) if clip.audio_routing else None)
                gain = node((*selection, 'gain'), 'clip-gain', db=clip.audio_gain_db)
                connect(selection, gain)
                connect(processing(selection, gain, clip.effects), lane)
    return dict(scope='source-routing', nodes=nodes, edges=edges)
