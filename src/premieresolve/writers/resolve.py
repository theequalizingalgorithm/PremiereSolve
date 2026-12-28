"""Independent Resolve 20 archive writer for editorial timelines and their sources."""
from collections import Counter
from dataclasses import replace
from datetime import datetime
from fractions import Fraction
import json
import math
from pathlib import Path, PureWindowsPath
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
from premieresolve.audio_graph import speaker_layout, trace_output
from premieresolve.converters.resolve_audio import independent_levels, insert_blockers, isolate_channel, map_clip_levels, review_insert
from premieresolve.model import ClipKind, MediaAsset, Project, Sequence, SyncGroup, Time, Track
from premieresolve.readers.premiere import TICKS_PER_SECOND
from premieresolve.timecode import frame_label
from premieresolve.readers.resolve import _effect_blocks, _link_peers, _parse_frame_position, _with_motion, read_resolve_project
from premieresolve.writers.resolve_retime import curve_points, read_curve, write_curve
from premieresolve.readers.resolve_markers import _COLORS, _decompress, _fields
from premieresolve.readers.resolve_audio import _audio_payload, _field_bytes
from premieresolve.readers.resolve_audio import decode_selector_address, read_audio_selector_words, read_keyed_dictionary
from premieresolve.writers.resolve_codec import XAVC_VIDEO_CODECS, dictionary, envelope, fields, locator, marker_blob, media_path, selector
from premieresolve.writers.resolve_mixer import studio_model, verify_studio_model
from premieresolve.writers.resolve_codec import channel_vector, output_setup, sequence_setup, sequence_version, timeline_media
from premieresolve.writers.resolve_effects import compensate_anchor, compose_motion, dissolve_filter, filters, resolve_motion, resolve_rotation
from premieresolve.writers.resolve_defaults import project_defaults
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


_PRESET_RATES = (24, Fraction(24000, 1001))
_RATE_LABELS = {Fraction(rate): str(rate).encode('ascii') for rate in
                (16, 18, 20, 22, 23, 24, 25, 26, 27, 28, 29, 30, 32, 36, 40, 48, 50, 60, 72, 75, 90, 96, 100, 120)}
_RATE_LABELS.update({Fraction(24000, 1001): b'23.976', Fraction(30000, 1001): b'29.97',
                     Fraction(48000, 1001): b'47.952', Fraction(60000, 1001): b'59.94',
                     Fraction(120000, 1001): b'119.88'})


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
    settings = {2: sequence.width, 3: sequence.height, **project_defaults()}
    for key in (43, 45):
        settings[key] = dictionary(UniqueId=_id(), ID=100, DbType='SmPTZRPreset')
    if sequence.frame_rate in _PRESET_RATES:
        settings[235] = output_setup(sequence.width, sequence.height, sequence.frame_rate)
    settings[69] = _RATE_LABELS[sequence.frame_rate]
    if sequence.frame_rate == Fraction(24000, 1001):
        settings[15] = 46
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
    config = dictionary(SetupBA=envelope(fields(settings), version=1, compress=True))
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
    return frame_label(frames, rate, drop=asset.timecode_format in (102, 106))


def _video_descriptor(asset):
    codec, profile = asset.video_codec, asset.video_color_profile
    raster = asset.width, asset.height
    size = color = None
    if codec in ('apcn', 'apch'):
        if profile in ('BT.709,10-bit,Display-Referred', 'BT.709 RGB Full'):
            color = {1: 120, 2: 2, 14: 2, 16: 42, 17: 50, 19: 0}
        if raster in ((3840, 2160), (5376, 2688), (2048, 1080)):
            size = 22134784
    elif codec == 'avc1':
        if raster in ((3840, 2160), (1920, 1440)) and profile in (
                'BT.709,8-bit,Display-Referred', 'Sony S-Log3/S-Gamut3', 'Sony S-Log3/S-Gamut3.Cine'):
            size = 33193984
            color = {1: 420, 2: 2, 17: 50, 18: 15990886, 19: 0}
    elif raster == (3840, 2160) and Path(asset.path or '').suffix.lower() == '.mxf':
        if codec == 'xi41' and profile in ('Sony S-Log3/S-Gamut3', 'Sony S-Log3/S-Gamut3.Cine'):
            cine = profile == 'Sony S-Log3/S-Gamut3.Cine'
            codec, size = 'xavc_intraRaw' if cine else 'xavc_intra', 22134784
            color = {1: 120, 2: 2, 14: 2, 15: 32 if cine else 30, 16: 54, 17: 50, 18: 15990886, 19: 0}
        elif codec == 'avl0' and profile == '1012,1001,1,Narrow,YCC,8-bit,Scene-Referred':
            codec, size = 'xavcRaw', 16605184
            color = {1: 120, 2: 2, 5: 16, 14: 2, 15: 32, 16: 54, 17: 50, 18: 13107302, 19: 0}
        else:
            codec = None
    else:
        codec = None
    return codec, size, b'\x80' + fields(color) if color else None


def _media(asset: MediaAsset, identity, folder, rate, *, adaptive=False):
    audio_id = _id()
    name = asset.name
    base = fields({1: fields({6: 4})})
    video = asset.video_frame_rate is not None
    codec, frame_size, radiometry = _video_descriptor(asset) if video else (None, None, None)
    mono_tracks = (asset.audio_sample_rate == 48000 and
                   (codec, asset.audio_channel_count) in (('xavcRaw', 4), ('xavc_intraRaw', 8)))
    pcm = {'CodecName': 'Linear PCM', 'BitDepth': 2} if mono_tracks else {}
    if asset.recording_channel_index is not None:
        raise ValueError(f'{name}: unbound recording stream')
    groups = []
    if asset.audio_frame_count and asset.audio_sample_rate and 0 < (asset.audio_channel_count or 0) <= 64:
        count = asset.audio_channel_count
        if count <= 2:
            groups = [tuple(range(count))]
        else:
            groups = [(index,) for index in range(count)]
        extents = struct.pack('<dd', float(asset.start_time or 0), asset.audio_frame_count / asset.audio_sample_rate)
        outputs = {}
        for index, indices in enumerate(groups):
            layout = {'Type': 0} if len(indices) == 2 else {}
            if asset.audio_sample_rate != 48000:
                layout['SampleRate'] = asset.audio_sample_rate
            channels = channel_vector(audio_id, indices, explicit_zero=mono_tracks)
            outputs[str(index)] = dictionary(MediaExtents=extents, ChannelVecBA=channels, **layout, **pcm)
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
        tracks = {str(index): selector((index,), discrete=not adaptive) if len(groups) > 1 else selector(tuple(range(len(indices))))
                  for index, indices in enumerate(groups)}
        item.find('VirtualAudioTracksBA').text = dictionary(**tracks).hex()
    if video:
        size = struct.pack('>QQ', asset.width, asset.height)
        geometry = dictionary(UniqueId=_id(), DbType='BtGeometry', Resolution=size,
                              StoredResolution2=size, OutputResolution=size,
                              **({'FrameSize': frame_size} if frame_size else {}))
        time = dictionary(UniqueId=_id(), DbType='BtVideoTime', FrameRate=_rate(asset.video_frame_rate),
                          NumFrames=asset.frame_count, StartFrame=0, Timecode=_source_timecode(asset))
        _populate(item, MatteVec=None, AudioSource='AUDIO_SOURCE_EMBEDDED', PTZRPresetType=0, SlateTC=-68719476737)
        _add(item, 'Video').append(_record('BtVideoInfo', FieldsBlob=None,
            Clip=locator(asset.path or '', video_id=_id(), codec=codec), Time=time,
            Geometry=geometry, Radiometry=radiometry, Proxy=dictionary(UniqueId=_id(), DbType='BtVideoProxy', DataManagerID=50),
            VideoMetadata=dictionary(UniqueId=_id(), DbType='BtVideoMetadata'), MediaMetadata=None,
            Type='STANDARD_CLIP', Eye='SUB_TRACK_MONO'))
    if not video or asset.audio_sample_rate or asset.audio_channel_count or asset.audio_frame_count:
        if not (asset.audio_sample_rate and asset.audio_frame_count and asset.audio_frame_count > 0
                and asset.audio_channel_count and 0 < asset.audio_channel_count <= 64):
            raise ValueError(f'{asset.name}: incomplete audio channel metadata')
        tracks = {str(index): dictionary(UniqueId=_id(), DbType='BtAudioTrack', IdxTrack=index,
                  StartTime=float(asset.start_time or 0), SampleRate=asset.audio_sample_rate,
                  NumChannels=1 if mono_tracks else asset.audio_channel_count, Duration=asset.audio_frame_count, **pcm)
                  for index in range(asset.audio_channel_count if mono_tracks else 1)}
        _append(_add(item, 'EmbeddedAudioVec'), _record('BtAudioInfo', audio_id, FieldsBlob=None,
                Clip=locator(asset.path or '', embedded=video, codec=codec, audio_codec=pcm.get('CodecName')),
                TracksBA=dictionary(**tracks), MediaMetadata=None))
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
    start, end = (_edit_frame(value, rate, audio) for value in (clip.record_start, clip.record_end))
    trim, finish = ((0, end - start) if clip.time_map else
                    tuple(_edit_frame(value, rate, audio) for value in (clip.source_in, clip.source_out)))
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
        if asset.audio_channel_count > 2 and len(clip.selected_audio_channels) != 1 and not (
                not asset.video_frame_rate and clip.selected_audio_channels == tuple(range(asset.audio_channel_count))):
            raise ValueError(f'{clip.id}: expected one discrete audio channel')
        if any(not 0 <= channel < asset.audio_channel_count for channel in clip.selected_audio_channels):
            raise ValueError(f'{clip.id}: audio selection exceeds source channels')
        extent = Fraction(asset.audio_frame_count, asset.audio_sample_rate)
    else:
        if not asset.video_frame_rate or not asset.frame_count:
            raise ValueError(f'{clip.id}: missing video duration')
        extent = asset.frame_count / asset.video_frame_rate
    if clip.time_map:
        if clip.kind not in (ClipKind.MEDIA, ClipKind.NESTED_SEQUENCE) or any(
                not 0 <= source <= extent for _, source in clip.time_map):
            raise ValueError(f'{clip.id}: invalid retime source or range')
    elif clip.source_out.seconds > extent:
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


def _selector_channels(clip):
    if not clip.selected_audio_lane:
        return clip.selected_audio_channels
    if len(clip.sequence_output_channels) == 2:
        return (0, 1)
    return (clip.selected_audio_lane[1],)


def _clip(clip, asset, identity, sequence, origin, audio, clip_id, peers):
    rate = sequence.frame_rate
    fit = _fit(sequence, asset)
    start, duration, trim, extent = _timing(clip, asset, rate, audio)
    placement = {21: origin}
    if peers:
        placement[1] = dictionary(**{str(index): peer for index, peer in enumerate(peers)})
    metadata = {1: fields(placement), 4: 1}
    source_rate = asset.video_frame_rate or rate
    if asset.video_frame_rate and asset.frame_count:
        extent = asset.frame_count / source_rate
    endpoint = max(0, extent - Fraction(1, source_rate))
    last = float(endpoint)
    if last < endpoint:
        last = math.nextafter(last, math.inf)
    mapping = struct.pack('>Bd', 2, last)
    if clip.time_map:
        points = curve_points(clip, source_rate, extent)
        mapping = write_curve(points, last)
        if all(position == points[0][1] for _, position in points):
            trim = None
    if clip.kind == ClipKind.MULTICAM:
        metadata[3] = (clip.selected_audio_lane[0] if audio else clip.selected_video_angle).encode()
        offset = 1 / rate - 1 / source_rate
        secondary = float(extent - 1 / rate) if 0 < offset < 1 / (2 * source_rate) and extent > 1 / rate else last
        mapping = struct.pack('>B5d', 2, last, 0, secondary, 0, last)
    base = fields(metadata)
    payload = fields({1: base, 15: 4} if audio else {1: base, 2: struct.pack('>qq', 5, -1)})
    render = 'false' if audio else 'true'
    name = clip.instance_name or asset.name
    if audio and name == asset.name and len(clip.selected_audio_channels) == 1:
        channel, = clip.selected_audio_channels
        if channel < len(asset.audio_channel_names):
            name = asset.audio_channel_names[channel] or name
    item = _record('Sm2TiAudioClip' if audio else 'Sm2TiVideoClip', clip_id, FieldsBlob=envelope(payload),
        PrettyType=None, Name=name, Start=_position(start + origin), Duration=_position(duration),
        LinkedItemSync=None, WasDisbanded='false', MarkersBA=None, UiMemento=0, Flags=0 if clip.enabled else 2, PriorityIndex=0,
        EffectFiltersBA=filters(clip, rate, audio=audio, fit=fit), ImportExportMetadataBA=None, RenderTextEnabled=render, RenderTextGanged=render,
        RenderTextPrefixed=render, In=_position(trim) if trim is not None else None, MixedFrameRateAlignment=0, MediaRef=identity,
        MediaStartTime=float(asset.start_time or 0), MediaFilePath=asset.path, MediaReelNumber=None,
        MediaFrameRate=_rate(source_rate), MediaTimemapBA=mapping, LastChangedTime=0,
        LastRenderedTime=0, IsMarkedForCaching='false', IsForceConformed='true', MatchConflictState=0,
        UseOppositeSrcForLeftEye='false', UseOppositeSrcForRightEye='false', RenderCacheBA=None)
    if audio:
        channels = _selector_channels(clip)
        discrete = len(channels) == 1 and (asset.audio_channel_count or 0) > 2
        _populate(item, VirtualAudioTrackBA=selector(channels, discrete=discrete),
                  MediaTrackIdx=channels[0] if discrete else 0, MediaMetadata=None)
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
    effect = None
    if spec.dissolve or spec.preset == 'Cross Fade 0DB':
        settings = struct.pack('<HH', 3, 1) + bytes(40)
        metadata = {2: struct.pack('>I', len(settings)) + zlib.compress(settings)}
        if spec.dissolve:
            metadata[1] = fields({21: origin + spec.start})
            effect = dissolve_filter(*spec.dissolve, spec.duration, spec.progress)
        blob = envelope(fields(metadata))
    return _record('Sm2TiTransition', FieldsBlob=blob, PrettyType=spec.preset,
                   Name=spec.preset.replace('DB', ' dB'), Start=origin + spec.start, Duration=spec.duration,
                   LinkedItemSync=None, WasDisbanded='false', MarkersBA=None, UiMemento=0, Flags=0,
                   PriorityIndex=0, EffectFiltersBA=effect, ImportExportMetadataBA=None,
                   RenderTextEnabled='true', RenderTextGanged='true', RenderTextPrefixed='true',
                   AlignmentType=spec.alignment, Position=spec.position)


def _timeline(sequence: Sequence, folder, assets, ids, groups, *, source=None, selected_outputs=(), profile=None):
    rate = sequence.frame_rate
    if rate not in _RATE_LABELS:
        raise ValueError(f'Resolve archive profile requires a recognized timeline frame rate, got {rate}')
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
        widths = {len(_selector_channels(clip)) for clip in track.clips}
        adaptive = source and sequence.is_multicam and len(widths) == 1 and 2 < max(widths) <= 64
        if audio and not adaptive and not widths.issubset({1, 2}):
            raise ValueError(f'{track.id}: expected mono or stereo channel selections')
        metadata = {'NumLayers': 0}
        if audio and profile is not None:
            metadata['ExcludeTrackFromSequenceCaching'] = True
        subtype = int(audio and widths == {1})
        if source and sequence.is_multicam:
            metadata['AngleId'] = f'Camera {track.index + 1}'
            if audio:
                subtype = 256 + max(2, max(widths, default=0))
        record = _record('Sm2TiTrack', FieldsBlob=dictionary(**metadata), Type=int(audio),
                         SubType=subtype, Flags=2 if track.muted or not track.enabled else 0,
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
            widest = max((len(clip.selected_audio_channels) for track in sequence.tracks if track.kind == 'audio'
                          for clip in track.clips), default=0)
            output_count = max(widest, max(outputs, default=1) + 1)
        blob = timeline_media(handle, extents, output_count if sequence.is_multicam else None)
        item = timeline = _pool_item(tag, handle, sequence.name, folder, blob)
        if sequence.is_multicam:
            occupied = [track for track in sequence.tracks if track.kind == 'audio' and track.clips]
            stereo = output_count == 2 and len(occupied) == 1 and occupied[0].static_balance == .5 and (
                occupied[0].direct_audio_matrix == ((0, (0,)), (1, (1,))) and
                all(len(clip.selected_audio_channels) == 2 for clip in occupied[0].clips))
            virtual = {'0': selector((0, 1))} if stereo else {
                str(index): selector((index,)) for index in range(output_count)}
            item.find('VirtualAudioTracksBA').text = dictionary(**virtual).hex()
    else:
        pool_id = _id()
        item = _pool_item('Sm2MpTimelineClip', pool_id, sequence.name, folder, timeline_media(pool_id, extents))
        timeline = _record('Sm2Timeline', handle, FieldsBlob=None, Name=sequence.name, MpTimelineClip=item.get('DbId'))
    _populate(item, MatteVec=None, AudioSource='AUDIO_SOURCE_EMBEDDED')
    if item.tag == 'Sm2MpCompoundClip':
        _add(item, 'PTZRPreset').append(_record('SmPTZRPreset', FieldsBlob=None, Name=None, ID=100,
                                              IsCustom='true', Producer='Producer@Resolve', Presets=b'{}'))
    _populate(item, PTZRPresetType=0, SlateTC=-68719476737)
    settings = dict(SeqRef=container_id, IsRenderCacheBAVersioned=True)
    setup = profile if sequence.is_multicam and profile is not None else sequence
    if setup.frame_rate in _PRESET_RATES:
        settings['SequenceSetup'] = sequence_setup(setup.width, setup.height, setup.frame_rate)
    if source:
        settings['SequenceType'] = 2 if sequence.is_multicam else 1
    if not source or not sequence.is_multicam:
        settings['FirstMainBusFormat'] = 2
    if not source:
        strips = tuple(2 - int(track.findtext('SubType')) for track in vectors['audio'].findall('Element/Sm2TiTrack'))
        if strips:
            settings['FLStudioModelBA'] = studio_model(strips)
        settings['DolbyVisionVersion'] = 4
        settings['LastModTimeForCache'] = 0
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


def _audio_lane(sequence, clip, report=None, *, silent_lanes=None, companions=None, muted_parent=False):
    if clip.sequence_output_channels == (0, 1):
        pair = [_audio_lane(sequence, replace(clip, sequence_output_channels=(output,))) for output in (0, 1)]
        if pair != [(pair[0][0], 0), (pair[0][0], 1)]:
            raise ValueError('Unresolved multicam audio balance or channel layout')
        if report is not None and not any(track.clips for track in sequence.tracks if track.kind == 'audio'):
            report.issues.append(ConversionIssue(IssueSeverity.INFO, 'silent-output',
                'Both stereo channels route to the same empty track.', clip.id))
        return pair[0]
    if len(clip.sequence_output_channels) != 1:
        raise ValueError('Expected one multicam audio output')
    output, = clip.sequence_output_channels
    route = trace_output(sequence, clip, output)
    if route.unpatched and silent_lanes is not None:
        if output not in silent_lanes:
            index = max(track.index for track in sequence.tracks) + 1 + len(silent_lanes)
            silent_lanes[output] = Track(_id(), 'audio', index, name=f'Unpatched output {output + 1}',
                                         direct_audio_matrix=((0, (output,)),))
        if report is not None:
            report.issues.append(ConversionIssue(IssueSeverity.INFO, 'unpatched-output',
                f'Output {output + 1} is declared but not fed by any source matrix. Preserved as empty.', clip.id))
        return f'Camera {silent_lanes[output].index + 1}', 0
    if 'missing matrix' in route.unresolved:
        raise ValueError('Missing multicam audio matrix')
    if route.unresolved:
        raise ValueError('Unresolved multicam audio balance or channel layout')
    lanes = {}
    for item in route.contributors:
        if item.inactive:
            continue
        lane = (f'Camera {item.track + 1}', item.channel)
        if lanes.setdefault(lane, item.mode) != item.mode:
            raise ValueError('Unresolved multicam audio balance or channel layout')
    candidates = [lane for lane, mode in lanes.items() if mode not in ('empty', 'stereo')]
    empty = [lane for lane, mode in lanes.items() if mode == 'empty']
    stereo = [lane for lane, mode in lanes.items() if mode == 'stereo']
    hard_panned = len(candidates) == 1 and lanes[candidates[0]] == 'hard-pan'
    if (companions is not None and len(candidates) + len(stereo) > 1 and
            all(mode in ('hard-pan', 'stereo', 'direct', 'empty') or
                (mode == 'mono' and muted_parent and report is not None) for mode in lanes.values())):
        if 'mono' in lanes.values():
            report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'muted-pan-law',
                'Parent track remains muted. All contributors retained; verify mono pan levels before unmuting.', clip.id))
        primary, *extra = candidates + stereo
        companions.extend(extra)
        return primary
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
            report.issues.append(ConversionIssue(IssueSeverity.INFO, 'silent-output',
                f'Output {output + 1} explicitly routes to empty {empty[0][0]}.', clip.id))
        return empty[0]
    if len(candidates) != 1:
        if len(candidates) > 1 and 'mono' in lanes.values():
            raise ValueError('Simultaneous mono contributors require a calibrated pan law')
        raise ValueError('Ambiguous or unassigned multicam audio output')
    return candidates[0]


def _frame_markers(sequence, report):
    rate = sequence.frame_rate
    markers = []
    palette = {name.casefold(): name for name in _COLORS.values()}
    for marker in sequence.markers:
        if marker.custom_data is None:
            metadata = {key: value for key, value in (('mType', marker.native_type),
                        ('mLocation', marker.location), ('mTarget', marker.target)) if value is not None}
            if metadata:
                marker = replace(marker, custom_data=json.dumps({'DVAMarker': metadata}, ensure_ascii=False))
        color = palette.get((marker.color or 'Blue').casefold())
        if color is None:
            report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'marker-color-default',
                f'Unknown marker color {marker.color!r} mapped to Blue.', sequence.id))
        position = marker.time.in_rate(rate)
        duration = marker.duration.in_rate(rate) if marker.duration else 1
        if position.denominator != 1 or duration.denominator != 1:
            report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'marker-time-quantized',
                f'Marker at frame {position} (duration {duration}) rounded to {round(position)} '
                f'(duration {max(1, round(duration))}).', sequence.id))
        markers.append(replace(marker, color=color or 'Blue', time=Time.at_rate(round(position), rate),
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
    if clip.time_map or not isinstance(asset, MediaAsset) or not clip.source_in or not clip.source_out:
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


def _unused_mixer_tail(track, selected, bus):
    if (track.kind != 'audio' or track.clips or track.transitions or track.solo or not track.enabled
            or track.multicam_audio_lane or track.output_bus_id != bus
            or track.name not in (None, '', f'Audio {track.index + 1}')
            or f'Camera {track.index + 1}' in selected
            or track.static_balance not in (None, .5)
            or track.direct_audio_matrix not in ((), ((0, (0,)), (1, (1,))))):
        return False
    return _default_fader(track)


def _default_fader(track):
    for effect in track.audio_effects:
        if effect.native_identifier != 'AudioFader' or not effect.enabled:
            return False
        for parameter in effect.parameters:
            if parameter.keyframes or parameter.name not in ('Volume', 'Mute'):
                return False
            allowed = (None, 'true') if parameter.name == 'Mute' and track.muted else (None,)
            if parameter.value not in allowed or parameter.current_value not in allowed:
                return False
    return True


def _pair_multicam_tracks(child, selected, report):
    lanes = {(track.kind, track.index): track for track in child.tracks}
    if len(lanes) != len(child.tracks):
        raise ValueError('Duplicate multicam track index')
    bus = lanes['audio', 0].output_bus_id if ('audio', 0) in lanes else None
    last = max((track.index for track in child.tracks if not _unused_mixer_tail(track, selected, bus)), default=-1)
    kept = tuple(track for track in child.tracks if track.index <= last)
    trimmed = len(child.tracks) - len(kept)
    if trimmed:
        muted = sum(track.muted for track in child.tracks if track.index > last)
        report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'unused-mixer-tail',
            f'Excluded {trimmed} trailing unused audio mixer slots ({muted} muted) after lane {last + 1}. '
            'No placements or selected outputs removed.', child.id))
    missing = [(kind, index) for index in sorted({track.index for track in kept})
               for kind in ('video', 'audio') if (kind, index) not in lanes]
    if missing:
        kept += tuple(Track(_id(), kind, index) for kind, index in missing)
        report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'paired-angles',
            f'Added {len(missing)} empty counterpart tracks to pair Resolve multicam angles. '
            'Check audio-only angles and audio follows video.', child.id))
    return replace(child, tracks=kept)


def _mix_eligible(track, clip):
    return (_default_fader(track) and not track.solo and track.static_balance == .5
            and track.direct_audio_matrix == ((0, (0,)), (1, (1,)))
            and not any(effect.enabled for effect in clip.effects)
            and not any(transition.record_start.seconds < clip.record_end.seconds
                        and transition.record_end.seconds > clip.record_start.seconds
                        for transition in track.transitions))


def _extend_links(project, companions):
    groups = []
    pending = dict(companions)
    for group in project.sync_groups:
        pairs = [(member, peer) for member in group.member_ids for peer in pending.pop(member, ())]
        offsets = dict(group.offsets)
        additional = tuple(peer for member, peer in pairs)
        groups.append(replace(group, member_ids=group.member_ids + additional,
                              offsets=group.offsets + tuple((peer, offsets[member]) for member, peer in pairs
                                                            if member in offsets)))
    groups.extend(SyncGroup(_id(), (member, *peers)) for member, peers in pending.items())
    return replace(project, sync_groups=tuple(groups))


def _discrete_multicam_levels(project, report):
    sources = {source.id: source.sequence_id for source in project.multicam_sources}
    discrete, excluded = set(), set()
    for sequence in project.sequences:
        for track in sequence.tracks:
            for clip in track.clips:
                if clip.nested_sequence_id:
                    excluded.add(clip.nested_sequence_id)
                if track.kind == 'audio' and clip.multicam_source_id in sources:
                    target = discrete if len(clip.sequence_output_channels) == 1 else excluded
                    target.add(sources[clip.multicam_source_id])
    links = {}
    sequences = []
    for sequence in project.sequences:
        if not sequence.is_multicam or sequence.id not in discrete or sequence.id in excluded:
            sequences.append(sequence)
            continue
        tracks = []
        next_index = max((track.index for track in sequence.tracks), default=-1) + 1
        for track in sequence.tracks:
            if (track.kind != 'audio' or track.transitions or not _default_fader(track)
                    or track.static_balance != .5 or tuple(side for side, _ in track.direct_audio_matrix) != (0, 1)
                    or not all(clip.kind == ClipKind.MEDIA and len(clip.selected_audio_channels) == 2
                               and not clip.audio_routing for clip in track.clips)
                    or not any(independent_levels(clip) for clip in track.clips)):
                tracks.append(track)
                continue
            right = []
            for clip in track.clips:
                peer = replace(isolate_channel(clip, 1), id=_id())
                links[clip.id] = [peer.id]
                right.append(peer)
            tracks.append(replace(track, static_balance=0., clips=tuple(isolate_channel(clip, 0) for clip in track.clips)))
            tracks.append(replace(track, id=_id(), index=next_index, static_balance=1., clips=tuple(right),
                                  name=f'{track.name or "Audio"} · Right'))
            next_index += 1
            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'discrete-levels',
                'Independent left/right levels on linked multicam lanes. Verify audio follows video.', track.id))
        sequences.append(replace(sequence, tracks=tuple(tracks)))
    return _extend_links(replace(project, sequences=tuple(sequences)), links) if links else project


def _prepare_sources(project, root_ids, report, *, review=False, mix_links=None):
    sources = {source.sequence_id: source.id for source in project.multicam_sources}
    if len(sources) != len(project.multicam_sources):
        raise ValueError('Multiple multicam masters share a sequence')
    nests = {clip.nested_sequence_id for item in project.sequences for track in item.tracks
             for clip in track.clips if clip.nested_sequence_id}
    dependencies = [item for item in project.sequences if item.id not in root_ids or item.id in nests]
    bindings = [(sources.get(item.id, item.id), item) for item in dependencies]
    bindings.extend((item.id, item) for item in dependencies if item.id in nests and item.id in sources)
    children = dict(bindings)
    if len(children) != len(bindings) or children.keys() & {asset.id for asset in project.assets}:
        raise ValueError('Conflicting sequence and media identities')
    prepared = {}
    silent_lanes = {}
    surround = {bus.id for bus in project.audio_buses if speaker_layout(bus.channel_layout) or bus.layout_kind in ('5.1', '7.1')
                or (bus.layout_kind or '').startswith('premiere:')}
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
        mix_tracks = {}
        next_audio = max((track.index for track in sequence.tracks if track.kind == 'audio'), default=-1) + 1
        if sequence.is_multicam:
            next_audio = max((track.index for track in sequence.tracks), default=-1) + 1
        for lane in sequence.tracks:
            if lane.kind == 'audio' and not sequence.is_multicam and (
                    lane.balance_error or lane.static_balance not in (None, .5)):
                errors.append(('Unmapped editorial track balance', lane.id))
            if lane.output_bus_id in surround and lane.clips and not sequence.is_multicam:
                errors.append(('Surround or unknown master requires verified speaker routing', lane.id))
            for placement_clip in lane.clips:
                if placement_clip.markers:
                    report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'clip-markers',
                        'Source clip markers retained in private inventory only.', placement_clip.id))
            if lane.direct_audio_matrix and not sequence.is_multicam and lane.direct_audio_matrix != ((0, (0,)), (1, (1,))):
                report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'custom-matrix',
                    'Custom output matrix retained in inventory, not applied to the Fairlight mixer.', lane.id))
        if sequence.video_display_format in (102, 106):
            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'drop-display',
                'Timeline origin retained; set drop-frame display in Resolve.', sequence.id))
        if any(track.locked is not None or track.sync_locked is not None or track.targeted is not None
               for track in sequence.tracks):
            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'track-controls',
                'Track lock, sync lock and targeting retained in inventory only.', sequence.id))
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
                if track.kind == 'video' and spec.two_sided:
                    for clip in track.clips:
                        if not clip.time_map:
                            continue
                        if clip.record_end.in_rate(sequence.frame_rate) == spec.cut:
                            side, frames = 'outgoing', spec.start + spec.duration - spec.cut
                        elif clip.record_start.in_rate(sequence.frame_rate) == spec.cut:
                            side, frames = 'incoming', spec.cut - spec.start
                        else:
                            continue
                        if frames > 0:
                            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'retime-handle',
                                f'{spec.preset} at frame {spec.cut} needs {frames} timeline frames beyond the '
                                f'{side} time map. Verify source frames through the transition in Resolve.', clip.id))
                if track.kind == 'audio' and any((name or '').strip().casefold() == 'custom fade'
                                                 for name in (transition.name, transition.native_identifier)):
                    shape = next((param.value for param in transition.parameters if param.name == 'FadeShapeValue'), None)
                    report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'custom-fade-curve',
                        f'FadeShapeValue={shape!r} is not encoded by {spec.preset}. Verify the gain curve.', location))
                span = tuple(point.in_rate(sequence.frame_rate) for point in (transition.record_start, transition.record_end))
                requested_cut = span[0] + transition.alignment.in_rate(sequence.frame_rate) if transition.alignment else spec.cut
                if span != (spec.start, spec.start + spec.duration) or requested_cut != spec.cut:
                    report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'transition-quantized',
                        f'Source frames {span[0]}–{span[1]} rounded to {spec.start}–{spec.start + spec.duration}; '
                        f'requested cut {requested_cut}, adjacent edit {spec.cut}.', location))
            for clip in track.clips:
                if clip.angle_selection_error:
                    errors.append(('Invalid explicit multicam selection', clip.id))
                    continue
                if clip.time_map_error:
                    errors.append(('Unreadable Premiere time map', clip.id))
                if track.kind == 'video' and clip.time_interpolation is not None:
                    report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'time-interpolation',
                        f'Premiere TimeInterpolationType={clip.time_interpolation} not applied. '
                        'Check Retime Process in Resolve against the original frame interpolation.', clip.id))
                if clip.time_map:
                    if (clip.kind not in (ClipKind.MEDIA, ClipKind.NESTED_SEQUENCE)
                            or (clip.kind == ClipKind.NESTED_SEQUENCE and track.kind != 'video')
                            or any(param.keyframes for effect in clip.effects if effect.enabled for param in effect.parameters)):
                        errors.append(('Retimed sequence or animated processing requires composition', clip.id))
                    report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'retime',
                        'Native time map written. Check cadence, interpolation and audio pitch in Resolve.', clip.id))
                if review:
                    if track.kind == 'video' and clip.historical_media_id in media:
                        original = media.get(clip.media_id)
                        candidate = media[clip.historical_media_id]
                        if (isinstance(original, MediaAsset) and isinstance(candidate, MediaAsset)
                                and original.frame_count and original.video_frame_rate and clip.source_out
                                and clip.source_out.in_rate(original.video_frame_rate) > original.frame_count
                                and candidate.frame_count and candidate.video_frame_rate
                                and clip.source_out.in_rate(candidate.video_frame_rate) <= candidate.frame_count):
                            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'historical-source',
                                f'Overrun on {original.id}; using {candidate.id} from matching full path history '
                                'and identical source trims in another sequence. Verify picture.', clip.id))
                            clip = replace(clip, media_id=candidate.id)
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
                        for effect in active:
                            if effect.native_identifier not in ('AE.ADBE Motion', 'AE.ADBE Geometry2', 'AE.ADBE Lumetri', 'AE.ADBE Text'):
                                report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'unmapped-video-effect',
                                    f'Video effect not applied: {effect.native_identifier or effect.name}', clip.id))
                        motion = [effect for effect in active if effect.native_identifier in ('AE.ADBE Motion', 'AE.ADBE Geometry2')]
                        source = sequence if clip.kind == ClipKind.ADJUSTMENT else media.get(_reference(clip))
                        if len(motion) == 1:
                            adjusted = compensate_anchor(clip, source, sequence)
                            if adjusted is not clip:
                                report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'mapped-anchor',
                                    'Off-center pivot converted to position; check framing and animation.', clip.id))
                                clip = adjusted
                        if len(motion) > 1:
                            source = sequence if clip.scale_to_frame_policy == 1 else source
                            clip = replace(clip, transform=compose_motion(motion, source, sequence, clip))
                            report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'composed-motion',
                                'Motion and Transform combined into one editable position/zoom track.', clip.id))
                        for effect in motion:
                            if any(key.interpolation not in ('linear', 'premiere:0')
                                   for param in effect.parameters for key in param.keyframes):
                                report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'motion-interpolation',
                                    'Motion uses linear interpolation in Resolve; check easing and held keys.', clip.id))
                            for param in effect.parameters:
                                if param.parameter_id == (5 if effect.native_identifier == 'AE.ADBE Motion' else 7) and (param.value or param.keyframes):
                                    angle = resolve_rotation(clip)
                                    if angle is not None:
                                        report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'mapped-rotation',
                                            f'Check rotation: {angle.value}° in Resolve, {len(angle.keyframes)} linear keys.', clip.id))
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
                            extra = [] if (mix_links is not None and (sequence.is_editorial or track.muted) and
                                           _mix_eligible(track, clip)) else None
                            clip = replace(clip, selected_audio_lane=_audio_lane(child, clip, report if review else None,
                                silent_lanes=silent_lanes.setdefault(clip.multicam_source_id, {}), companions=extra,
                                muted_parent=track.muted))
                            if extra:
                                for slot, selection in enumerate(extra):
                                    peer = replace(clip, id=_id(), selected_audio_lane=selection)
                                    mix_links.setdefault(clip.id, []).append(peer.id)
                                    mix_tracks.setdefault((track.index, slot), []).append(peer)
                                report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'linked-mix',
                                    f'{len(extra)} additional contributors on linked mono tracks. '
                                    'Check summing, pan law and linked enable state in Resolve.', clip.id))
                        elif clip.selected_video_angle is None:
                            lanes = [lane for lane in child.tracks if lane.kind == 'video' and lane.enabled
                                     and not lane.muted and any(item.enabled for item in lane.clips)]
                            if len(lanes) != 1:
                                raise ValueError('Missing multicam video angle')
                            clip = replace(clip, selected_video_angle=f'{clip.multicam_source_id}:angle:{lanes[0].index}')
                            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'sole-angle',
                                'No selected angle; used the only enabled, populated video lane.', clip.id))
                        if track.kind == 'video':
                            angle = next((lane.index for lane in child.tracks if lane.kind == 'video' and
                                          clip.selected_video_angle == f'{clip.multicam_source_id}:angle:{lane.index}'), None)
                            if angle is None:
                                raise ValueError('Missing multicam video angle')
                            clip = replace(clip, selected_video_angle=f'Camera {angle + 1}')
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
        for (parent, slot), peers in sorted(mix_tracks.items()):
            lane = next(track for track in tracks if track.kind == 'audio' and track.index == parent)
            if any(left.record_end.seconds > right.record_start.seconds for left, right in zip(peers, peers[1:])):
                raise ValueError('Overlapping multicam companion placements')
            tracks.append(replace(lane, id=_id(), index=next_audio, clips=tuple(peers), transitions=(),
                                  name=f'{lane.name or "Audio"} · Mix {slot + 2}'))
            next_audio += 1
        prepared[sequence.id] = replace(sequence, tracks=tuple(tracks), markers=_frame_markers(sequence, report))
    if errors:
        failure = ResolveBlockers(errors)
        locations = {clip.id: (sequence, track, clip) for sequence in project.sequences
                     for track in sequence.tracks for clip in track.clips}
        lanes = {track.id: (sequence, track) for sequence in project.sequences for track in sequence.tracks}
        for detail in failure.details:
            if detail['reason'] == 'Unmapped editorial track balance':
                sequence, track = lanes[detail['clip_id']]
                detail.update(sequence=sequence.name, track_number=track.index + 1, track_id=track.id,
                              balance=track.static_balance, balance_error=track.balance_error,
                              action='Check the balance control. No centered substitute was written.')
                continue
            if detail['clip_id'] not in locations:
                continue
            sequence, track, clip = locations[detail['clip_id']]
            detail.update(sequence=sequence.name, track_kind=track.kind, track_number=track.index + 1,
                          record_frame=str(clip.record_start.in_rate(sequence.frame_rate)),
                          instance_name=clip.instance_name, source_id=_reference(clip),
                          track_muted=track.muted, track_enabled=track.enabled, clip_enabled=clip.enabled,
                          editorial=sequence.is_editorial)
            if detail['reason'] in ('Missing multicam video angle', 'Invalid explicit multicam selection'):
                detail.update(multicam_mode=clip.multicam_mode, source_angle_index=clip.source_angle_index,
                              angle_selection_error=clip.angle_selection_error)
            if detail['reason'] == 'Missing multicam video angle':
                child = children[clip.multicam_source_id]
                detail.update(selected_angle=clip.selected_video_angle,
                              populated_video_lanes=[lane.index + 1 for lane in child.tracks if lane.kind == 'video'
                                                     and lane.enabled and not lane.muted and any(cut.enabled for cut in lane.clips)],
                              action='Confirm the selected camera on this placement in Premiere. Track mute does not identify the camera.')
            if detail['reason'] == 'Unsupported generator clip':
                detail.update(effects=[effect.native_identifier or effect.name for effect in clip.effects if effect.enabled],
                              action='Check the original graphic. No replacement generator was substituted.')
            if detail['reason'].endswith('not mapped (clip)'):
                detail.update(inserts=[effect.native_identifier or effect.name for effect in clip.effects
                                       if detail['reason'] in insert_blockers((effect,), 'clip')],
                              action='Check the clip insert and controls in the private inventory. No dry replacement was written.')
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
    selected_lanes = {}
    for parent in prepared.values():
        for track in parent.tracks:
            for clip in track.clips:
                if clip.multicam_source_id and clip.selected_audio_lane:
                    selected_lanes.setdefault(clip.multicam_source_id, set()).add(clip.selected_audio_lane[0])
    outputs = {}
    for key, item in children.items():
        child = prepared[item.id]
        if key == item.id and key in nests:
            child = replace(child, is_multicam=False, is_compound=True)
        elif child.is_multicam:
            if silent_lanes.get(key):
                reserved = tuple(silent_lanes[key].values())
                first = reserved[0].index
                tracks = tuple(replace(track, index=track.index + len(reserved)) if track.index >= first else track
                               for track in child.tracks)
                child = replace(child, tracks=tracks + reserved)
            child = _pair_multicam_tracks(child, selected_lanes.get(key, ()), report)
        outputs[key] = child
    _expose_camera_banks(outputs, prepared.values(), project.sync_groups, report)
    roots = [prepared[key] for key in root_ids]
    _check_camera_coverage(roots, outputs, report)
    return roots, outputs


def _check_camera_coverage(roots, children, report):
    lanes = {(key, f'Camera {track.index + 1}'): track for key, child in children.items()
             for track in child.tracks if child.is_multicam and track.kind == 'video'}

    def covered(cut, start, end, visited):
        key = cut.multicam_source_id, cut.selected_video_angle
        lane = lanes.get(key)
        if not lane or key in visited or not lane.enabled or lane.muted:
            return False
        cursor = start
        for item in sorted(lane.clips, key=lambda clip: clip.record_start.seconds):
            if not item.enabled or item.record_end.seconds <= cursor:
                continue
            if item.record_start.seconds > cursor:
                return False
            stop = min(end, item.record_end.seconds)
            if item.multicam_source_id:
                offset = item.source_in.seconds - item.record_start.seconds
                if not covered(item, cursor + offset, stop + offset, visited | {key}):
                    return False
            cursor = stop
            if cursor >= end:
                return True
        return False

    for sequence in (*roots, *children.values()):
        for track in sequence.tracks:
            if track.kind != 'video' or not track.enabled or track.muted:
                continue
            for cut in track.clips:
                if not cut.enabled or not cut.multicam_source_id or not cut.source_in or not cut.source_out:
                    continue
                if not covered(cut, cut.source_in.seconds, cut.source_out.seconds, set()):
                    child = children[cut.multicam_source_id]
                    frame = round(cut.record_start.in_rate(sequence.frame_rate))
                    report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'camera-gap',
                        f'{sequence.name} frame {frame}: {child.name} / {cut.selected_video_angle} lacks enabled '
                        'picture for part or all of the cut. Kept the selected angle.', cut.id))


def _expose_camera_banks(children, sequences, groups, report):
    selections = {}
    for sequence in sequences:
        for track in sequence.tracks:
            if track.kind == 'video':
                for clip in track.clips:
                    if clip.multicam_source_id:
                        selections.setdefault(clip.multicam_source_id, set()).add(clip.selected_video_angle)
    linked = {member for group in groups for member in group.member_ids}
    for key, outer in children.items():
        selected = selections.get(key, set())
        if not outer.is_multicam or not selected:
            continue
        video = {track.index: track for track in outer.tracks if track.kind == 'video'}
        if selected <= {f'Camera {index + 1}' for index, track in video.items() if track.clips}:
            continue
        cuts = [clip for track in video.values() for clip in track.clips]
        if len(cuts) != 1 or cuts[0].kind != ClipKind.MULTICAM:
            continue
        wrapper, = cuts
        if len(selected) == 1 and wrapper.selected_video_angle not in selected:
            continue
        inner = children[wrapper.multicam_source_id]
        angles = {track.index: track for track in inner.tracks if track.kind == 'video'}
        populated = {f'Camera {index + 1}' for index, track in angles.items() if track.clips}
        if (not selected <= populated or not angles.keys() <= video.keys() or not wrapper.enabled
                or wrapper.id in linked or wrapper.effects or wrapper.transform or wrapper.lut_names
                or wrapper.time_map or wrapper.markers or wrapper.scale_to_frame_policy is not None
                or not wrapper.source_in or not wrapper.source_out or wrapper.record_start.seconds != 0
                or wrapper.source_in.seconds != 0 or wrapper.source_out.seconds != wrapper.record_end.seconds
                or (outer.frame_rate, outer.width, outer.height, outer.zero_point) !=
                   (inner.frame_rate, inner.width, inner.height, inner.zero_point)
                or any(track.transitions or not track.enabled or track.muted for track in video.values())
                or any(clip.kind != ClipKind.MEDIA or clip.id in linked for track in angles.values() for clip in track.clips)
                or max(clip.record_end.seconds for track in angles.values() for clip in track.clips) != wrapper.record_end.seconds):
            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'nested-camera-review',
                'Nested camera edits cannot be exposed without changing timing or processing. Check angle coverage.', key))
            continue
        tracks = tuple(angles[track.index] if track.kind == 'video' and track.index in angles else track
                       for track in outer.tracks)
        children[key] = replace(outer, tracks=tracks)
        report.issues.append(ConversionIssue(IssueSeverity.INFO, 'camera-bank',
            f'Exposed {len(populated)} synchronized camera angles on the outer multicam; retained its audio.', key))


def _recording_bank(sequence, assets, links):
    lanes = sorted((track for track in sequence.tracks if track.kind == 'audio'), key=lambda track: track.index)
    if not lanes or not lanes[0].clips:
        return None
    first = assets.get(lanes[0].clips[0].media_id)
    width = first.audio_channel_count if first else None
    if not width or not 3 <= width <= min(64, len(lanes)):
        return None
    bank = lanes[:width]
    for index, lane in enumerate(bank):
        if (lane.index != index or lane.muted or not lane.enabled or lane.solo or lane.transitions
                or lane.name not in (None, '', f'Audio {index + 1}') or not _default_fader(lane)
                or lane.output_bus_id != bank[0].output_bus_id or len(lane.clips) != len(bank[0].clips)
                or lane.static_balance != index % 2 or dict(lane.direct_audio_matrix).get(index % 2) != (index,)):
            return None
    for row in zip(*(lane.clips for lane in bank), strict=True):
        first = row[0]
        recording = assets.get(first.media_id)
        if (not recording or not recording.path or recording.video_frame_rate or recording.audio_channel_count != width
                or recording.recording_channel_index != 0 or first.selected_audio_channels != (0,)
                or links.get(first.id) != frozenset(clip.id for clip in row)):
            return None
        for index, clip in enumerate(row):
            if (clip != replace(first, id=clip.id, media_id=clip.media_id) or
                    assets.get(clip.media_id) != replace(recording, id=clip.media_id, recording_channel_index=index)):
                return None
    return bank


def _adaptive_recordings(project, roots, children, assets, report):
    links = {}
    for group in project.sync_groups:
        members = frozenset(group.member_ids)
        for member in members:
            if member in links:
                raise ValueError('Overlapping Premiere link groups')
            links[member] = None if any(offset for _, offset in group.offsets) else members
    remap = {}
    consumed = set()
    adaptive = set()
    for key, child in children.items():
        bank = _recording_bank(child, assets, links) if child.is_multicam else None
        if not bank:
            continue
        channels = tuple(range(len(bank)))
        placements = []
        for clip in bank[0].clips:
            adaptive.add(clip.media_id)
            placements.append(replace(clip, selected_audio_channels=channels))
            consumed.update(links[clip.id])
            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'adaptive-recording',
                f'Grouped {len(bank)} linked mono channels into one adaptive recording. Check isolated microphones.', clip.id))
        tracks = []
        for track in child.tracks:
            if track.kind == 'audio' and track.index in channels:
                remap[key, (f'Camera {track.index + 1}', 0)] = ('Camera 1', track.index)
                track = replace(track, clips=tuple(placements) if track.index == 0 else ())
            tracks.append(track)
        children[key] = replace(child, tracks=tuple(tracks))

    def route_clip(clip):
        if not clip.selected_audio_lane or not clip.multicam_source_id:
            return clip
        lane = remap.get((clip.multicam_source_id, clip.selected_audio_lane), clip.selected_audio_lane)
        child = children[clip.multicam_source_id]
        name = clip.instance_name
        if (not name or name == child.name) and len(clip.sequence_output_channels) == 1:
            track = next(track for track in child.tracks if track.kind == 'audio' and f'Camera {track.index + 1}' == lane[0])
            matches = [item for item in track.clips if item.record_start.seconds <= clip.source_in.seconds
                       and item.record_end.seconds >= clip.source_out.seconds]
            if len(matches) == 1 and matches[0].media_id in assets:
                item = matches[0]
                asset = assets[item.media_id]
                channel = asset.recording_channel_index
                if lane[1] < len(item.selected_audio_channels) and (channel is None or len(item.selected_audio_channels) > 1):
                    channel = item.selected_audio_channels[lane[1]]
                if channel is not None and channel < len(asset.audio_channel_names):
                    name = asset.audio_channel_names[channel] or name
        return replace(clip, selected_audio_lane=lane, instance_name=name)

    def route(sequence):
        return replace(sequence, tracks=tuple(replace(track, clips=tuple(map(route_clip, track.clips)))
                                              for track in sequence.tracks))

    if remap or any(asset.audio_channel_names for asset in assets.values()):
        project = replace(project, sync_groups=tuple(group for group in project.sync_groups
                                                   if consumed.isdisjoint(group.member_ids)))
        roots = [route(sequence) for sequence in roots]
        children = {key: route(sequence) for key, sequence in children.items()}
    return project, roots, children, adaptive


def _bind_recordings(assets, roots, children, adaptive):
    streams = {}
    recordings = {}
    for asset in assets.values():
        index = asset.recording_channel_index
        if index is None:
            continue
        if not asset.path or asset.video_frame_rate or not (
                0 <= index < len(asset.audio_channel_names) == asset.audio_channel_count <= 64):
            raise ValueError(f'{asset.name}: invalid recording channel metadata')
        key = (asset.path, asset.audio_sample_rate, asset.audio_frame_count, asset.start_time, asset.audio_channel_count)
        recordings.setdefault(key, []).append(asset)
    for members in recordings.values():
        source = min(members, key=lambda asset: asset.recording_channel_index)
        names = []
        for labels in zip(*(member.audio_channel_names for member in members), strict=True):
            known = set(filter(None, labels))
            names.append(known.pop() if len(known) == 1 else '')
        for member in members:
            streams[member.id] = (source.id, member.recording_channel_index)
            del assets[member.id]
        assets[source.id] = replace(source, name=PureWindowsPath(source.path).name, recording_channel_index=None,
                                    audio_channel_names=tuple(names))

    def bind(clip):
        if clip.media_id not in streams:
            return clip
        identity, index = streams[clip.media_id]
        channels = clip.selected_audio_channels
        if channels == (0,):
            channels = (index,)
        elif clip.media_id not in adaptive or channels != tuple(range(assets[identity].audio_channel_count)):
            raise ValueError(f'{clip.id}: invalid recording selection')
        return replace(clip, media_id=identity, selected_audio_channels=channels)

    def sequence(item):
        return replace(item, tracks=tuple(replace(track, clips=tuple(map(bind, track.clips)))
                                          if track.kind == 'audio' else track for track in item.tracks))

    return ([sequence(item) for item in roots], {key: sequence(item) for key, item in children.items()},
            {key: value[0] for key, value in streams.items()}, {streams[key][0] for key in adaptive})


def _video_aliases(project, assets):
    bins = {key: item.id for item in project.bins if item.search_rule_xml is None for key in item.asset_ids}
    matches = {}
    aliases = {}
    for key, asset in assets.items():
        if not asset.video_frame_rate or not asset.path or not (
                Path(asset.path).is_absolute() or re.match(r'^(?:[A-Za-z]:[\\/]|\\\\)', asset.path)):
            continue
        candidates = matches.setdefault((bins.get(key), asset.path), [])
        for prior in candidates:
            if asset.proxies and prior.proxies and asset.proxies != prior.proxies:
                continue
            if replace(asset, id=prior.id, proxies=prior.proxies, previous_filenames=prior.previous_filenames,
                       previous_paths=prior.previous_paths) == prior:
                aliases[key] = prior.id
                if asset.proxies and not prior.proxies:
                    candidates[candidates.index(prior)] = replace(prior, proxies=asset.proxies)
                break
        else:
            candidates.append(asset)
    return aliases


def _documents(project, roots, assets, full, children, recordings, adaptive, aliases):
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
    child_folders = {}
    while pending:
        ready = [item for item in pending if not item.parent_id or folder_ids.get(item.parent_id) in locations]
        if not ready:
            raise ValueError('Unresolved or circular bin hierarchy')
        for item in ready:
            parent = folder_ids[item.parent_id] if item.parent_id else master
            identity = folder_ids[item.id]
            safe = re.sub(r'[/\\:\x00-\x1f]', '_', item.name)[:48]
            folder(identity, item.name, parent, f'{locations[parent][0]}/{sibling_counts[parent]:03}_{safe}')
            child_folders.setdefault(parent, {})[str(sibling_counts[parent])] = identity
            sibling_counts[parent] += 1
            if item.search_rule_xml is not None:
                pending.remove(item)
                continue
            for asset_id in item.asset_ids:
                if asset_id in destinations and destinations[asset_id] != identity:
                    raise ValueError('Multiple bin memberships require media aliases')
                destinations[asset_id] = identity
            for sequence_id in item.sequence_ids:
                timeline_folders[sequence_id] = identity
            pending.remove(item)
    for parent, entries in child_folders.items():
        node = folders[locations[parent][0] + '/MpFolder.xml']
        node.find('FieldsBlob').text = envelope(fields({2: dictionary(**entries)}), compress=True).hex()
    if full:
        for sequence in (*roots, *children.values()):
            destination = timeline_folders.get(sequence.id, master)
            while destination:
                node = folders[locations[destination][0] + '/MpFolder.xml']
                if node.findtext('Folded') == 'false':
                    break
                node.find('Folded').text = 'false'
                destination = node.findtext('MpFolder')
    ids = {key: _id() for key in assets}
    for original, recording in recordings.items():
        if original in destinations:
            destinations.setdefault(recording, destinations[original])
    for key, asset in assets.items():
        if key in aliases:
            ids[key] = ids[aliases[key]]
            continue
        destination = destinations.get(key, master)
        _append(locations[destination][1], _media(asset, ids[key], destination, roots[0].frame_rate,
                                                 adaptive=key in adaptive))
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
        timeline, handle, container = _timeline(sequence, destination, references, ids, project.sync_groups,
                                                profile=None if full else sequence)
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


def _verified_lane(clip):
    if clip.kind == ClipKind.MULTICAM and not clip.selected_audio_lane and clip.raw_native_data:
        item = ET.fromstring(clip.raw_native_data)
        if item.tag == 'Sm2TiAudioClip' and read_audio_selector_words(item.findtext('VirtualAudioTrackBA')) == (0x4001, 0x4002):
            base = _field_bytes(_audio_payload(item.findtext('FieldsBlob')), 1)
            return _field_bytes(base, 3).decode('utf-8'), 0
    return clip.selected_audio_lane


def _edits(sequence, ids, nested_ids, retimed):
    def time_key(value, kind):
        return round(value.seconds * TICKS_PER_SECOND) if kind == 'audio' else value.seconds

    return [(track.kind, track.index, track.enabled and not track.muted, clip.enabled, clip.kind,
             (nested_ids if clip.nested_sequence_id else ids)[_reference(clip)] if _reference(clip) else None,
             (clip.title_text or '').replace('\r\n', '\r').replace('\n', '\r'),
             clip.selected_video_angle, _verified_lane(clip), time_key(clip.record_start, track.kind),
             time_key(clip.record_end, track.kind),
             time_key(clip.source_in, track.kind) if ordinary and _reference(clip) and clip.source_in else None,
             time_key(clip.source_out, track.kind) if ordinary and _reference(clip) and clip.source_out else None)
            for track in sorted(sequence.tracks, key=lambda item: (item.kind, item.index))
            for slot, clip in enumerate(track.clips) for ordinary in ((track.kind, track.index, slot) not in retimed,)]


def _verify_links(container, original=None, groups=()):
    links = {}
    for item in container.findall('./*/Element/Sm2TiTrack/Items/Element/*'):
        if item.tag not in ('Sm2TiVideoClip', 'Sm2TiAudioClip', 'Sm2TiGenerator'):
            continue
        identity = item.get('DbId')
        if not identity or identity in links:
            raise ValueError('Invalid Resolve linked selection')
        links[identity] = _link_peers(item) | {identity}
    for members in links.values():
        if any(links.get(peer) != members for peer in members):
            raise ValueError('Incomplete or nonreciprocal Resolve linked selection')
    if original is None:
        return
    placements = {}
    for kind in ('video', 'audio'):
        tracks = sorted((lane for lane in original.tracks if lane.kind == kind), key=lambda lane: lane.index)
        records = container.findall(f'{kind.title()}TrackVec/Element/Sm2TiTrack')
        if len(records) != len(tracks):
            raise ValueError('Resolve read-back changed track count')
        for lane, record in zip(tracks, records, strict=True):
            if (record.findtext('UserDefinedName', '') != (lane.name or '') or
                    record.findtext('Flags') != ('2' if lane.muted or not lane.enabled else '0')):
                raise ValueError('Resolve read-back changed track name or mute state')
            items = record.findall('Items/Element/*')
            clips = [item for item in items if item.tag != 'Sm2TiTransition']
            if len(clips) != len(lane.clips):
                raise ValueError('Resolve read-back changed track placement count')
            for before, after in zip(lane.clips, clips, strict=True):
                placements[before.id] = after.get('DbId')
                if before.kind in (ClipKind.TITLE, ClipKind.GENERATOR):
                    restored = _with_motion(replace(before, transform=None), after, original.frame_rate, [])
                    if _axes(resolve_motion(before, 1)) != _axes(restored.transform):
                        raise ValueError('Resolve read-back changed generated clip motion')
            if lane.transitions:
                _verify_transition_cuts(original, lane, items, clips)
    expected = {identity: frozenset((identity,)) for identity in placements.values()}
    for group in groups:
        if placements.keys().isdisjoint(group.member_ids):
            continue
        if not set(group.member_ids) <= placements.keys():
            raise ValueError('Incomplete source linked selection')
        members = frozenset(placements[key] for key in group.member_ids)
        for identity in members:
            expected[identity] = members
    if links != expected:
        raise ValueError('Resolve read-back changed linked selection members')


def _verify_transition_cuts(sequence, lane, items, clips):
    rate = sequence.frame_rate
    origin = _frames(sequence.zero_point, rate) if sequence.zero_point else 0
    def ticks(frame):
        return round(frame * TICKS_PER_SECOND / rate)

    expected = Counter()
    dissolves = {}
    for transition in lane.transitions:
        spec = placement(transition, lane, rate)
        key = spec.preset, origin + spec.start, spec.duration, ticks(origin + spec.cut)
        expected[key] += 1
        if spec.dissolve:
            dissolves[key] = dissolve_filter(*spec.dissolve, spec.duration, spec.progress).hex()
    slot = 0
    for item in items:
        if item.tag != 'Sm2TiTransition':
            slot += 1
            continue
        boundaries = set()
        if slot:
            previous = clips[slot - 1]
            boundaries.add(_parse_frame_position(previous.findtext('Start')) +
                           _parse_frame_position(previous.findtext('Duration')))
        if slot < len(clips):
            boundaries.add(_parse_frame_position(clips[slot].findtext('Start')))
        key = item.findtext('PrettyType'), int(item.findtext('Start')), int(item.findtext('Duration'))
        matches = [cut for cut in set(map(ticks, boundaries)) if expected[(*key, cut)]]
        if len(matches) != 1:
            raise ValueError('Resolve read-back changed transition cut against adjacent edits')
        identity = (*key, matches[0])
        if identity in dissolves:
            metadata = _field_bytes(_audio_payload(item.findtext('FieldsBlob')), 1)
            if (len(boundaries) != 1 or not 0 < slot < len(clips) or item.findtext('Position') != '2'
                    or _fields(metadata) != [(21, 0, key[1])]
                    or item.findtext('EffectFiltersBA') != dissolves[identity]):
                raise ValueError('Resolve read-back changed two-sided dissolve or progress curve')
        expected[identity] -= 1
    if any(expected.values()):
        raise ValueError('Resolve read-back lost a transition cut')


def _verify_audio_groups(item):
    base = _field_bytes(_audio_payload(item.findtext('FieldsBlob')), 1)
    if item.tag != 'Sm2MpAudioClip':
        base = _field_bytes(base, 1)
    if item.tag in ('Sm2MpAudioClip', 'Sm2MpVideoClip'):
        audio = item.find('EmbeddedAudioVec/Element/BtAudioInfo')
        if audio is None:
            if item.tag == 'Sm2MpAudioClip' or any(number == 5 for number, wire, value in _fields(base)):
                raise ValueError('Missing Resolve embedded audio owner')
            return ()
        owner = audio.get('DbId')
        tracks = read_keyed_dictionary(bytes.fromhex(audio.findtext('TracksBA', '')))
        stream = read_keyed_dictionary(tracks.get('0') or b'')
        count = stream.get('NumChannels')
        if len(tracks) > 1:
            for index in range(len(tracks)):
                current = read_keyed_dictionary(tracks.get(str(index)) or b'')
                if (current.get('IdxTrack') != index or current.get('NumChannels') != 1 or
                        any(current.get(key) != stream.get(key) for key in ('StartTime', 'SampleRate', 'Duration'))):
                    raise ValueError('Invalid Resolve embedded mono track layout')
            count = len(tracks)
    else:
        owner = item.get('DbId')
        count = int(item.findtext('.//NumOutputAudioChannels', '0'))
    groups = read_keyed_dictionary(_field_bytes(base, 5))
    if not owner or not isinstance(count, int) or count < 1 or not groups:
        raise ValueError('Invalid Resolve audio group owner or width')
    widths = []
    for index in range(len(groups)):
        group = read_keyed_dictionary(groups.get(str(index)) or b'')
        channels = read_keyed_dictionary(group.get('ChannelVecBA') or b'')
        widths.append(len(channels))
        if item.tag in ('Sm2MpAudioClip', 'Sm2MpVideoClip'):
            if group.get('SampleRate', 48000) != stream.get('SampleRate'):
                raise ValueError('Invalid Resolve audio group sample rate')
            if group.get('Type') != (0 if len(channels) == 2 else None):
                raise ValueError('Invalid Resolve audio group layout')
        if not channels or set(channels) != {str(index) for index in range(len(channels))}:
            raise ValueError('Invalid Resolve channel slots')
        for slot, entry in channels.items():
            channel = read_keyed_dictionary(entry)
            index = channel.get('ChannelIdx', 0)
            if channel.get('MediaRef') != owner or not isinstance(index, int) or not 0 <= index < count:
                raise ValueError('Invalid Resolve audio channel binding')
            if len(groups) > 1 and (len(groups) != count or len(channels) != 1 or index != len(widths) - 1):
                raise ValueError('Invalid Resolve discrete channel order')
            if len(channels) > 1 and int(slot) != index:
                raise ValueError('Invalid Resolve channel order')
    if item.tag == 'Sm2MpMulticamClip':
        virtual = read_keyed_dictionary(bytes.fromhex(item.findtext('VirtualAudioTracksBA', '')))
        words = tuple(word for index in range(len(virtual))
                      for word in read_audio_selector_words(virtual.get(str(index), b'').hex()))
        if (widths != [count] or group.get('Type') != 256 + count or
                words != tuple(range(0x4001, 0x4001 + count))):
            raise ValueError('Invalid Resolve multicam virtual output layout')
    return tuple(widths)


def _verify_media_descriptors(item):
    video = item.find('Video/BtVideoInfo')
    codec = None
    location = None
    for descriptor in item.iter():
        if descriptor.tag not in ('BtVideoInfo', 'BtAudioInfo'):
            continue
        payload = _audio_payload(descriptor.findtext('Clip'))
        values = {number: value for number, wire, value in _fields(payload)}
        if descriptor is video:
            codec = values.get(5, b'').decode('ascii')
        flags = 16384 if video is not None else 32768
        if (descriptor is video and codec in XAVC_VIDEO_CODECS) or codec == 'xavc_intra':
            flags = 16396
        if not values.get(1) or not values.get(2) or values.get(18) != flags:
            raise ValueError('Invalid Resolve media locator')
        if location is not None and location != (values[1], values[2]):
            raise ValueError('Resolve embedded audio path disagrees with video locator')
        location = values[1], values[2]
        if descriptor is video:
            proxy = read_keyed_dictionary(bytes.fromhex(video.findtext('Proxy', '')))
            if proxy.get('DbType') != 'BtVideoProxy' or proxy.get('DataManagerID') != 50:
                raise ValueError('Invalid Resolve video proxy descriptor')
            timing = read_keyed_dictionary(bytes.fromhex(video.findtext('Time', '')))
            if (values.get(6) != values[2] or not isinstance(values.get(7), bytes) or len(values[7]) != 36
                    or not timing.get('Timecode')):
                raise ValueError('Incomplete Resolve video descriptor')


def _source_clock(item):
    if item.tag == 'Sm2MpVideoClip':
        timing = read_keyed_dictionary(bytes.fromhex(item.findtext('Video/BtVideoInfo/Time', '')))
        rate, _ = struct.unpack('<dd', timing['FrameRate'])
        return rate, timing['NumFrames'] / rate
    if item.tag == 'Sm2MpAudioClip':
        tracks = read_keyed_dictionary(bytes.fromhex(item.findtext('.//BtAudioInfo/TracksBA', '')))
        track = read_keyed_dictionary(tracks['0'])
        return None, track['Duration'] / track['SampleRate']
    sequence = item.find('Sequence/Sm2Sequence')
    rate, _ = struct.unpack('<dd', bytes.fromhex(sequence.findtext('FrameRate')))
    _, duration = struct.unpack('<dd', bytes.fromhex(sequence.findtext('MediaExtents')))
    return rate, duration


def _verify_time_map(clip, clock, timeline_rate, multicam):
    rate, duration = clock
    rate = rate or timeline_rate
    raw = bytes.fromhex(clip.findtext('MediaTimemapBA', ''))
    if not multicam and raw.startswith(b'\x00\x00\x00\x01'):
        if clip.findtext('MediaFrameRate') != _rate(rate).hex() or clip.findtext('In') not in ('', '0'):
            raise ValueError('Invalid retime origin or clock')
        return read_curve(raw, float(_parse_frame_position(clip.findtext('Duration'))) / timeline_rate,
                          max(0, duration - 1 / rate), frame_period=1 / rate)
    if (clip.findtext('MediaFrameRate') != _rate(rate).hex() or len(raw) != (41 if multicam else 9)
            or raw[0] != 2):
        raise ValueError('Invalid Resolve source clock or time map layout')
    last = max(0, duration - 1 / rate)
    expected = (last,)
    if multicam:
        delta = 1 / timeline_rate - 1 / rate
        middle = duration - 1 / timeline_rate if 0 < delta < .5 / rate and duration > 1 / timeline_rate else last
        expected = (last, 0, middle, 0, last)
    actual = struct.unpack_from('>' + 'd' * len(expected), raw, 1)
    if any(not math.isclose(value, target, rel_tol=0, abs_tol=1e-9)
           for value, target in zip(actual, expected, strict=True)):
        raise ValueError('Resolve time map does not match the last source frame')


def _verify_sequence_profile(owner, sequence, metadata, project_profile, standalone):
    role, bus = {'Sm2Timeline': (None, 2), 'Sm2MpCompoundClip': (1, 2),
                 'Sm2MpMulticamClip': (2, None)}[owner.tag]
    if (metadata.get('SequenceType'), metadata.get('FirstMainBusFormat')) != (role, bus):
        raise ValueError('Invalid Resolve sequence role or main bus')
    if not metadata.get('IsRenderCacheBAVersioned'):
        raise ValueError('Missing Resolve sequence cache version flag')
    width, height = struct.unpack('>QQ', bytes.fromhex(sequence.findtext('Resolution', '')))
    clock = bytes.fromhex(sequence.findtext('FrameRate', ''))
    rate = next((rate for rate in _RATE_LABELS
                 if clock == _rate(rate)), None)
    if not width or not height or not rate:
        raise ValueError('Invalid Resolve sequence dimensions or clock')
    profile = width, height, rate
    if standalone and role is None and profile != project_profile:
        raise ValueError('Inconsistent Resolve timeline output setup')
    if standalone and role == 2:
        profile = project_profile
    expected = sequence_setup(*profile) if profile[2] in _PRESET_RATES else None
    if metadata.get('SequenceSetup') != expected:
        raise ValueError('Inconsistent Resolve timeline output setup')
    return float(rate)


def _verify_graph(documents, *, full=None, originals=None, groups=()):
    records = {}
    sources = {}
    clocks = {}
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
                if item.tag in ('Sm2MpVideoClip', 'Sm2MpAudioClip', 'Sm2MpCompoundClip', 'Sm2MpMulticamClip'):
                    sources[identity] = item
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
    if len(setup) < 9 or setup[:8] != struct.pack('>II', 1, len(setup) - 8) or setup[8] not in (128, 129):
        raise ValueError('Invalid Resolve project setup envelope')
    payload = _decompress(setup[9:]) if setup[8] == 129 else setup[9:]
    settings = {number: value for number, wire, value in _fields(payload)}
    if any(settings.get(key) != value for key, value in project_defaults().items()):
        raise ValueError('Incomplete Resolve project defaults')
    presets = [read_keyed_dictionary(settings.get(key, b'')) for key in (43, 45)]
    if (any(preset.get('DbType') != 'SmPTZRPreset' or preset.get('ID') != 100 or not preset.get('UniqueId')
            for preset in presets) or presets[0]['UniqueId'] == presets[1]['UniqueId']):
        raise ValueError('Invalid Resolve sizing presets')
    project_rate = next((rate for rate, label in _RATE_LABELS.items() if label == settings.get(69)), None)
    project_profile = settings.get(2), settings.get(3), project_rate
    if not all(project_profile):
        raise ValueError('Invalid Resolve project dimensions or clock')
    expected_output = output_setup(*project_profile) if project_rate in _PRESET_RATES else None
    if settings.get(235) != expected_output:
        raise ValueError('Inconsistent Resolve project output setup')
    master = documents.get('MediaPool/Master/MpFolder.xml')
    if (pool is None or master is None or not pool.get('DbId') or not master.get('DbId') or
            read_keyed_dictionary(bytes.fromhex(pool.findtext('FieldsBlob', ''))).get('RootFolderRef') != master.get('DbId')):
        raise ValueError('Invalid Resolve media pool root')
    expected_children = {}
    for member, folder in documents.items():
        if folder.tag != 'Sm2MpFolder':
            continue
        parent = documents.get(member.rsplit('/', 2)[0] + '/MpFolder.xml')
        if (folder.findtext('MediaPool') != pool.get('DbId') or
                (folder is not master and (parent is None or folder.findtext('MpFolder') != parent.get('DbId')))):
            raise ValueError('Invalid Resolve folder hierarchy')
        if folder is not master:
            slot = str(int(member.split('/')[-2].split('_', 1)[0]))
            siblings = expected_children.setdefault(parent.get('DbId'), {})
            if slot in siblings:
                raise ValueError('Duplicate Resolve folder slot')
            siblings[slot] = folder.get('DbId')
    for folder in documents.values():
        if folder.tag != 'Sm2MpFolder':
            continue
        blob = folder.findtext('FieldsBlob')
        children = read_keyed_dictionary(_field_bytes(_audio_payload(blob), 2)) if blob else {}
        if children != expected_children.get(folder.get('DbId'), {}):
            raise ValueError('Invalid Resolve child folder index')
    folders = {folder.get('DbId'): folder for folder in documents.values() if folder.tag == 'Sm2MpFolder'}
    pending = [(master, [])]
    pool_sources = set()
    inventory = []
    camera_lists = {}
    while pending:
        folder, parents = pending.pop()
        identity = folder.get('DbId')
        if identity not in folders:
            raise ValueError('Duplicate Resolve bin membership')
        del folders[identity]
        path = [*parents, folder.findtext('Name')]
        for child in expected_children.get(identity, {}).values():
            pending.append((folders[child], path))
        for item in folder.findall('MediaVec/Element/*'):
            pool_sources.add(item.get('DbId'))
            if item.tag in ('Sm2MpTimelineClip', 'Sm2MpMulticamClip'):
                kind = 'timeline' if item.tag == 'Sm2MpTimelineClip' else 'multicam'
                inventory.append({'kind': kind, 'name': item.findtext('Name'), 'bins': path})
                if kind == 'multicam':
                    camera_lists[item.get('DbId')] = inventory[-1]['angles'] = []
    if folders:
        raise ValueError('Unreachable Resolve media pool folder')
    if not sources.keys() <= pool_sources:
        raise ValueError('Unregistered Resolve media pool source')
    for blob in project.iter('Sm2SequenceLockableBlob'):
        if records.get(blob.findtext('BlobOwner')) != 'Sm2Sequence':
            raise ValueError('Invalid Resolve marker owner')
    handles = [entry.text for entry in project.findall('TimelineHandleVec/Element')]
    timelines = set()
    containers = set()
    angles = {}
    selections = []
    audio_widths = {item.get('DbId'): _verify_audio_groups(item) for folder in documents.values()
                    if folder.tag == 'Sm2MpFolder' for item in folder.findall('MediaVec/Element/*')}
    for root in documents.values():
        if root.tag != 'Sm2MpFolder':
            continue
        for item in root.findall('MediaVec/Element/*'):
            if item.findtext('MpFolder') != root.get('DbId'):
                raise ValueError('Invalid Resolve media folder owner')
            if item.tag in ('Sm2MpVideoClip', 'Sm2MpAudioClip'):
                _verify_media_descriptors(item)
        for item in root.findall('MediaVec/Element/Sm2MpTimelineClip'):
            handle = item.find('TimelineSharedHandle/Sm2Timeline')
            if handle is None or handle.findtext('MpTimelineClip') != item.get('DbId'):
                raise ValueError('Invalid Resolve timeline pool reference')
            timelines.add(handle.get('DbId'))
        for owner in root.iter():
            if owner.tag not in ('Sm2Timeline', 'Sm2MpCompoundClip', 'Sm2MpMulticamClip'):
                continue
            if owner.tag == 'Sm2Timeline' and owner.get('DbId') not in timelines:
                raise ValueError('Unregistered Resolve timeline')
            sequence = owner.find('Sequence/Sm2Sequence')
            if sequence is None or sequence.findtext('Parent') != owner.get('DbId'):
                raise ValueError('Invalid Resolve sequence parent')
            metadata = read_keyed_dictionary(bytes.fromhex(sequence.findtext('FieldsBlob', '')))
            timeline_rate = _verify_sequence_profile(owner, sequence, metadata, project_profile, gallery is None)
            reference = metadata.get('SeqRef')
            container = documents.get(f'SeqContainer/{reference}.xml')
            if not reference or reference in containers or container is None or container.get('DbId') != reference:
                raise ValueError('Missing or shared Resolve sequence container')
            containers.add(reference)
            if 'FLStudioModelBA' in metadata:
                if owner.tag != 'Sm2Timeline':
                    raise ValueError('Unexpected Fairlight studio model on a source sequence')
                layouts = [track.findtext('SubType') for track in container.findall('AudioTrackVec/Element/Sm2TiTrack')]
                if not set(layouts) <= {'0', '1'}:
                    raise ValueError('Unverified Fairlight mixer track layout')
                verify_studio_model(metadata['FLStudioModelBA'], tuple(2 - int(layout) for layout in layouts),
                                    neutral=originals is not None)
            elif owner.tag == 'Sm2Timeline' and container.find('AudioTrackVec/Element/Sm2TiTrack') is not None:
                raise ValueError('Missing editorial Fairlight studio model')
            _verify_links(container, originals[sequence.get('DbId')] if originals is not None else None, groups)
            for vector, kind in (('VideoTrackVec', '0'), ('AudioTrackVec', '1')):
                if any(track.findtext('Type') != kind for track in container.findall(f'{vector}/Element/Sm2TiTrack')):
                    raise ValueError('Invalid Resolve track vector type')
            angle_order = {'0': [], '1': []}
            for track in container.iter('Sm2TiTrack'):
                if track.findtext('Sequence') != sequence.get('DbId'):
                    raise ValueError('Invalid Resolve track owner')
                track_data = read_keyed_dictionary(bytes.fromhex(track.findtext('FieldsBlob', '')))
                exclude = gallery is None and track.findtext('Type') == '1'
                if bool(track_data.get('ExcludeTrackFromSequenceCaching')) != exclude:
                    raise ValueError('Invalid Resolve timeline audio cache setting')
                if owner.tag == 'Sm2MpMulticamClip':
                    angle = track_data.get('AngleId')
                    key = owner.get('DbId'), track.findtext('Type'), angle
                    if not angle or key in angles:
                        raise ValueError('Missing or duplicate Resolve multicam angle')
                    kind = track.findtext('Type')
                    width = int(track.findtext('SubType', '0')) - 256 if kind == '1' else 1
                    if (kind not in angle_order or (kind == '0' and track.findtext('SubType') != '0') or
                            (kind == '1' and not 2 <= width <= 64)):
                        raise ValueError('Invalid Resolve multicam track format')
                    angle_order[kind].append(angle)
                    angles[key] = width
                    if kind == '0':
                        placements = []
                        camera_lists[owner.get('DbId')].append({'angle': angle, 'placements': placements})
                for clip in track.findall('Items/Element/*'):
                    source = clip.findtext('MediaRef')
                    camera_shot = (owner.tag == 'Sm2MpMulticamClip' and track.findtext('Type') == '0'
                                   and clip.tag == 'Sm2TiVideoClip')
                    if camera_shot and source in sources:
                        if records[source] == 'Sm2MpVideoClip':
                            location = _audio_payload(sources[source].findtext('Video/BtVideoInfo/Clip'))
                            placement = media_path(clip.findtext('MediaFilePath') or '')
                            if (_field_bytes(location, 1), _field_bytes(location, 2)) != (
                                    str(placement.parent).encode(), placement.name.encode()):
                                raise ValueError('Resolve camera placement path disagrees with pool locator')
                        placements.append({'source': sources[source].findtext('Name'), 'path': clip.findtext('MediaFilePath'),
                                           'start': clip.findtext('Start'), 'duration': clip.findtext('Duration')})
                    if source in sources:
                        if source not in clocks:
                            clocks[source] = _source_clock(sources[source])
                        _verify_time_map(clip, clocks[source], timeline_rate, records[source] == 'Sm2MpMulticamClip')
                        if clip.tag == 'Sm2TiAudioClip' and records[source] != 'Sm2MpMulticamClip':
                            widths = audio_widths[source]
                            raw = clip.findtext('VirtualAudioTrackBA')
                            words = read_audio_selector_words(raw)
                            if len(words) > 2:
                                if (owner.tag != 'Sm2MpMulticamClip' or kind != '1' or width != len(words)
                                        or records[source] != 'Sm2MpAudioClip' or widths != (1,) * width
                                        or clip.findtext('MediaTrackIdx') != '0'
                                        or read_keyed_dictionary(bytes.fromhex(raw)).get('AudioType') != 256 + width
                                        or words != tuple(range(0x4001, 0x4001 + width))):
                                    raise ValueError('Invalid Resolve adaptive recording selection')
                                continue
                            for word in words:
                                linked, group, channel = decode_selector_address(word)
                                if (linked or str(group) != clip.findtext('MediaTrackIdx') or
                                        group >= len(widths) or channel >= widths[group]):
                                    raise ValueError('Invalid Resolve audio track selection')
                    if records.get(source) != 'Sm2MpMulticamClip':
                        continue
                    base = _field_bytes(_audio_payload(clip.findtext('FieldsBlob')), 1)
                    selected = _field_bytes(base, 3).decode('utf-8')
                    if camera_shot:
                        placements[-1]['selected_angle'] = selected
                    channel = 0
                    if clip.tag == 'Sm2TiAudioClip':
                        raw = clip.findtext('VirtualAudioTrackBA')
                        words = read_audio_selector_words(raw)
                        layout = read_keyed_dictionary(bytes.fromhex(raw)).get('AudioType')
                        if (len(words) != 1 and words != (0x4001, 0x4002)) or layout != int(len(words) == 1):
                            raise ValueError('Invalid Resolve multicam selector width')
                        linked, group, channel = decode_selector_address(words[-1])
                        if linked or group != 0 or clip.findtext('MediaTrackIdx') != '0':
                            raise ValueError('Invalid Resolve multicam selector group')
                    selections.append(((source, track.findtext('Type'), selected), channel))
            if angle_order['0'] != angle_order['1']:
                raise ValueError('Unpaired Resolve multicam angle or lane channel')
            if any(records.get(entry.text) not in ('Sm2MpVideoClip', 'Sm2MpAudioClip', 'Sm2MpCompoundClip',
                                                   'Sm2MpMulticamClip') for entry in container.iter('MediaRef')):
                raise ValueError('Unresolved Resolve placement media reference')
    if any(not 0 <= channel < angles.get(key, 0) for key, channel in selections):
        raise ValueError('Unresolved Resolve multicam angle or lane channel')
    if len(handles) != len(timelines) or set(handles) != timelines:
        raise ValueError('Invalid Resolve timeline handle inventory')
    if len(containers) != sum(name.startswith('SeqContainer/') for name in documents):
        raise ValueError('Orphan Resolve sequence container')
    return inventory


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
        value = parts[1][2]
        if parts[1][:2] == (3, 2):
            if len(value) != 11 or value[:3] != b'\x0a\x09\x11' or not math.isfinite(struct.unpack_from('<d', value, 3)[0]):
                raise ValueError('Invalid Resolve motion constant')
            if identifier == 47:
                angle = struct.unpack_from('<d', value, 3)[0]
        elif parts[1][:2] == (10, 2):
            if len(value) < 20 or (len(value) - 4) % 16 or struct.unpack_from('>i', value)[0] != 4 - len(value):
                raise ValueError('Invalid Resolve motion key length')
            previous = None
            for frame, flags, amount in struct.iter_unpack('<iId', value[4:]):
                if flags != 0x000c0000 or not math.isfinite(amount) or (previous is not None and frame <= previous):
                    raise ValueError('Invalid Resolve motion key data')
                previous = frame
            if identifier == 47:
                angle = tuple((frame, amount) for frame, flags, amount in struct.iter_unpack('<iId', value[4:]))
        else:
            raise ValueError('Invalid Resolve motion parameter encoding')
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


def _verify_track_records(path, originals, assets, children):
    expected = Counter()
    actual = Counter()
    expected_channels = {}
    actual_channels = {}
    expected_levels = {}
    actual_levels = {}
    expected_angles = {}
    actual_angles = {}
    expected_curves = {}
    actual_curves = {}
    for identity, sequence in originals.items():
        rate = sequence.frame_rate
        origin = _frames(sequence.zero_point, rate) if sequence.zero_point else 0
        for track in sequence.tracks:
            for slot, clip in enumerate(track.clips):
                if clip.time_map:
                    if clip.nested_sequence_id:
                        child = children[clip.nested_sequence_id]
                        clock = child.frame_rate
                        extent = max(item.record_end.seconds for lane in child.tracks for item in lane.clips)
                    else:
                        asset = assets[clip.media_id]
                        clock = asset.video_frame_rate or rate
                        extent = (asset.frame_count / asset.video_frame_rate if asset.video_frame_rate and asset.frame_count
                                  else Fraction(asset.audio_frame_count, asset.audio_sample_rate))
                    points = curve_points(clip, clock, extent)
                    if all(value == points[0][1] for _, value in points):
                        points = (points[0], points[-1])
                    expected_curves[identity, track.kind, track.index, slot] = tuple(
                        (float(record), float(position)) for record, position in points)
            if track.kind == 'video':
                for index, clip in enumerate(track.clips):
                    rotation = resolve_rotation(clip)
                    expected_angle = rotation.value if rotation else None
                    if rotation and rotation.keyframes:
                        offset = clip.source_in.in_rate(rate) if clip.source_in else 0
                        if clip.kind == ClipKind.TITLE:
                            offset = (clip.record_start.seconds - clip.record_end.seconds) * rate
                        elif clip.kind == ClipKind.GENERATOR:
                            offset = 0
                        expected_angle = tuple((key.time.in_rate(rate) + offset, key.value) for key in rotation.keyframes)
                    expected_angles[identity, track.index, index] = expected_angle
            if track.kind == 'audio':
                for index, clip in enumerate(track.clips):
                    asset = assets.get(clip.media_id)
                    discrete = asset and (asset.audio_channel_count or 0) > 2 and len(clip.selected_audio_channels) == 1
                    channels = _selector_channels(clip)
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
                    identity = track.findtext('Sequence')
                    for slot, item in enumerate(entry for entry in track.findall('Items/Element/*')
                                                if entry.tag != 'Sm2TiTransition'):
                        raw = bytes.fromhex(item.findtext('MediaTimemapBA', ''))
                        if raw.startswith(b'\x00\x00\x00\x01'):
                            limit = read_keyed_dictionary(raw)['LastValidYOffset']
                            duration = _parse_frame_position(item.findtext('Duration')) / originals[identity].frame_rate
                            actual_curves[identity, kind, index, slot] = read_curve(raw, float(duration), limit)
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
    if actual_curves != expected_curves:
        raise ValueError('Resolve read-back changed retime points')
    if actual != expected:
        raise ValueError('Resolve read-back changed transition placement or preset')
    if actual_channels != expected_channels:
        raise ValueError('Resolve read-back changed audio channel selections')
    if actual_angles != expected_angles:
        raise ValueError('Resolve read-back changed rotation or video placement order')
    if actual_levels != expected_levels:
        raise ValueError('Resolve read-back changed Fairlight volume automation')
    return expected_curves


def _axes(transform):
    if not transform:
        return ()
    return tuple((axis.value, tuple((key.time.seconds, key.value) for key in axis.keyframes)
                  if len(axis.keyframes) > 1 else ()) for axis in (*transform.position, *transform.scale))


def _verify(path, originals, assets, ids, nested_ids):
    expected_curves = _verify_track_records(path, originals, assets,
                                            {key: originals[identity] for key, identity in nested_ids.items()})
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
        retimed = {(track.kind, track.index, slot) for track in original.tracks
                   for slot, clip in enumerate(track.clips) if clip.time_map}
        decoded_retimes = {(track.kind, track.index, slot): clip.time_map for track in result.tracks
                           for slot, clip in enumerate(track.clips) if clip.time_map and not clip.time_map_error}
        if decoded_retimes.keys() != retimed:
            raise ValueError('Resolve reader could not recover the expected retimed placements')
        for placement_key, decoded in decoded_retimes.items():
            points = expected_curves[(identity, *placement_key)]
            if len(decoded) != len(points) or any(
                    not math.isclose(value, target, rel_tol=0, abs_tol=1e-9)
                    for point, expected_point in zip(decoded, points)
                    for value, target in zip(point, expected_point, strict=True)):
                raise ValueError('Resolve reader changed retime timing or source positions')
        if result.is_editorial != (identity not in actual_nested):
            raise ValueError('Resolve read-back changed timeline role')
        if (not result or (result.name, result.frame_rate, result.width, result.height, result.is_multicam) !=
                (original.name, original.frame_rate, original.width, original.height, original.is_multicam)
                or _edits(result, actual_ids, actual_nested, retimed) != _edits(original, ids, nested_ids, retimed)):
            raise ValueError('Resolve read-back changed timeline settings, placements, angles or source trims')
        def video(sequence):
            return [clip for track in sorted(sequence.tracks, key=lambda item: item.index)
                    if track.kind == 'video' for clip in track.clips]

        for before, after in zip(video(original), video(result), strict=True):
            if before.lut_names != after.lut_names:
                raise ValueError('Resolve read-back changed a local LUT node')
            if before.kind == ClipKind.TITLE:
                size, = struct.unpack('<f', struct.pack('<f', before.title_size or 45))
                if after.title_size != size or not all(math.isclose(left, right, abs_tol=1e-12)
                        for left, right in zip(before.title_center, after.title_center, strict=True)):
                    raise ValueError('Resolve read-back changed title size or center')
            elif before.kind != ClipKind.GENERATOR:
                expected_motion = resolve_motion(before, _fit(original, sources.get(_reference(before))))
                if _axes(expected_motion) != _axes(after.transform):
                    raise ValueError('Resolve read-back changed position, scale or keyframe timing')
        def audio_levels(sequence):
            return [(clip.audio_gain_db, *(float(fade.in_rate(sequence.frame_rate)) if fade else 0
                                         for fade in (clip.fade_in, clip.fade_out)))
                    for track in sorted(sequence.tracks, key=lambda item: item.index)
                    if track.kind == 'audio' for clip in track.clips]

        if audio_levels(original) != audio_levels(result):
            raise ValueError('Resolve read-back changed audio gain or fade timing')
        def markers(item):
            return [(marker.time.seconds, marker.name, marker.comment or '', marker.custom_data, marker.color,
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
    for folder in project.bins:
        if folder.search_rule_xml is not None:
            report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'search-bin',
                'Search rule and results in private inventory only; ordinary bin ownership takes priority.', folder.id))
    for master, members in project.multi_source_masters:
        report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'multi-source-master',
            f'{len(members)} source references. Check merged media sync; only explicit placement links are written.', master))
    project = _discrete_multicam_levels(project, report)
    mix_links = {}
    roots, children = _prepare_sources(project, [item.editorial_id for item in candidates], report, review=review,
                                       mix_links=mix_links if review else None)
    if mix_links:
        project = _extend_links(project, mix_links)
    for sequence in roots:
        if not any(track.clips for track in sequence.tracks):
            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'empty-timeline',
                'No placements were read. Verify the empty timeline against Premiere.', sequence.id))
    if any(item.frame_rate not in _PRESET_RATES for item in project.sequences):
        report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'resolve-frame-rate',
            'No matching output preset embedded. Verify playback rate and timecode display in Resolve.'))
    required = set(candidates[0].media_ids)
    assets = {asset.id: asset for asset in project.assets if target == 'drp' or asset.id in required}
    report.issues.extend(ConversionIssue(IssueSeverity.WARNING, 'reader', text) for text in source_warnings)
    report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'resolve-import',
        'Structural check only. Verify import, relinking, playback and editability in Resolve.'))
    report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'resolve-limitations',
        'Motion maps position, scale and rotation with linear keys. Proxy attachments and full mixer processing are not transferred. Unmapped marker colors use blue. '
        'Check A/V linking and channel assignments.'))
    if report.blocked(allow_lossy):
        return report
    try:
        project, roots, children, adaptive = _adaptive_recordings(project, roots, children, assets, report)
        roots, children, recordings, adaptive = _bind_recordings(assets, roots, children, adaptive)
        aliases = _video_aliases(project, assets)
        for alias, original in aliases.items():
            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'video-alias',
                f'Shared the matching video descriptor with {original} in the same bin.', alias))
        documents, ids, nested_ids, originals = _documents(project, roots, assets, target == 'drp', children,
                                                           recordings, adaptive, aliases)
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
        report.media_pool = _verify_graph(documents, full=target == 'drp', originals=originals, groups=project.sync_groups)
        expected = Counter(('timeline', sequence.name) for sequence in roots)
        expected.update(('multicam', sequence.name) for sequence in project.sequences if sequence.is_multicam)
        if expected != Counter((item['kind'], item['name']) for item in report.media_pool):
            raise ValueError('Resolve media pool changed timeline or multicam membership')
        _verify(staged, originals, assets, ids, nested_ids)
        _publish_archive(staged, path, documents)
    report.output_path = str(path)
    return report
