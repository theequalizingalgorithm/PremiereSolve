"""Independent Resolve 20 archive writer for editorial timelines and their sources."""
from collections import Counter
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
import re
import shutil
import struct
import tempfile
from uuid import uuid4
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED
import zlib

from premieresolve.converters.report import ConversionIssue, ConversionReport, IssueSeverity
from premieresolve.converters.resolve_plan import plan_resolve
from premieresolve.converters.resolve_audio import insert_blockers, map_clip_levels
from premieresolve.model import ClipKind, MediaAsset, Project, Sequence, Time
from premieresolve.readers.premiere import TICKS_PER_SECOND
from premieresolve.readers.resolve import read_resolve_project
from premieresolve.readers.resolve_audio import decode_selector_address, read_audio_selector_words
from premieresolve.writers.resolve_codec import dictionary, envelope, fields, locator, marker_blob, selector
from premieresolve.writers.resolve_codec import sequence_version, timeline_media
from premieresolve.writers.resolve_effects import compose_motion, filters, resolve_motion
from premieresolve.writers.resolve_grades import input_lut, lut_body
from premieresolve.writers.resolve_transitions import placement


class ResolveBlockers(ValueError):
    def __init__(self, errors):
        self.counts = Counter(reason for reason, identity in errors)
        self.details = [{'reason': reason, 'clip_id': identity} for reason, identity in errors]
        super().__init__('; '.join(f'{reason}: {count}' for reason, count in self.counts.items()))


def _id() -> str:
    return str(uuid4())


def _add(parent, tag, value=None):
    child = ET.SubElement(parent, tag)
    if value is not None:
        child.text = value.hex() if isinstance(value, bytes) else str(value)
    return child


def _populate(parent, **values):
    for tag, value in values.items():
        _add(parent, tag, value)


def _record(tag, identity=None, **values):
    node = ET.Element(tag, DbId=identity or _id())
    _populate(node, **values)
    return node


def _append(vector, child, *, first=False):
    element = ET.Element('Element')
    element.append(child)
    vector.insert(0 if first else len(vector), element)


def _rate(rate):
    return struct.pack('<dd', float(rate), 0)


def _project(name, sequence, handles, pool, master, gallery):
    settings = {2: sequence.width, 3: sequence.height, 8: 14, 28: 256, 29: 192}
    if sequence.frame_rate == Fraction(24000, 1001):
        settings.update({15: 46, 69: b'23.976'})
    elif sequence.frame_rate == Fraction(30000, 1001):
        settings[69] = b'29.97'
    metadata = dict(RenderCacheVersion=1, ProjectFeatures=3, ProjectDbMigrationState=3,
                    IsProjectAgeInMicroSecs=True, FusionSizingVersion=2)
    if gallery:
        metadata['GalleryRef'] = gallery
    root = _record('SM_Project', FieldsBlob=dictionary(**metadata), LockId=None, User=_id(),
                   Folder=None, UserId=-1, SysId=None, ProjectId=0, UpToDate='true',
                   OrigProjUpToDate='true', RevivalTaskSetID=-1, PlayHeadsSplitDisplay='false',
                   LastModTimeInSecs=0, UpgradeLockSysId=None, ProjectAgeInMs=0,
                   ProjectName=name, FolderMap=None, TimelineVec=None)
    vector = _add(root, 'TimelineHandleVec')
    for handle in handles:
        _add(vector, 'Element', handle)
    _add(root, 'CurrentTimelineIndex', 0)
    for tag, value in [('StreamCursor', 0), ('StreamId', 0), ('StreamPlayHead', 1),
                       ('StreamAdvance', 1), ('GangPlayHead', 1)]:
        _add(_add(root, tag + 'Vector'), 'Element', value)
    _populate(root, NumTotalStreams=1, NumPlayStreams=1, CurrentStreamId=0, PlayingStreamId=0, PlayHeadMode=68)
    config = dictionary(SetupBA=envelope(fields(settings), version=1))
    _add(root, 'CommonConfig').append(_record('SM_Config', FieldsBlob=config, User=None, ConfigId=0,
        UserId=0, ProjId=0, SsnId=0, Name='Converted.Cfg', LockSysId=None, DbSavedTime=0, MultiSysData=None))
    _populate(root, DeletedSsnList=None, IsADeliverableProject='false', DeliverableProjectEDLStr=None,
              DeliverableSessionName=None, NumReader=0,
              ClipInfoSeed=0, ReelSeed=0, EDLSeed=0, RenderTextEnabled='true', RenderTextGanged='true',
              RenderTextPrefixed='true', activeStereoLeftSession=None, activeStereoRightSession=None,
              IsAutoSave='false', ProjRef=None, Thumbnails=None)
    _add(root, 'MediaPool').append(_record('Sm2MediaPool', pool, FieldsBlob=dictionary(RootFolderRef=master),
                                          SmartFolderVec=None, StereoSource=2))
    _populate(root, ProjectVersion=15, GroupList=None)
    _add(root, 'GroupListObj').append(_record('Sm2GroupList', FieldsBlob=None, GroupList=None,
                                             LockSysId=None, DbSavedTime=0))
    _add(root, 'IsLiveCollaborationEnabled', 'false')
    lockables = _record('Sm2LockableBlobMap', FieldsBlob=None, LocableBlobSet=None)
    _append(lockables.find('LocableBlobSet'), _record('Sm2MediaPoolLockableBlob', FieldsBlob=None,
                                                     BlobOwner=pool, DbSavedTime=0))
    _add(root, 'LockableBlobMap').append(lockables)
    _add(root, 'PowerNodeList').append(_record('ListMgt::LmPowerNodeList', FieldsBlob=None,
                                             PowerNodes=None, LockSysId=None, DbSavedTime=0))
    _populate(root, Notes=None, FaceTaggingClipVec=None, FaceTaggingPeopleVec=None)
    return root


def _pool_item(tag, identity, name, folder, blob):
    return _record(tag, identity, FieldsBlob=blob, Name=name, MpFolder=folder,
                   UniqueMediaPoolItemId=_id(), MarkIn=None, MarkInVideo=None, MarkInAudio=None,
                   MarkOut=None, MarkOutVideo=None, MarkOutAudio=None, CurPlayheadPosition=0,
                   PinsBA=None, VirtualAudioTracksBA=None)


def _media(asset: MediaAsset, identity, folder, rate):
    path = locator(asset.path or '')
    base = fields({1: fields({6: 4})})
    video = asset.video_frame_rate is not None
    if video:
        if not (asset.width and asset.height and asset.frame_count and asset.frame_count > 0):
            raise ValueError(f'{asset.name}: missing source dimensions or frame count')
        blob = fields({1: fields({1: base, 2: struct.pack('>qq', 5, -1)})})
    else:
        blob = fields({1: base, 2: b'\x09' + struct.pack('<d', float(rate))})
    item = _pool_item('Sm2MpVideoClip' if video else 'Sm2MpAudioClip', identity,
                      asset.name, folder, envelope(blob))
    if video:
        size = struct.pack('>QQ', asset.width, asset.height)
        geometry = dictionary(UniqueId=_id(), DbType='BtGeometry', Resolution=size,
                              StoredResolution2=size, OutputResolution=size)
        time = dictionary(UniqueId=_id(), DbType='BtVideoTime', FrameRate=_rate(asset.video_frame_rate),
                          NumFrames=asset.frame_count, StartFrame=0)
        _populate(item, MatteVec=None, AudioSource='AUDIO_SOURCE_EMBEDDED', PTZRPresetType=0, SlateTC=-68719476737)
        _add(item, 'Video').append(_record('BtVideoInfo', FieldsBlob=None, Clip=path, Time=time,
            Geometry=geometry, Radiometry=None, Proxy=dictionary(UniqueId=_id(), DbType='BtVideoProxy'),
            VideoMetadata=dictionary(UniqueId=_id(), DbType='BtVideoMetadata'), MediaMetadata=None,
            Type='STANDARD_CLIP', Eye='SUB_TRACK_MONO'))
    if not video or asset.audio_sample_rate or asset.audio_channel_count or asset.audio_frame_count:
        if not (asset.audio_sample_rate and asset.audio_frame_count and asset.audio_frame_count > 0
                and asset.audio_channel_count and 0 < asset.audio_channel_count <= 64):
            raise ValueError(f'{asset.name}: incomplete audio channel metadata')
        track = dictionary(UniqueId=_id(), DbType='BtAudioTrack', IdxTrack=0,
                           StartTime=float(asset.start_time or 0), SampleRate=asset.audio_sample_rate,
                           NumChannels=asset.audio_channel_count, Duration=asset.audio_frame_count)
        _append(_add(item, 'EmbeddedAudioVec'), _record('BtAudioInfo', FieldsBlob=None,
                Clip=path, TracksBA=dictionary(**{'0': track}), MediaMetadata=None))
    return item


def _frames(value, rate):
    frames = value.in_rate(rate)
    if frames.denominator != 1 or frames < 0:
        raise ValueError('Only nonnegative whole-frame edit points are supported')
    return int(frames)


def _position(frames):
    whole, remainder = divmod(frames, 1)
    if not remainder:
        return whole
    return f'{whole}|{struct.pack("<d", float(remainder)).hex()}'


def _edit_frame(value, rate, audio):
    if not audio:
        return _frames(value, rate)
    if value.seconds < 0:
        raise ValueError('Negative audio edit point')
    return value.in_rate(rate)


def _timing(clip, asset, rate, audio):
    if clip.source_in is None or clip.source_out is None:
        raise ValueError(f'{clip.id}: missing source trim')
    start, end, trim, finish = (_edit_frame(value, rate, audio) for value in
                                (clip.record_start, clip.record_end, clip.source_in, clip.source_out))
    duration = end - start
    if duration <= 0 or finish != trim + duration:
        raise ValueError(f'{clip.id}: unsupported retime or invalid duration')
    if audio and clip.selected_audio_lane and clip.kind == ClipKind.MULTICAM:
        extent = asset.frame_count / asset.video_frame_rate
    elif audio:
        if not asset.audio_channel_count or not clip.selected_audio_channels or not asset.audio_frame_count:
            raise ValueError(f'{clip.id}: missing physical audio channel selection')
        if asset.audio_channel_count > 2 and len(clip.selected_audio_channels) != 1:
            raise ValueError(f'{clip.id}: expected one discrete audio channel')
        if any(not 0 <= channel < asset.audio_channel_count for channel in clip.selected_audio_channels):
            raise ValueError(f'{clip.id}: audio selection exceeds source channels')
        extent = Fraction(asset.audio_frame_count, asset.audio_sample_rate)
    else:
        if not asset.video_frame_rate or not asset.frame_count:
            raise ValueError(f'{clip.id}: missing video duration')
        extent = asset.frame_count / asset.video_frame_rate
    if clip.source_out.seconds > extent:
        raise ValueError(f'{clip.id}: trim exceeds the source duration')
    return start, duration, trim, extent


def _fit(sequence, asset):
    if asset and asset.width and asset.height:
        return min(sequence.width / asset.width, sequence.height / asset.height)
    return 1


def _clip(clip, asset, identity, sequence, origin, audio, clip_id, peers):
    rate = sequence.frame_rate
    fit = _fit(sequence, asset)
    start, duration, trim, extent = _timing(clip, asset, rate, audio)
    placement = {21: origin}
    if peers:
        placement[1] = dictionary(**{str(index): peer for index, peer in enumerate(peers)})
    metadata = {1: fields(placement), 4: 1}
    mapping = struct.pack('>Bd', 2, float(extent))
    if clip.kind == ClipKind.MULTICAM:
        metadata[3] = (clip.selected_audio_lane[0] if audio else clip.selected_video_angle).encode()
        mapping = struct.pack('>B5d', 2, float(extent), 0, float(extent), 0, float(extent))
    base = fields(metadata)
    payload = fields({1: base, 15: 4} if audio else {1: base, 2: struct.pack('>qq', 5, -1)})
    render = 'false' if audio else 'true'
    item = _record('Sm2TiAudioClip' if audio else 'Sm2TiVideoClip', clip_id, FieldsBlob=envelope(payload),
        PrettyType=None, Name=clip.instance_name or asset.name, Start=_position(start + origin), Duration=_position(duration),
        LinkedItemSync=None, WasDisbanded='false', MarkersBA=None, UiMemento=0, Flags=0 if clip.enabled else 2, PriorityIndex=0,
        EffectFiltersBA=filters(clip, rate, audio=audio, fit=fit), ImportExportMetadataBA=None, RenderTextEnabled=render, RenderTextGanged=render,
        RenderTextPrefixed=render, In=_position(trim), MixedFrameRateAlignment=0, MediaRef=identity,
        MediaStartTime=float(asset.start_time or 0), MediaFilePath=asset.path, MediaReelNumber=None,
        MediaFrameRate=_rate(rate if audio else asset.video_frame_rate), MediaTimemapBA=mapping, LastChangedTime=0,
        LastRenderedTime=0, IsMarkedForCaching='false', IsForceConformed='true', MatchConflictState=0,
        UseOppositeSrcForLeftEye='false', UseOppositeSrcForRightEye='false', RenderCacheBA=None)
    if audio:
        channels = (clip.selected_audio_lane[1],) if clip.selected_audio_lane else clip.selected_audio_channels
        _populate(item, VirtualAudioTrackBA=selector(channels,
                  discrete=(asset.audio_channel_count or 0) > 2), MediaTrackIdx=0)
    else:
        _populate(item, CurrentSelectorIdx=0, IsPreConformed='false', ThumbnailDirtyFlag='true')
    return item


def _generated(clip, rate, origin, identity, peers):
    start = _frames(clip.record_start, rate)
    duration = _frames(clip.record_end, rate) - start
    adjustment = clip.kind == ClipKind.ADJUSTMENT
    pretty = 'Adjustment Clip' if adjustment else 'Rich' if clip.kind == ClipKind.TITLE else 'Solid Color'
    placement = {21: origin}
    if peers:
        placement[1] = dictionary(**{str(index): peer for index, peer in enumerate(peers)})
    base = fields({1: fields(placement), 4: 1})
    payload = fields({1: base, 2: struct.pack('>qq', 6, -1)}) if adjustment else fields({1: fields(placement)})
    item = _record('Sm2TiVideoClip' if adjustment else 'Sm2TiGenerator', identity,
                   FieldsBlob=envelope(payload), PrettyType=pretty, Name=clip.instance_name or pretty,
                   Start=start + origin, Duration=duration, LinkedItemSync=None, WasDisbanded='false',
                   MarkersBA=None, UiMemento=0, Flags=0 if clip.enabled else 2, PriorityIndex=0,
                   EffectFiltersBA=filters(clip, rate), ImportExportMetadataBA=None,
                   RenderTextEnabled='true', RenderTextGanged='true', RenderTextPrefixed='true')
    if adjustment:
        trim = _frames(clip.source_in, rate) if clip.source_in else 0
        _populate(item, In=trim, MixedFrameRateAlignment=0, MediaRef=None, MediaStartTime=0,
                  MediaFilePath=None, MediaReelNumber=None, MediaFrameRate=_rate(rate),
                  MediaTimemapBA=struct.pack('>Bd', 2, float((trim + duration) / rate)),
                  LastChangedTime=0, LastRenderedTime=0, IsMarkedForCaching='false', IsForceConformed='true',
                  MatchConflictState=0, CurrentSelectorIdx=0, IsPreConformed='false', ThumbnailDirtyFlag='true')
    elif clip.kind == ClipKind.TITLE:
        _add(item, 'In', -duration)
    return item


def _reference(clip):
    return clip.media_id or clip.multicam_source_id or clip.nested_sequence_id


def _local_grade(item, sequence, name=None):
    kind = int(name is None)
    body = (sequence_version(sequence.width, sequence.height, 0) if name is None
            else lut_body(name, sequence.width, sequence.height))
    version = _record('ListMgt::LmVersion', FieldsBlob=None, Name='Version 1', HasCorrection=str(name is not None).lower(),
                      VerType=kind, ImplVersion=1, IncludedInRecording='true', FlatPassEnabled='false',
                      RGBAOutputEnabled='false', Body=body,
                      UseVersionClipProcParams='true')
    table = _record('ListMgt::LmVersionTable', FieldsBlob=dictionary(ActiveVersionType=0),
                    VerType=kind, pActive=version.get('DbId'))
    _append(_add(table, 'Locals'), version)
    _add(table, 'DbSavedTime', 0)
    wrapper = ET.Element('pLmVerTable')
    wrapper.append(table)
    item.insert(list(item).index(item.find('LastChangedTime')), wrapper)


def _transition(spec, origin):
    blob = None
    if spec.preset == 'Cross Fade 0DB':
        settings = struct.pack('<HH', 3, 1) + bytes(40)
        blob = envelope(fields({2: struct.pack('>I', len(settings)) + zlib.compress(settings)}))
    return _record('Sm2TiTransition', FieldsBlob=blob, PrettyType=spec.preset,
                   Name=spec.preset.replace('DB', ' dB'), Start=origin + spec.start, Duration=spec.duration,
                   LinkedItemSync=None, WasDisbanded='false', MarkersBA=None, UiMemento=0, Flags=0,
                   PriorityIndex=0, EffectFiltersBA=None, ImportExportMetadataBA=None,
                   RenderTextEnabled='true', RenderTextGanged='true', RenderTextPrefixed='true',
                   AlignmentType=spec.alignment, Position=spec.position)


def _timeline(sequence: Sequence, folder, assets, ids, groups, *, source=None):
    rate = sequence.frame_rate
    if rate not in (24, Fraction(24000, 1001), Fraction(30000, 1001)):
        raise ValueError('Resolve archive profile requires 24, 23.976 or 29.97 fps')
    origin = _frames(sequence.zero_point, rate) if sequence.zero_point else 0
    identity, handle, container_id = _id(), _id(), _id()
    container = _record('Sm2SequenceContainer', container_id, FieldsBlob=None)
    vectors = {kind: _add(container, kind.title() + 'TrackVec') for kind in ('video', 'audio')}
    clip_ids = {clip.id: _id() for track in sequence.tracks for clip in track.clips}
    if len(clip_ids) != sum(len(track.clips) for track in sequence.tracks):
        raise ValueError('Duplicate timeline clip identity')
    links = {}
    for group in groups:
        if clip_ids.keys().isdisjoint(group.member_ids):
            continue
        if not set(group.member_ids) <= clip_ids.keys():
            raise ValueError('Incomplete Premiere link group')
        for member in group.member_ids:
            if member in links:
                raise ValueError('Overlapping Premiere link groups')
            links[member] = [clip_ids[peer] for peer in group.member_ids if peer != member]
    length = 0
    for track in sorted(sequence.tracks, key=lambda item: item.index):
        if track.kind not in vectors or track.solo:
            raise ValueError(f'{track.id}: unsupported track kind or monitoring state')
        audio = track.kind == 'audio'
        widths = {1 if clip.selected_audio_lane else len(clip.selected_audio_channels) for clip in track.clips}
        if audio and not widths.issubset({1, 2}):
            raise ValueError(f'{track.id}: expected mono or stereo channel selections')
        metadata = {'NumLayers': 0}
        if source and sequence.is_multicam:
            metadata['AngleId'] = f'{source}:angle:{track.index}' if not audio else f'Audio {track.index + 1}'
        record = _record('Sm2TiTrack', FieldsBlob=dictionary(**metadata), Type=int(audio),
                         SubType=int(audio and widths == {1}), Flags=2 if track.muted or not track.enabled else 0,
                         Sequence=identity)
        items = _add(record, 'Items')
        transitions = sorted((placement(entry, track, rate) for entry in track.transitions),
                             key=lambda spec: spec.cut, reverse=True)
        for clip in track.clips:
            while transitions and transitions[-1].cut <= clip.record_start.in_rate(rate):
                _append(items, _transition(transitions.pop(), origin))
            key = _reference(clip)
            if not audio and clip.kind in (ClipKind.ADJUSTMENT, ClipKind.TITLE, ClipKind.GENERATOR):
                item = _generated(clip, rate, origin, clip_ids[clip.id], links.get(clip.id))
            elif key not in assets:
                raise ValueError(f'{clip.id}: expected direct media or a sequence source')
            else:
                item = _clip(clip, assets[key], ids[key], sequence, origin, audio, clip_ids[clip.id], links.get(clip.id))
            if not audio and clip.lut_names:
                _local_grade(item, sequence, clip.lut_names[0])
            _append(items, item)
            length = max(length, _edit_frame(clip.record_end, rate, audio))
        for spec in reversed(transitions):
            _append(items, _transition(spec, origin))
        _populate(record, FusionCompHolderItems=None, UserDefinedName=track.name, LayersVec=None)
        _append(vectors[track.kind], record)
    if not length and source:
        raise ValueError('A nonempty nested source is required')
    _populate(container, SubtitleTrackVec=None, GeometryTrackVec=None, DbSavedTime=0)
    extents = struct.pack('<dd', float(origin / rate), float(length / rate))
    if source:
        handle = ids[source]
        tag = 'Sm2MpMulticamClip' if sequence.is_multicam else 'Sm2MpCompoundClip'
        item = timeline = _pool_item(tag, handle, sequence.name, folder, None)
    else:
        pool_id = _id()
        item = _pool_item('Sm2MpTimelineClip', pool_id, sequence.name, folder, timeline_media(pool_id, extents))
        timeline = _record('Sm2Timeline', handle, FieldsBlob=None, Name=sequence.name, MpTimelineClip=item.get('DbId'))
    _populate(item, MatteVec=None, AudioSource='AUDIO_SOURCE_EMBEDDED', PTZRPresetType=0, SlateTC=-68719476737)
    metadata = dictionary(SeqRef=container_id, IsRenderCacheBAVersioned=True, FirstMainBusFormat=2,
                          DolbyVisionVersion=4)
    cache = struct.pack('>I', 36) + zlib.compress(struct.pack('<HH', 3, 1) + bytes(32))
    record = _record('Sm2Sequence', identity, FieldsBlob=metadata,
        UniqueSequenceId=_id(), MediaExtents=extents,
        FrameRate=_rate(rate), Resolution=struct.pack('>QQ', sequence.width, sequence.height),
        VideoTrackVec=None, AudioTrackVec=None, Parent=handle, LastChangedTime=0, RenderCacheBA=cache,
        AuxRenderCacheBA=cache, UIElementsState=None, NumOutputAudioChannels=2, OutputAudioGain=0,
        PinsBA=None, ImportExportMetadataBA=None, LockSysId=None, DbSavedTime=0)
    _local_grade(record, sequence)
    _add(timeline, 'Sequence').append(record)
    if not source:
        _populate(timeline, OfflineFrameOffset=0, PTZRPresetType=0, VideoStereoSource=0, Type=0,
                  ImportExportMetadataBA=None, EnableLTC='false', LTCSyncDelay=0, EnableAudio='false',
                  AudioSyncDelay=0, ModTimeInSecs=0, CreateTimeInSecs=0)
        _add(item, 'TimelineSharedHandle').append(timeline)
    _populate(item, VideoMetadata=dictionary(UniqueId=_id(), DbType='BtVideoMetadata'), MediaMetadata=None)
    return item, identity if source else handle, container


def _audio_lane(sequence, clip):
    if len(clip.sequence_output_channels) != 1:
        raise ValueError('Expected one multicam audio output')
    output, = clip.sequence_output_channels
    candidates = []
    for track in sequence.tracks:
        if track.kind != 'audio' or not track.clips or track.muted or not track.enabled:
            continue
        active = [item for item in track.clips if item.enabled and clip.source_in and clip.source_out
                  and item.record_start.seconds < clip.source_out.seconds and item.record_end.seconds > clip.source_in.seconds]
        if not active:
            continue
        if not track.direct_audio_matrix:
            raise ValueError('Missing multicam audio matrix')
        for channel, outputs in track.direct_audio_matrix:
            if output not in outputs or track.static_balance == 1 - channel:
                continue
            if track.static_balance is None or any(len(item.selected_audio_channels) != 1 for item in active):
                raise ValueError('Unresolved multicam audio balance or channel layout')
            candidates.append((f'Audio {track.index + 1}', 0))
    if len(candidates) != 1:
        raise ValueError('Ambiguous or unassigned multicam audio output')
    return candidates[0]


def _frame_markers(sequence, report):
    rate = sequence.frame_rate
    markers = []
    for marker in sequence.markers:
        position = marker.time.in_rate(rate)
        duration = marker.duration.in_rate(rate) if marker.duration else 1
        if position.denominator != 1 or duration.denominator != 1:
            report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'marker-time-quantized',
                f'Marker at frame {position} (duration {duration}) rounded to {round(position)} '
                f'(duration {max(1, round(duration))}).', sequence.id))
        markers.append(replace(marker, time=Time.at_rate(round(position), rate),
                               duration=Time.at_rate(max(1, round(duration)), rate)))
    return tuple(markers)


def _prepare_sources(project, root_ids, report):
    sources = {source.sequence_id: source.id for source in project.multicam_sources}
    if len(sources) != len(project.multicam_sources):
        raise ValueError('Multiple multicam masters share a sequence')
    nests = {clip.nested_sequence_id for item in project.sequences for track in item.tracks for clip in track.clips}
    dependencies = [item for item in project.sequences if item.id not in root_ids or item.id in nests]
    children = {sources.get(item.id, item.id): item for item in dependencies}
    if len(children) != len(dependencies) or children.keys() & {asset.id for asset in project.assets}:
        raise ValueError('Conflicting sequence and media identities')
    prepared = {}
    media = {**children, **{asset.id: asset for asset in project.assets}}
    errors = []
    for sequence in project.sequences:
        tracks = []
        errors.extend((reason, sequence.id) for reason in insert_blockers(sequence.master_audio_effects, 'master'))
        for track in sequence.tracks:
            clips = []
            errors.extend((reason, track.id) for reason in insert_blockers(track.audio_effects, 'track'))
            for index, transition in enumerate(track.transitions):
                location = f'{track.id}:transition:{index}'
                try:
                    spec = placement(transition, track, sequence.frame_rate)
                except ValueError as exc:
                    errors.append((str(exc), location))
                    continue
                report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'transition-preset',
                    f'{transition.name} → {spec.preset}, frames {spec.start}–{spec.start + spec.duration}, '
                    f'cut {spec.cut}. Verify preset, alignment, direction, color and curve in Resolve. '
                    'Custom controls are retained in the private inventory, not applied.', location))
            for clip in track.clips:
                if track.kind == 'audio':
                    errors.extend((reason, clip.id) for reason in insert_blockers(clip.effects, 'clip'))
                    try:
                        clip = map_clip_levels(clip)
                    except ValueError as exc:
                        errors.append((str(exc), clip.id))
                try:
                    if track.kind == 'video':
                        active = [effect for effect in clip.effects if effect.enabled]
                        motion = [effect for effect in active if effect.native_identifier in ('AE.ADBE Motion', 'AE.ADBE Geometry2')]
                        if len(motion) > 1:
                            source = sequence if clip.scale_to_frame_policy == 1 else media.get(_reference(clip))
                            clip = replace(clip, transform=compose_motion(motion, source, sequence))
                            report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'composed-motion',
                                'Fixed Motion and animated Transform combined into one editable position/zoom track.', clip.id))
                        if clip.transform and clip.source_in and clip.source_out and any(
                                not clip.source_in.seconds <= key.time.seconds <= clip.source_out.seconds
                                for axis in (*clip.transform.position, *clip.transform.scale) for key in axis.keyframes):
                            report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'trimmed-motion',
                                'Motion keys outside the edit are held or interpolated at the trim boundaries. '
                                'Original keys remain in the private inventory.', clip.id))
                        grades = [effect for effect in active if effect.native_identifier == 'AE.ADBE Lumetri']
                        names = tuple(name for effect in grades if (name := input_lut(effect)))
                        if len(names) > 1:
                            raise ValueError('Multiple Lumetri nodes require serial routing')
                        if names and clip.kind in (ClipKind.TITLE, ClipKind.GENERATOR):
                            raise ValueError('Unsupported generator grade')
                        clip = replace(clip, lut_names=names)
                        if names:
                            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'local-lut',
                                'Local LUT node written by filename. Verify LUT availability and color space in Resolve.', clip.id))
                    if clip.kind == ClipKind.MULTICAM:
                        child = children[clip.multicam_source_id]
                        if track.kind == 'audio':
                            clip = replace(clip, selected_audio_lane=_audio_lane(child, clip))
                        elif clip.selected_video_angle is None:
                            lanes = [lane for lane in child.tracks if lane.kind == 'video' and lane.clips]
                            if len(lanes) != 1:
                                raise ValueError('Missing multicam video angle')
                            clip = replace(clip, selected_video_angle=f'{clip.multicam_source_id}:angle:{lanes[0].index}')
                            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'sole-angle',
                                'No selected angle; used the only populated video lane.', clip.id))
                        elif not any(lane.kind == 'video' and clip.selected_video_angle ==
                                     f'{clip.multicam_source_id}:angle:{lane.index}' for lane in child.tracks):
                            raise ValueError('Missing multicam video angle')
                    elif clip.kind == ClipKind.NESTED_SEQUENCE:
                        if track.kind != 'video' or clip.nested_sequence_id not in children:
                            raise ValueError('Unresolved nested sequence output')
                    elif clip.kind == ClipKind.TITLE and clip.title_text and clip.title_text.strip():
                        report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'title-style',
                            'Editable text uses Resolve Rich styling, not the original graphic design.', clip.id))
                    elif clip.kind == ClipKind.ADJUSTMENT:
                        if any(effect.enabled and effect.native_identifier not in
                               ('AE.ADBE Motion', 'AE.ADBE Geometry2', 'AE.ADBE Lumetri') for effect in clip.effects):
                            raise ValueError('Unsupported adjustment effects')
                    elif clip.kind == ClipKind.GENERATOR and (clip.instance_name or '').casefold() in ('black video', 'solid color'):
                        report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'generator-color',
                            'Solid Color uses Resolve default color; verify the source color.', clip.id))
                    elif clip.kind != ClipKind.MEDIA:
                        raise ValueError(f'Unsupported {clip.kind.value} clip')
                except ValueError as exc:
                    errors.append((str(exc), clip.id))
                clips.append(clip)
            tracks.append(replace(track, clips=tuple(clips)))
        prepared[sequence.id] = replace(sequence, tracks=tuple(tracks), markers=_frame_markers(sequence, report))
    if errors:
        raise ResolveBlockers(errors)
    return [prepared[key] for key in root_ids], {key: prepared[item.id] for key, item in children.items()}


def _documents(project, roots, assets, full, children):
    pool, master = _id(), _id()
    gallery = _id() if full else None
    folders = {}
    locations = {}
    destinations = {}

    def folder(identity, name, parent, location):
        node = _record('Sm2MpFolder', identity, FieldsBlob=None, Name=name)
        if parent:
            _add(node, 'MpFolder', parent)
        _populate(node, UniqueMediaPoolItemId=_id(), MediaVec=None, MediaPool=pool,
                  Folded='true', ColorTag='FOLDER_COLOR_NONE', LockSysId=None, DbSavedTime=0)
        folders[location + '/MpFolder.xml'] = node
        locations[identity] = (location, node.find('MediaVec'))

    folder(master, 'Master', None, 'MediaPool/Master')
    timeline_folders = {}
    pending = list(project.bins) if full else []
    folder_ids = {item.id: _id() for item in pending}
    while pending:
        ready = [item for item in pending if not item.parent_id or folder_ids.get(item.parent_id) in locations]
        if not ready:
            raise ValueError('Unresolved or circular bin hierarchy')
        for item in ready:
            parent = folder_ids[item.parent_id] if item.parent_id else master
            identity = folder_ids[item.id]
            safe = re.sub(r'[/\\:\x00-\x1f]', '_', item.name)[:48]
            folder(identity, item.name, parent, f'{locations[parent][0]}/{len(folders)-1:03}_{safe}')
            for asset_id in item.asset_ids:
                if asset_id in destinations and destinations[asset_id] != identity:
                    raise ValueError('Multiple bin memberships require media aliases')
                destinations[asset_id] = identity
            for sequence_id in item.sequence_ids:
                timeline_folders[sequence_id] = identity
            pending.remove(item)
    ids = {key: _id() for key in assets}
    for key, asset in assets.items():
        destination = destinations.get(key, master)
        _append(locations[destination][1], _media(asset, ids[key], destination, roots[0].frame_rate))
    containers = {}
    references = dict(assets)
    for key, child in children.items():
        ids[key] = _id()
        length = max((_edit_frame(clip.record_end, child.frame_rate, track.kind == 'audio') for track in child.tracks
                      for clip in track.clips), default=0)
        references[key] = MediaAsset(key, child.name, video_frame_rate=child.frame_rate,
                                     width=child.width, height=child.height,
                                     frame_count=length, start_time=child.zero_point.seconds if child.zero_point else None)
    nested_ids = {}
    for key, child in children.items():
        destination = timeline_folders.get(child.id, master)
        item, identity, container = _timeline(child, destination, references, ids, project.sync_groups, source=key)
        _append(locations[destination][1], item)
        containers[f'SeqContainer/{container.get("DbId")}.xml'] = container
        nested_ids[key] = identity
    handles = []
    originals = {nested_ids[key]: child for key, child in children.items()}
    for sequence in roots:
        destination = timeline_folders.get(sequence.id, master)
        timeline, handle, container = _timeline(sequence, destination, references, ids, project.sync_groups)
        _append(locations[destination][1], timeline, first=not full)
        handles.append(handle)
        containers[f'SeqContainer/{container.get("DbId")}.xml'] = container
        originals[timeline.find('TimelineSharedHandle/Sm2Timeline/Sequence/Sm2Sequence').get('DbId')] = sequence
    name = project.name if full else roots[0].name
    documents = {'project.xml': _project(name, roots[0], handles, pool, master, gallery), **folders, **containers}
    blobs = documents['project.xml'].find('LockableBlobMap/Sm2LockableBlobMap/LocableBlobSet')
    for owner, item in originals.items():
        if item.markers:
            _append(blobs, _record('Sm2SequenceLockableBlob', FieldsBlob=marker_blob(item.markers, item.frame_rate),
                                   BlobOwner=owner, DbSavedTime=0))
    if full:
        documents['Gallery.xml'] = _record('Gallery::GyGallery', gallery, FieldsBlob=None,
                                          Views=None, MemoryView=None, LockSysId=None, DbSavedTime=0)
    return documents, ids, nested_ids, originals


def _edits(sequence, ids, nested_ids):
    def time_key(value, kind):
        return round(value.seconds * TICKS_PER_SECOND) if kind == 'audio' else value.seconds

    return [(track.kind, track.index, track.enabled and not track.muted, clip.enabled, clip.kind,
             (nested_ids if clip.nested_sequence_id else ids)[_reference(clip)] if _reference(clip) else None,
             (clip.title_text or '').replace('\r\n', '\r').replace('\n', '\r'),
             clip.selected_video_angle, clip.selected_audio_lane, time_key(clip.record_start, track.kind),
             time_key(clip.record_end, track.kind),
             time_key(clip.source_in, track.kind) if _reference(clip) and clip.source_in else None,
             time_key(clip.source_out, track.kind) if _reference(clip) and clip.source_out else None)
            for track in sorted(sequence.tracks, key=lambda item: (item.kind, item.index)) for clip in track.clips]


def _verify_track_records(path, originals, assets):
    expected = Counter()
    actual = Counter()
    expected_channels = {}
    actual_channels = {}
    for identity, sequence in originals.items():
        rate = sequence.frame_rate
        origin = _frames(sequence.zero_point, rate) if sequence.zero_point else 0
        for track in sequence.tracks:
            if track.kind == 'audio':
                for index, clip in enumerate(track.clips):
                    asset = assets.get(clip.media_id)
                    discrete = asset and (asset.audio_channel_count or 0) > 2
                    channels = (clip.selected_audio_lane[1],) if clip.selected_audio_lane else clip.selected_audio_channels
                    expected_channels[identity, track.index, index] = tuple(
                        (False, channel, 0) if discrete else (False, 0, channel) for channel in channels)
            for transition in track.transitions:
                spec = placement(transition, track, rate)
                expected[identity, track.kind, track.index, spec.preset, origin + spec.start,
                         spec.duration, spec.alignment, spec.position] += 1
    with ZipFile(path) as archive:
        for member in archive.namelist():
            if not member.startswith('SeqContainer/'):
                continue
            container = ET.fromstring(archive.read(member).replace(b'ListMgt::', b'ListMgt__'))
            for kind in ('video', 'audio'):
                for index, track in enumerate(container.findall(f'{kind.title()}TrackVec/Element/Sm2TiTrack')):
                    for slot, clip in enumerate(track.findall('Items/Element/Sm2TiAudioClip')):
                        words = read_audio_selector_words(clip.findtext('VirtualAudioTrackBA') or '')
                        actual_channels[track.findtext('Sequence'), index, slot] = tuple(map(decode_selector_address, words))
                    for item in track.findall('Items/Element/Sm2TiTransition'):
                        actual[track.findtext('Sequence'), kind, index, item.findtext('PrettyType'),
                               int(item.findtext('Start')), int(item.findtext('Duration')),
                               int(item.findtext('AlignmentType')), int(item.findtext('Position'))] += 1
    if actual != expected:
        raise ValueError('Resolve read-back changed transition placement or preset')
    if actual_channels != expected_channels:
        raise ValueError('Resolve read-back changed audio channel selections')


def _verify(path, originals, assets, ids, nested_ids):
    _verify_track_records(path, originals, assets)
    restored = read_resolve_project(path).project
    expected = {ids[key]: asset.path for key, asset in assets.items()}
    if {asset.id: asset.path for asset in restored.assets} != expected:
        raise ValueError('Resolve read-back changed source references or paths')
    recovered = {item.id: item for item in restored.sequences}
    if recovered.keys() != originals.keys() or len(recovered) != len(restored.sequences):
        raise ValueError('Resolve read-back changed the timeline inventory')
    actual_ids = {value: value for value in ids.values()}
    actual_nested = {value: value for value in nested_ids.values()}
    sources = {**assets, **{key: originals[identity] for key, identity in nested_ids.items()}}
    for identity, original in originals.items():
        result = recovered[identity]
        if result.is_editorial != (identity not in actual_nested):
            raise ValueError('Resolve read-back changed timeline role')
        if (not result or (result.name, result.frame_rate, result.width, result.height, result.is_multicam) !=
                (original.name, original.frame_rate, original.width, original.height, original.is_multicam)
                or _edits(result, actual_ids, actual_nested) != _edits(original, ids, nested_ids)):
            raise ValueError('Resolve read-back changed timeline settings, placements, angles or source trims')
        def video(sequence):
            return [clip for track in sorted(sequence.tracks, key=lambda item: item.index)
                    if track.kind == 'video' for clip in track.clips]

        def axes(transform):
            if not transform:
                return ()
            return tuple((axis.value, tuple((key.time.seconds, key.value) for key in axis.keyframes)
                          if len(axis.keyframes) > 1 else ()) for axis in (*transform.position, *transform.scale))

        for before, after in zip(video(original), video(result), strict=True):
            if before.lut_names != after.lut_names:
                raise ValueError('Resolve read-back changed a local LUT node')
            if before.kind not in (ClipKind.TITLE, ClipKind.GENERATOR):
                expected_motion = resolve_motion(before, _fit(original, sources.get(_reference(before))))
                if axes(expected_motion) != axes(after.transform):
                    raise ValueError('Resolve read-back changed position, scale or keyframe timing')
        def audio_levels(sequence):
            return [(clip.audio_gain_db, *(float(fade.in_rate(sequence.frame_rate)) if fade else 0
                                         for fade in (clip.fade_in, clip.fade_out)))
                    for track in sorted(sequence.tracks, key=lambda item: item.index)
                    if track.kind == 'audio' for clip in track.clips]

        if audio_levels(original) != audio_levels(result):
            raise ValueError('Resolve read-back changed audio gain or fade timing')
        def markers(item):
            return [(marker.time.seconds, marker.name, marker.comment or '', marker.custom_data,
                     max(1, marker.duration.in_rate(item.frame_rate)) if marker.duration else 1)
                    for marker in sorted(item.markers, key=lambda entry: entry.time.seconds)]
        if markers(result) != markers(original):
            raise ValueError('Resolve read-back changed timeline markers')


def write_resolve_project(project: Project, output: str | Path, *, source_warnings=(),
                          allow_lossy=False, timeline_id=None) -> ConversionReport:
    path = Path(output)
    target = path.suffix.lower().lstrip('.')
    if target not in ('drp', 'drt'):
        raise ValueError('Resolve output must have the matching .drp or .drt extension')
    plan = plan_resolve(project)
    candidates = [item for item in plan.timelines if timeline_id is None or item.editorial_id == timeline_id]
    if not candidates or (target == 'drt' and len(candidates) != 1) or (target == 'drp' and timeline_id is not None):
        raise ValueError('Resolve archive requires one editorial root')
    if target == 'drt' and set(candidates[0].sequence_ids) != {item.id for item in project.sequences}:
        raise ValueError('Resolve archive contains unrelated sequences')
    report = ConversionReport('prproj', target, writer_profile='resolve20-sequence-graph')
    roots, children = _prepare_sources(project, [item.editorial_id for item in candidates], report)
    for sequence in roots:
        if not any(track.clips for track in sequence.tracks):
            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'empty-timeline',
                'No placements were read. Verify the empty timeline against Premiere.', sequence.id))
    if any(item.frame_rate == Fraction(30000, 1001) for item in project.sequences):
        report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'resolve-frame-rate',
            'Verify 29.97 playback, project settings and timecode display in Resolve.'))
    required = set(candidates[0].media_ids)
    assets = {asset.id: asset for asset in project.assets if target == 'drp' or asset.id in required}
    report.issues.extend(ConversionIssue(IssueSeverity.WARNING, 'reader', text) for text in source_warnings)
    report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'resolve-import',
        'Structural check only. Verify import, relinking, playback and editability in Resolve.'))
    report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'resolve-limitations',
        'Motion maps position and scale with linear keys. Other effects, proxy attachments and mixing are not transferred. Unmapped marker colors use blue. '
        'Check A/V linking and channel assignments.'))
    if report.blocked(allow_lossy):
        return report
    try:
        documents, ids, nested_ids, originals = _documents(project, roots, assets, target == 'drp', children)
    except (struct.error, OverflowError) as exc:
        raise ValueError('Resolve metadata exceeds supported field sizes') from exc
    header = b'<?xml version="1.0" encoding="UTF-8"?>\n<!--DbAppVer="20.3.2.0009" DbPrjVer="15"-->\n'
    with tempfile.TemporaryDirectory() as directory:
        staged = Path(directory) / ('export.' + target)
        with ZipFile(staged, 'w', compression=ZIP_DEFLATED) as archive:
            for member, root in documents.items():
                archive.writestr(member, header + ET.tostring(root, encoding='utf-8'))
        _verify(staged, originals, assets, ids, nested_ids)
        with staged.open('rb') as source, path.open('xb') as destination:
            shutil.copyfileobj(source, destination)
    report.output_path = str(path)
    return report
