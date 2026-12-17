"""Independent Resolve 20 archive writer for editorial timelines and their sources."""
from collections import Counter
from dataclasses import replace
from datetime import datetime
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
from premieresolve.converters.resolve_audio import insert_blockers, map_clip_levels, review_insert
from premieresolve.model import ClipKind, MediaAsset, Project, Sequence, Time
from premieresolve.readers.premiere import TICKS_PER_SECOND
from premieresolve.readers.resolve import _effect_blocks, read_resolve_project
from premieresolve.readers.resolve_markers import _fields
from premieresolve.readers.resolve_audio import _audio_payload, _field_bytes
from premieresolve.readers.resolve_audio import decode_selector_address, read_audio_selector_words, read_keyed_dictionary
from premieresolve.writers.resolve_codec import dictionary, envelope, fields, locator, marker_blob, selector
from premieresolve.writers.resolve_codec import channel_vector, output_setup, sequence_setup, sequence_version, timeline_media
from premieresolve.writers.resolve_effects import compose_motion, filters, resolve_motion, static_rotation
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


def _gallery(identity):
    gallery = _record('Gallery::GyGallery', identity, FieldsBlob=None)
    view = _record('Gallery::GyView', FieldsBlob=dictionary(CreateTime=datetime.now()),
                   Stills=None, OneStillPerScene='false', TraceTimeline='false', SortType=0,
                   ViewName=None, LockSysId=None, DbSavedTime=0)
    _append(_add(gallery, 'Views'), view)
    memory = _record('Gallery::GyMemView', FieldsBlob=None)
    slots = _add(memory, 'Memories')
    for _ in range(26):
        _append(slots, _record('Gallery::GyStillRef', FieldsBlob=None, Label=None, TrackIdx=0,
                               SceneIdx=0, CreateTime=None, Type=0, MasterHint=None, Ref0=None, Ref1=None))
    _add(gallery, 'MemoryView').append(memory)
    _populate(gallery, LockSysId=None, DbSavedTime=0)
    return gallery


def _project(name, sequence, handles, pool, master, gallery):
    system_id = uuid4().hex[:12].upper()
    settings = {2: sequence.width, 3: sequence.height, 8: 14, 28: 256, 29: 192}
    for key in (43, 45):
        settings[key] = dictionary(UniqueId=_id(), ID=100, DbType='SmPTZRPreset')
    if sequence.frame_rate in (24, Fraction(24000, 1001)):
        settings[235] = output_setup(sequence.width, sequence.height, sequence.frame_rate)
    if sequence.frame_rate == 24:
        settings[69] = b'24'
    elif sequence.frame_rate == Fraction(24000, 1001):
        settings.update({15: 46, 69: b'23.976'})
    elif sequence.frame_rate == Fraction(30000, 1001):
        settings[69] = b'29.97'
    metadata = dict(TextRenderItemVecBA=None, GalleryRef=gallery or _id(), ProjectFeatures=3, ProjectDbMigrationState=3,
                    IsProjectAgeInMicroSecs=True, FusionSizingVersion=2)
    if gallery:
        metadata['RenderCacheVersion'] = 1
    root = _record('SM_Project', FieldsBlob=dictionary(**metadata), LockId=None, User=_id(),
                   Folder=None, UserId=-1, SysId=system_id, ProjectId=0, UpToDate='true',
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
    common = _record('SM_Config', FieldsBlob=config, User=None, ConfigId=0,
                     UserId=0, ProjId=0, SsnId=0, Name='Converted.Cfg', LockSysId=None, DbSavedTime=0)
    system_fields = None
    if not gallery:
        systems = struct.pack('>III', 1, 1, 24) + system_id.encode('utf-16-be') + bytes(4)
        data = envelope(fields({2: systems, 4: 1, 6: 0}), version=1)
        system_fields = dictionary(DataBA=data)
    _add(common, 'MultiSysData').append(_record('Sm2MultiSysData', FieldsBlob=system_fields,
                                                LockSysId=None, DbSavedTime=0))
    _add(root, 'CommonConfig').append(common)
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


def _source_timecode(asset):
    rate = asset.video_frame_rate
    frames = round((asset.start_time or 0) * rate)
    seconds, frame = divmod(frames, round(rate))
    minutes, second = divmod(seconds, 60)
    hour, minute = divmod(minutes, 60)
    return f'{hour % 24:02}:{minute:02}:{second:02}:{frame:02}'


def _media(asset: MediaAsset, identity, folder, rate):
    audio_id = _id()
    channel = asset.recording_channel_index
    name = asset.name
    base = fields({1: fields({6: 4})})
    video = asset.video_frame_rate is not None
    if channel is not None:
        if video or not asset.audio_sample_rate or not asset.audio_frame_count or not (
                0 <= channel < len(asset.audio_channel_names) == asset.audio_channel_count):
            raise ValueError(f'{name}: invalid recording channel metadata')
        label = asset.audio_channel_names[channel] or f'Channel {channel + 1}'
        name = f'{name} - {label}'
    groups = []
    if asset.audio_frame_count and asset.audio_sample_rate and 0 < (asset.audio_channel_count or 0) <= 64:
        count = asset.audio_channel_count
        if channel is not None:
            groups = [(channel,)]
        elif count <= 2:
            groups = [tuple(range(count))]
        else:
            groups = [(index,) for index in range(count)]
        extents = struct.pack('<dd', float(asset.start_time or 0), asset.audio_frame_count / asset.audio_sample_rate)
        outputs = {str(index): dictionary(MediaExtents=extents, ChannelVecBA=channel_vector(audio_id, indices))
                   for index, indices in enumerate(groups)}
        base += fields({5: dictionary(**outputs)})
    if video:
        if not (asset.width and asset.height and asset.frame_count and asset.frame_count > 0):
            raise ValueError(f'{asset.name}: missing source dimensions or frame count')
        blob = fields({1: fields({1: base, 2: struct.pack('>qq', 5, -1)})})
    else:
        blob = fields({1: base, 2: b'\x09' + struct.pack('<d', float(rate))})
    item = _pool_item('Sm2MpVideoClip' if video else 'Sm2MpAudioClip', identity,
                      name, folder, envelope(blob))
    if groups:
        tracks = {str(index): selector((index,), discrete=True) if len(groups) > 1 else selector(tuple(range(len(indices))))
                  for index, indices in enumerate(groups)}
        item.find('VirtualAudioTracksBA').text = dictionary(**tracks).hex()
    if video:
        size = struct.pack('>QQ', asset.width, asset.height)
        geometry = dictionary(UniqueId=_id(), DbType='BtGeometry', Resolution=size,
                              StoredResolution2=size, OutputResolution=size)
        time = dictionary(UniqueId=_id(), DbType='BtVideoTime', FrameRate=_rate(asset.video_frame_rate),
                          NumFrames=asset.frame_count, StartFrame=0, Timecode=_source_timecode(asset))
        _populate(item, MatteVec=None, AudioSource='AUDIO_SOURCE_EMBEDDED', PTZRPresetType=0, SlateTC=-68719476737)
        _add(item, 'Video').append(_record('BtVideoInfo', FieldsBlob=None,
            Clip=locator(asset.path or '', video_id=_id()), Time=time,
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
        _append(_add(item, 'EmbeddedAudioVec'), _record('BtAudioInfo', audio_id, FieldsBlob=None,
                Clip=locator(asset.path or '', embedded=video), TracksBA=dictionary(**{'0': track}), MediaMetadata=None))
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
    if audio and (clip.kind == ClipKind.NESTED_SEQUENCE or
                  (clip.selected_audio_lane and clip.kind == ClipKind.MULTICAM)):
        extent = asset.frame_count / asset.video_frame_rate
    elif audio:
        if asset.recording_channel_index is not None and clip.selected_audio_channels != (0,):
            raise ValueError(f'{clip.id}: invalid local channel on mono recording stream')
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


def _video_metadata(item):
    _populate(item, CurrentSelectorIdx=0, IsPreConformed='false',
              PreConformMediaExtents=bytes.fromhex('00000100000030c20000010000003042'), MediaMetadata=None)
    _add(item, 'Thumbnail').append(_record('BtThumnail', FieldsBlob=None, ImgWidth=-1, ImgHeight=-1, Buffer=None))
    _add(item, 'ThumbnailDirtyFlag', 'true')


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
    name = clip.instance_name or asset.name
    if audio and asset.recording_channel_index is not None and name == asset.name:
        name = asset.audio_channel_names[asset.recording_channel_index] or name
    item = _record('Sm2TiAudioClip' if audio else 'Sm2TiVideoClip', clip_id, FieldsBlob=envelope(payload),
        PrettyType=None, Name=name, Start=_position(start + origin), Duration=_position(duration),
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
                  discrete=(asset.audio_channel_count or 0) > 2), MediaTrackIdx=0, MediaMetadata=None)
    else:
        _video_metadata(item)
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
        _populate(item, In=trim, MixedFrameRateAlignment=0, MediaStartTime=0,
                  MediaFilePath=None, MediaReelNumber=None, MediaFrameRate=_rate(rate),
                  MediaTimemapBA=struct.pack('>Bd', 2, float((trim + duration) / rate)),
                  LastChangedTime=0, LastRenderedTime=0, IsMarkedForCaching='false', IsForceConformed='true',
                  MatchConflictState=0, UseOppositeSrcForLeftEye='false', UseOppositeSrcForRightEye='false',
                  RenderCacheBA=None)
        _video_metadata(item)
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


def _timeline(sequence: Sequence, folder, assets, ids, groups, *, source=None, selected_outputs=(), profile=None):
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
            if audio and not widths and any(track.static_balance == side and output in selected_outputs
                                            for side, destinations in track.direct_audio_matrix for output in destinations):
                widths = {1}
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
    output_count = 2
    if source:
        handle = ids[source]
        tag = 'Sm2MpMulticamClip' if sequence.is_multicam else 'Sm2MpCompoundClip'
        if sequence.is_multicam:
            outputs = {output for track in sequence.tracks if track.kind == 'audio' and track.clips
                       for side, destinations in track.direct_audio_matrix if track.static_balance != 1 - side
                       for output in destinations}
            outputs.update(selected_outputs)
            output_count = max(outputs, default=1) + 1
        blob = timeline_media(handle, extents, output_count if sequence.is_multicam else None)
        item = timeline = _pool_item(tag, handle, sequence.name, folder, blob)
        if sequence.is_multicam:
            item.find('VirtualAudioTracksBA').text = dictionary(**{
                str(index): selector((index,)) for index in range(output_count)}).hex()
    else:
        pool_id = _id()
        item = _pool_item('Sm2MpTimelineClip', pool_id, sequence.name, folder, timeline_media(pool_id, extents))
        timeline = _record('Sm2Timeline', handle, FieldsBlob=None, Name=sequence.name, MpTimelineClip=item.get('DbId'))
    _populate(item, MatteVec=None, AudioSource='AUDIO_SOURCE_EMBEDDED', PTZRPresetType=0, SlateTC=-68719476737)
    settings = dict(SeqRef=container_id, IsRenderCacheBAVersioned=True)
    setup = profile if sequence.is_multicam and profile is not None else sequence
    if setup.frame_rate in (24, Fraction(24000, 1001)):
        settings['SequenceSetup'] = sequence_setup(setup.width, setup.height, setup.frame_rate)
    if source:
        settings['SequenceType'] = 2 if sequence.is_multicam else 1
    if not source or not sequence.is_multicam:
        settings['FirstMainBusFormat'] = 2
    if not source:
        settings['DolbyVisionVersion'] = 4
    metadata = dictionary(**settings)
    cache = struct.pack('>I', 36) + zlib.compress(struct.pack('<HH', 3, 1) + bytes(32))
    record = _record('Sm2Sequence', identity, FieldsBlob=metadata,
        UniqueSequenceId=_id(), MediaExtents=extents,
        FrameRate=_rate(rate), Resolution=struct.pack('>QQ', sequence.width, sequence.height),
        VideoTrackVec=None, AudioTrackVec=None, Parent=handle, LastChangedTime=0, RenderCacheBA=cache,
        AuxRenderCacheBA=cache, UIElementsState=None, NumOutputAudioChannels=output_count, OutputAudioGain=0,
        PinsBA=None, ImportExportMetadataBA=None, LockSysId=None, DbSavedTime=0)
    if not source:
        _local_grade(record, sequence)
    _add(timeline, 'Sequence').append(record)
    if not source:
        _populate(timeline, OfflineFrameOffset=0, PTZRPresetType=0, VideoStereoSource=0, Type=0,
                  ImportExportMetadataBA=None, EnableLTC='false', LTCSyncDelay=0, EnableAudio='false',
                  AudioSyncDelay=0, ModTimeInSecs=0, CreateTimeInSecs=0)
        _add(item, 'TimelineSharedHandle').append(timeline)
    _populate(item, VideoMetadata=dictionary(UniqueId=_id(), DbType='BtVideoMetadata'), MediaMetadata=None)
    return item, identity if source else handle, container


def _audio_lane(sequence, clip, report=None):
    if len(clip.sequence_output_channels) != 1:
        raise ValueError('Expected one multicam audio output')
    output, = clip.sequence_output_channels
    candidates = []
    empty = []
    stereo = []
    hard_panned = False
    for track in sequence.tracks:
        if track.kind != 'audio' or track.muted or not track.enabled:
            continue
        if not track.clips:
            if any(output in outputs and track.static_balance == channel
                   for channel, outputs in track.direct_audio_matrix):
                empty.append((f'Audio {track.index + 1}', 0))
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
            if track.static_balance == .5 and all(len(item.selected_audio_channels) == 2 for item in active):
                stereo.append((f'Audio {track.index + 1}', channel))
                continue
            if track.static_balance is None or any(len(item.selected_audio_channels) != 1 for item in active):
                raise ValueError('Unresolved multicam audio balance or channel layout')
            candidates.append((f'Audio {track.index + 1}', 0))
            hard_panned = track.static_balance == channel
    if stereo:
        if not candidates and len(stereo) == 1:
            return stereo[0]
        if clip.enabled or len(candidates) != 1 or not hard_panned or report is None:
            raise ValueError('Unresolved multicam audio balance or channel layout')
        report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'disabled-mix',
            f'Disabled output {output + 1} kept disabled on {candidates[0][0]}. '
            f'Additional stereo contributors {stereo} remain in the source, not mixed on re-enable.', clip.id))
    if not candidates and len(empty) == 1:
        if report is not None:
            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'silent-output',
                f'Output {output + 1} explicitly routes to empty {empty[0][0]}.', clip.id))
        return empty[0]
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


def _recording_origins(sequence, media):
    spans = {}
    for track in sequence.tracks:
        if track.kind != 'video':
            continue
        for clip in track.clips:
            if clip.media_id and clip.source_in and clip.source_out and clip.source_in.seconds < 0:
                spans.setdefault(clip.media_id, set()).add((clip.source_in.seconds, clip.source_out.seconds))
    origins = {}
    for key, intervals in spans.items():
        asset = media.get(key)
        if not asset or not asset.start_time or not asset.frame_count or asset.video_frame_rate != sequence.frame_rate:
            continue
        ordered = sorted(intervals)
        origin = ordered[0][0]
        if ((asset.start_time + origin) * sequence.frame_rate).denominator != 1:
            continue
        if (ordered[-1][1] - origin) * sequence.frame_rate != asset.frame_count:
            continue
        if all(left[1] == right[0] for left, right in zip(ordered, ordered[1:])):
            origins[key] = origin
    return origins


def _review_timing(clip, asset, sequence, audio, report, origin=None):
    if not isinstance(asset, MediaAsset) or not clip.source_in or not clip.source_out:
        return clip
    rate = sequence.frame_rate
    if origin is not None and origin <= clip.source_in.seconds < 0:
        if any(param.keyframes for effect in clip.effects for param in effect.parameters):
            raise ValueError('Animated negative source trim requires a verified keyframe origin')
        clip = replace(clip, source_in=Time(clip.source_in.seconds - origin),
                       source_out=Time(clip.source_out.seconds - origin))
        report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'recording-origin',
            f'Rebased full recording coverage by {-origin} seconds. Record times unchanged.', clip.id))
    duration = clip.record_end.seconds - clip.record_start.seconds
    finish = clip.source_in.seconds + duration
    if audio and asset.audio_frame_count and asset.audio_sample_rate:
        extent = Fraction(asset.audio_frame_count, asset.audio_sample_rate)
        if finish == clip.source_out.seconds and 0 < finish - extent < 1 / rate and extent > clip.source_in.seconds:
            report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'audio-tail',
                f'Trimmed {float(finish - extent) * 1000:.3f} ms beyond the recording end. Start unchanged.', clip.id))
            return replace(clip, source_out=Time(extent), record_end=Time(clip.record_end.seconds - (finish - extent)))
    elif (not audio and asset.video_frame_rate and asset.video_frame_rate != rate and asset.frame_count
          and abs(finish - clip.source_out.seconds) * rate == 1):
        extent = asset.frame_count / asset.video_frame_rate
        if finish <= extent:
            action = 'extended' if finish > clip.source_out.seconds else 'shortened'
            report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'mixed-rate-end',
                f'Mixed-rate out point {action} one timeline frame to match the record duration.', clip.id))
            return replace(clip, source_out=Time(finish))
        if clip.source_out.seconds == extent and duration > 1 / rate:
            report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'mixed-rate-end',
                'Mixed-rate edit ends at source EOF; shortened the record tail one frame. Start unchanged.', clip.id))
            return replace(clip, record_end=Time(clip.record_end.seconds - 1 / rate))
    return clip


def _prepare_sources(project, root_ids, report, *, review=False):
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

    def inserts(effects, scope, location):
        for effect in effects:
            for reason in insert_blockers((effect,), scope):
                if review and (code := review_insert(effect, scope)):
                    settings = ', '.join(f'{param.name}={param.current_value if param.current_value is not None else param.value}'
                                         for param in effect.parameters)
                    report.issues.append(ConversionIssue(IssueSeverity.LOSS, code,
                        f'{reason}. Not applied. Premiere normalized controls: {settings}', location))
                else:
                    errors.append((reason, location))

    for sequence in project.sequences:
        tracks = []
        origins = _recording_origins(sequence, media) if review else {}
        inserts(sequence.master_audio_effects, 'master', sequence.id)
        for track in sequence.tracks:
            clips = []
            inserts(track.audio_effects, 'track', track.id)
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
                if review:
                    clip = _review_timing(clip, media.get(clip.media_id), sequence, track.kind == 'audio', report,
                                          origins.get(clip.media_id))
                    if clip.kind == ClipKind.MEDIA and clip.media_id in media:
                        try:
                            _timing(clip, media[clip.media_id], sequence.frame_rate, track.kind == 'audio')
                        except ValueError as exc:
                            reason = str(exc).removeprefix(f'{clip.id}: ')
                            if reason == 'missing video duration':
                                reason = 'missing source dimensions or duration'
                            errors.append((reason, clip.id))
                if track.kind == 'audio':
                    inserts(clip.effects, 'clip', clip.id)
                    try:
                        clip = map_clip_levels(clip, automation_rate=sequence.frame_rate if review else None)
                        if clip.audio_level_keys:
                            report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'sampled-volume',
                                f'{len(clip.audio_level_keys)} Fairlight source-frame keys including gain. '
                                'Rounded to nearest frame; linear amplitude sampled in dB, silence at -150 dB. '
                                'Verify ramps between frames.', clip.id))
                    except ValueError as exc:
                        errors.append((str(exc), clip.id))
                try:
                    if track.kind == 'video':
                        active = [effect for effect in clip.effects if effect.enabled]
                        motion = [effect for effect in active if effect.native_identifier in ('AE.ADBE Motion', 'AE.ADBE Geometry2')]
                        if len(motion) > 1:
                            source = sequence if clip.scale_to_frame_policy == 1 else media.get(_reference(clip))
                            clip = replace(clip, transform=compose_motion(motion, source, sequence, clip,
                                                                         review_rotation=review))
                            report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'composed-motion',
                                'Motion and Transform combined into one editable position/zoom track.', clip.id))
                        for effect in motion:
                            for param in effect.parameters:
                                if effect.native_identifier == 'AE.ADBE Motion' and param.parameter_id == 5 and (param.value or param.keyframes):
                                    angle = static_rotation(clip)
                                    if angle is not None:
                                        report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'mapped-rotation',
                                            f'Check centered rotation: {param.value}° in Premiere → {angle}° in Resolve.', clip.id))
                                        continue
                                    report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'review-rotation',
                                        f'Rotation not applied: {param.value} degrees. Check source keys.', clip.id))
                        if clip.transform and clip.source_in and clip.source_out and any(
                                not clip.source_in.seconds <= key.time.seconds <= clip.source_out.seconds
                                for axis in (*clip.transform.position, *clip.transform.scale) for key in axis.keyframes):
                            report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'trimmed-motion',
                                'Motion keys outside the edit are held or interpolated at the trim boundaries. '
                                'Original keys remain in the private inventory.', clip.id))
                        grades = [effect for effect in active if effect.native_identifier == 'AE.ADBE Lumetri']
                        controls = [] if review else None
                        names = tuple(name for effect in grades if (name := input_lut(effect, review_controls=controls)))
                        if controls:
                            report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'review-white-balance',
                                'Lumetri white balance not applied. ' + ', '.join(controls), clip.id))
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
                            clip = replace(clip, selected_audio_lane=_audio_lane(child, clip, report if review else None))
                        elif clip.selected_video_angle is None:
                            lanes = [lane for lane in child.tracks if lane.kind == 'video' and lane.enabled
                                     and not lane.muted and any(item.enabled for item in lane.clips)]
                            if len(lanes) != 1:
                                raise ValueError('Missing multicam video angle')
                            clip = replace(clip, selected_video_angle=f'{clip.multicam_source_id}:angle:{lanes[0].index}')
                            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'sole-angle',
                                'No selected angle; used the only enabled, populated video lane.', clip.id))
                        elif not any(lane.kind == 'video' and clip.selected_video_angle ==
                                     f'{clip.multicam_source_id}:angle:{lane.index}' for lane in child.tracks):
                            raise ValueError('Missing multicam video angle')
                    elif clip.kind == ClipKind.NESTED_SEQUENCE:
                        if clip.nested_sequence_id not in children:
                            raise ValueError('Unresolved nested sequence output')
                        if track.kind == 'audio':
                            child = children[clip.nested_sequence_id]
                            lanes = [lane for lane in child.tracks if lane.kind == 'audio']
                            if (not lanes or clip.sequence_output_channels not in ((0,), (1,), (0, 1)) or
                                    any(output > 1 for lane in lanes for side, outputs in lane.direct_audio_matrix
                                        for output in outputs)):
                                raise ValueError('Unresolved nested sequence output')
                            clip = replace(clip, selected_audio_channels=clip.sequence_output_channels)
                            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'compound-audio',
                                'Compound stereo output selected. Check the child mix and channel order.', clip.id))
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
        failure = ResolveBlockers(errors)
        locations = {clip.id: (sequence, track, clip) for sequence in project.sequences
                     for track in sequence.tracks for clip in track.clips}
        for detail in failure.details:
            if detail['clip_id'] not in locations:
                continue
            sequence, track, clip = locations[detail['clip_id']]
            detail.update(sequence=sequence.name, track_kind=track.kind, track_number=track.index + 1,
                          record_frame=str(clip.record_start.in_rate(sequence.frame_rate)),
                          instance_name=clip.instance_name, source_id=_reference(clip))
            if clip.sequence_output_channels:
                detail['outputs_zero_based'] = list(clip.sequence_output_channels)
            if detail['reason'] == 'trim exceeds the source duration':
                asset = media[clip.media_id]
                audio = track.kind == 'audio'
                rate = asset.audio_sample_rate if audio else asset.video_frame_rate
                detail.update(source_path=asset.path, unit='samples' if audio else 'frames',
                              source_rate=str(rate), requested_end=str(clip.source_out.in_rate(rate)),
                              available_end=asset.audio_frame_count if audio else asset.frame_count,
                              action='Check the original media link and source duration in Premiere before re-exporting.')
        raise failure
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
    sibling_counts = Counter()
    while pending:
        ready = [item for item in pending if not item.parent_id or folder_ids.get(item.parent_id) in locations]
        if not ready:
            raise ValueError('Unresolved or circular bin hierarchy')
        for item in ready:
            parent = folder_ids[item.parent_id] if item.parent_id else master
            identity = folder_ids[item.id]
            safe = re.sub(r'[/\\:\x00-\x1f]', '_', item.name)[:48]
            folder(identity, item.name, parent, f'{locations[parent][0]}/{sibling_counts[parent]:03}_{safe}')
            sibling_counts[parent] += 1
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
    selected_outputs = {}
    for sequence in (*roots, *children.values()):
        for track in sequence.tracks:
            for clip in track.clips:
                if clip.multicam_source_id and clip.sequence_output_channels:
                    selected_outputs.setdefault(clip.multicam_source_id, set()).update(clip.sequence_output_channels)
    for key, child in children.items():
        destination = timeline_folders.get(child.id, master)
        item, identity, container = _timeline(child, destination, references, ids, project.sync_groups,
                                              source=key, selected_outputs=selected_outputs.get(key, ()),
                                              profile=None if full else roots[0])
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
    documents = {'project.xml': _project(name, roots[0], handles, pool, master, gallery),
                 **dict(sorted(folders.items())), **containers}
    blobs = documents['project.xml'].find('LockableBlobMap/Sm2LockableBlobMap/LocableBlobSet')
    for owner, item in originals.items():
        if item.markers:
            _append(blobs, _record('Sm2SequenceLockableBlob', FieldsBlob=marker_blob(item.markers, item.frame_rate),
                                   BlobOwner=owner, DbSavedTime=0))
    if full:
        documents['Gallery.xml'] = _gallery(gallery)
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


def _verify_links(container):
    links = {}
    for item in container.findall('./*/Element/Sm2TiTrack/Items/Element/*'):
        if item.tag not in ('Sm2TiVideoClip', 'Sm2TiAudioClip', 'Sm2TiGenerator'):
            continue
        payload = _field_bytes(_audio_payload(item.findtext('FieldsBlob')), 1)
        if item.tag != 'Sm2TiGenerator':
            payload = _field_bytes(payload, 1)
        groups = [value for number, wire, value in _fields(payload) if number == 1 and wire == 2]
        peers = read_keyed_dictionary(groups[0]) if groups else {}
        identity = item.get('DbId')
        if (not identity or len(groups) > 1 or len(set(peers.values())) != len(peers)
                or identity in peers.values() or set(peers) != {str(index) for index in range(len(peers))}):
            raise ValueError('Invalid Resolve linked selection')
        links[identity] = frozenset(peers.values()) | {identity}
    for members in links.values():
        if any(links.get(peer) != members for peer in members):
            raise ValueError('Incomplete or nonreciprocal Resolve linked selection')


def _verify_audio_groups(item):
    base = _field_bytes(_audio_payload(item.findtext('FieldsBlob')), 1)
    if item.tag != 'Sm2MpAudioClip':
        base = _field_bytes(base, 1)
    if item.tag in ('Sm2MpAudioClip', 'Sm2MpVideoClip'):
        audio = item.find('EmbeddedAudioVec/Element/BtAudioInfo')
        if audio is None:
            if item.tag == 'Sm2MpAudioClip' or any(number == 5 for number, wire, value in _fields(base)):
                raise ValueError('Missing Resolve embedded audio owner')
            return
        owner = audio.get('DbId')
        tracks = read_keyed_dictionary(bytes.fromhex(audio.findtext('TracksBA', '')))
        count = read_keyed_dictionary(tracks.get('0') or b'').get('NumChannels')
    else:
        owner = item.get('DbId')
        count = int(item.findtext('.//NumOutputAudioChannels', '0'))
    groups = read_keyed_dictionary(_field_bytes(base, 5))
    if not owner or not isinstance(count, int) or count < 1 or not groups:
        raise ValueError('Invalid Resolve audio group owner or width')
    for group in groups.values():
        channels = read_keyed_dictionary(read_keyed_dictionary(group).get('ChannelVecBA') or b'')
        if not channels or set(channels) != {str(index) for index in range(len(channels))}:
            raise ValueError('Invalid Resolve channel slots')
        for entry in channels.values():
            channel = read_keyed_dictionary(entry)
            index = channel.get('ChannelIdx', 0)
            if channel.get('MediaRef') != owner or not isinstance(index, int) or not 0 <= index < count:
                raise ValueError('Invalid Resolve audio channel binding')


def _verify_media_descriptors(item):
    video = item.find('Video/BtVideoInfo')
    for descriptor in item.iter():
        if descriptor.tag not in ('BtVideoInfo', 'BtAudioInfo'):
            continue
        payload = _audio_payload(descriptor.findtext('Clip'))
        values = {number: value for number, wire, value in _fields(payload)}
        if not values.get(1) or not values.get(2) or values.get(18) != (16384 if video is not None else 32768):
            raise ValueError('Invalid Resolve media locator')
        if descriptor is video:
            timing = read_keyed_dictionary(bytes.fromhex(video.findtext('Time', '')))
            if (values.get(6) != values[2] or not isinstance(values.get(7), bytes) or len(values[7]) != 36
                    or not timing.get('Timecode')):
                raise ValueError('Incomplete Resolve video descriptor')


def _verify_graph(documents, *, full=None):
    records = {}
    for root in documents.values():
        for item in root.iter():
            if item.tag in ('ListMgt::LmVersionTable', 'ListMgt__LmVersionTable'):
                active = item.findtext('pActive')
                if not active or active not in {version.get('DbId') for version in item.findall('Locals/Element/*')}:
                    raise ValueError('Invalid Resolve active grade version')
            identity = item.get('DbId')
            if identity is not None:
                if not identity or identity in records:
                    raise ValueError('Duplicate or empty Resolve record identity')
                records[identity] = item.tag
    project = documents['project.xml']
    systems = project.findall('CommonConfig/SM_Config/MultiSysData/Sm2MultiSysData')
    if len(systems) != 1 or not systems[0].get('DbId'):
        raise ValueError('Missing Resolve system configuration')
    metadata = read_keyed_dictionary(bytes.fromhex(project.findtext('FieldsBlob', '')))
    gallery_id = metadata.get('GalleryRef')
    if not gallery_id or 'TextRenderItemVecBA' not in metadata:
        raise ValueError('Missing Resolve project metadata')
    gallery = documents.get('Gallery.xml')
    if full is not None and (full != (gallery is not None) or full != ('RenderCacheVersion' in metadata)):
        raise ValueError('Invalid Resolve archive gallery profile')
    if gallery is not None or 'RenderCacheVersion' in metadata:
        if not gallery_id or gallery is None or gallery.get('DbId') != gallery_id:
            raise ValueError('Invalid Resolve gallery reference')
        views = gallery.findall('Views/Element/*')
        slots = gallery.findall('MemoryView/*/Memories/Element/*')
        if (len(views) != 1 or not views[0].get('DbId') or len(slots) != 26 or
                any(not slot.get('DbId') or slot.tag.replace('::', '__') != 'Gallery__GyStillRef' for slot in slots)):
            raise ValueError('Invalid Resolve gallery view or memory slots')
    pool = project.find('MediaPool/Sm2MediaPool')
    config = read_keyed_dictionary(bytes.fromhex(project.findtext('CommonConfig/SM_Config/FieldsBlob', '')))
    setup = config.get('SetupBA') or b''
    if len(setup) < 9 or setup[:9] != struct.pack('>IIB', 1, len(setup) - 8, 128):
        raise ValueError('Invalid Resolve project setup envelope')
    settings = {number: value for number, wire, value in _fields(setup[9:])}
    presets = [read_keyed_dictionary(settings.get(key, b'')) for key in (43, 45)]
    if (any(preset.get('DbType') != 'SmPTZRPreset' or preset.get('ID') != 100 or not preset.get('UniqueId')
            for preset in presets) or presets[0]['UniqueId'] == presets[1]['UniqueId']):
        raise ValueError('Invalid Resolve sizing presets')
    if settings.get(69) in (b'24', b'23.976') and len(settings.get(235, b'')) != 196:
        raise ValueError('Missing Resolve project output setup')
    master = documents.get('MediaPool/Master/MpFolder.xml')
    if (pool is None or master is None or not pool.get('DbId') or not master.get('DbId') or
            read_keyed_dictionary(bytes.fromhex(pool.findtext('FieldsBlob', ''))).get('RootFolderRef') != master.get('DbId')):
        raise ValueError('Invalid Resolve media pool root')
    for member, folder in documents.items():
        if folder.tag != 'Sm2MpFolder':
            continue
        parent = documents.get(member.rsplit('/', 2)[0] + '/MpFolder.xml')
        if (folder.findtext('MediaPool') != pool.get('DbId') or
                (folder is not master and (parent is None or folder.findtext('MpFolder') != parent.get('DbId')))):
            raise ValueError('Invalid Resolve folder hierarchy')
    for blob in project.iter('Sm2SequenceLockableBlob'):
        if records.get(blob.findtext('BlobOwner')) != 'Sm2Sequence':
            raise ValueError('Invalid Resolve marker owner')
    handles = [entry.text for entry in project.findall('TimelineHandleVec/Element')]
    timelines = set()
    containers = set()
    angles = {}
    selections = []
    for root in documents.values():
        if root.tag != 'Sm2MpFolder':
            continue
        for item in root.findall('MediaVec/Element/*'):
            if item.findtext('MpFolder') != root.get('DbId'):
                raise ValueError('Invalid Resolve media folder owner')
            if item.tag in ('Sm2MpVideoClip', 'Sm2MpAudioClip'):
                _verify_media_descriptors(item)
            _verify_audio_groups(item)
        for item in root.iter('Sm2MpTimelineClip'):
            handle = item.find('TimelineSharedHandle/Sm2Timeline')
            if handle is None or handle.findtext('MpTimelineClip') != item.get('DbId'):
                raise ValueError('Invalid Resolve timeline pool reference')
        for owner in root.iter():
            if owner.tag not in ('Sm2Timeline', 'Sm2MpCompoundClip', 'Sm2MpMulticamClip'):
                continue
            if owner.tag == 'Sm2Timeline':
                timelines.add(owner.get('DbId'))
            sequence = owner.find('Sequence/Sm2Sequence')
            if sequence is None or sequence.findtext('Parent') != owner.get('DbId'):
                raise ValueError('Invalid Resolve sequence parent')
            metadata = read_keyed_dictionary(bytes.fromhex(sequence.findtext('FieldsBlob', '')))
            if gallery is None and owner.tag != 'Sm2MpCompoundClip' and 235 in settings:
                profile = metadata.get('SequenceSetup') or b''
                if len(profile) != 359 or profile[140:336] != settings[235]:
                    raise ValueError('Inconsistent Resolve timeline output setup')
            reference = metadata.get('SeqRef')
            container = documents.get(f'SeqContainer/{reference}.xml')
            if not reference or reference in containers or container is None or container.get('DbId') != reference:
                raise ValueError('Missing or shared Resolve sequence container')
            containers.add(reference)
            _verify_links(container)
            for track in container.iter('Sm2TiTrack'):
                if track.findtext('Sequence') != sequence.get('DbId'):
                    raise ValueError('Invalid Resolve track owner')
                if owner.tag == 'Sm2MpMulticamClip':
                    angle = read_keyed_dictionary(bytes.fromhex(track.findtext('FieldsBlob', ''))).get('AngleId')
                    key = owner.get('DbId'), track.findtext('Type'), angle
                    if not angle or key in angles:
                        raise ValueError('Missing or duplicate Resolve multicam angle')
                    angles[key] = 1 if track.findtext('SubType') == '1' else 2
                for clip in track.findall('Items/Element/*'):
                    source = clip.findtext('MediaRef')
                    if records.get(source) != 'Sm2MpMulticamClip':
                        continue
                    base = _field_bytes(_audio_payload(clip.findtext('FieldsBlob')), 1)
                    selected = _field_bytes(base, 3).decode('utf-8')
                    channel = 0
                    if clip.tag == 'Sm2TiAudioClip':
                        word, = read_audio_selector_words(clip.findtext('VirtualAudioTrackBA'))
                        linked, group, channel = decode_selector_address(word)
                        if linked or group != 0:
                            raise ValueError('Invalid Resolve multicam selector group')
                    selections.append(((source, track.findtext('Type'), selected), channel))
            if any(records.get(entry.text) not in ('Sm2MpVideoClip', 'Sm2MpAudioClip', 'Sm2MpCompoundClip',
                                                   'Sm2MpMulticamClip') for entry in container.iter('MediaRef')):
                raise ValueError('Unresolved Resolve placement media reference')
    if any(not 0 <= channel < angles.get(key, 0) for key, channel in selections):
        raise ValueError('Unresolved Resolve multicam angle or lane channel')
    if len(handles) != len(timelines) or set(handles) != timelines:
        raise ValueError('Invalid Resolve timeline handle inventory')
    if len(containers) != sum(name.startswith('SeqContainer/') for name in documents):
        raise ValueError('Orphan Resolve sequence container')


def _read_rotation(text):
    blocks = [block for block in _effect_blocks(text) if (1, 0, 4) in block] if text else []
    if not blocks:
        return None
    slots = [raw for key, wire, raw in blocks[0] if (key, wire) == (9, 2)]
    if len(blocks) != 1 or len(slots) != 12:
        raise ValueError('Resolve read-back changed motion slot count')
    angle = None
    for index, raw in enumerate(slots):
        if not raw:
            continue
        parts = _fields(raw)
        identifier = {0: 42, 1: 43, 3: 40, 4: 41, 5: 47}.get(index)
        if len(parts) != 2 or parts[0] != (1, 0, identifier):
            raise ValueError('Resolve read-back changed motion slot order')
        if identifier == 47:
            value = parts[1][2]
            if parts[1][:2] != (3, 2) or len(value) != 11 or value[:3] != b'\x0a\x09\x11':
                raise ValueError('Resolve read-back changed rotation encoding')
            angle = struct.unpack_from('<d', value, 3)[0]
    return angle


def _read_volume_keys(text):
    if not text:
        return ()
    block, = _effect_blocks(text)
    slots = [raw for key, wire, raw in block if (key, wire) == (9, 2)]
    if (1, 0, 124) not in block or len(slots) != 5:
        raise ValueError('Resolve read-back changed Fairlight volume block')
    for identifier, raw in zip((95, 97, 98, 99, 100), slots, strict=True):
        if raw and _fields(raw)[0] != (1, 0, identifier):
            raise ValueError('Resolve read-back changed Fairlight slot order')
    if not slots[0]:
        return ()
    _, payload = _fields(slots[0])
    if payload[:2] == (3, 2):
        return ()
    data = payload[2]
    if (payload[:2] != (10, 2) or len(data) < 36 or (len(data) - 4) % 16
            or int.from_bytes(data[:4], 'big', signed=True) != 4 - len(data)):
        raise ValueError('Resolve read-back changed Fairlight key length')
    return tuple(struct.iter_unpack('<IId', data[4:]))


def _verify_track_records(path, originals, assets):
    expected = Counter()
    actual = Counter()
    expected_channels = {}
    actual_channels = {}
    expected_levels = {}
    actual_levels = {}
    expected_angles = {}
    actual_angles = {}
    for identity, sequence in originals.items():
        rate = sequence.frame_rate
        origin = _frames(sequence.zero_point, rate) if sequence.zero_point else 0
        for track in sequence.tracks:
            if track.kind == 'video':
                for index, clip in enumerate(track.clips):
                    expected_angles[identity, track.index, index] = static_rotation(clip)
            if track.kind == 'audio':
                for index, clip in enumerate(track.clips):
                    asset = assets.get(clip.media_id)
                    discrete = asset and (asset.audio_channel_count or 0) > 2
                    channels = (clip.selected_audio_lane[1],) if clip.selected_audio_lane else clip.selected_audio_channels
                    expected_channels[identity, track.index, index] = tuple(
                        (False, channel, 0) if discrete else (False, 0, channel) for channel in channels)
                    if clip.audio_level_keys:
                        expected_levels[identity, track.index, index] = tuple(
                            (key.time.in_rate(rate), 0x000c0000, key.value) for key in clip.audio_level_keys)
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
                    if kind == 'video':
                        clips = (entry for entry in track.findall('Items/Element/*')
                                 if entry.tag in ('Sm2TiVideoClip', 'Sm2TiGenerator'))
                        for slot, clip in enumerate(clips):
                            actual_angles[track.findtext('Sequence'), index, slot] = _read_rotation(clip.findtext('EffectFiltersBA'))
                    for slot, clip in enumerate(track.findall('Items/Element/Sm2TiAudioClip')):
                        keys = _read_volume_keys(clip.findtext('EffectFiltersBA'))
                        if keys:
                            actual_levels[track.findtext('Sequence'), index, slot] = keys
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
    if actual_angles != expected_angles:
        raise ValueError('Resolve read-back changed rotation or video placement order')
    if actual_levels != expected_levels:
        raise ValueError('Resolve read-back changed Fairlight volume automation')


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


def _publish_archive(staged, path, members):
    with ZipFile(staged) as archive:
        if archive.namelist() != list(members) or archive.testzip() is not None:
            raise ValueError('Resolve read-back failed archive inventory or CRC check')
    with staged.open('rb') as source:
        destination = path.open('xb')
        try:
            with destination:
                shutil.copyfileobj(source, destination)
            if path.stat().st_size != staged.stat().st_size:
                raise OSError('Incomplete Resolve archive copy')
        except BaseException:
            path.unlink(missing_ok=True)
            raise


def write_resolve_project(project: Project, output: str | Path, *, source_warnings=(),
                          allow_lossy=False, timeline_id=None, review=False) -> ConversionReport:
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
    roots, children = _prepare_sources(project, [item.editorial_id for item in candidates], report, review=review)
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
        with ZipFile(staged) as archive:
            try:
                for member in documents:
                    documents[member] = ET.fromstring(archive.read(member).replace(b'::', b'__'))
            except ET.ParseError as exc:
                raise ValueError('Resolve read-back found invalid archive XML') from exc
        _verify_graph(documents, full=target == 'drp')
        _verify(staged, originals, assets, ids, nested_ids)
        _publish_archive(staged, path, documents)
    report.output_path = str(path)
    return report
