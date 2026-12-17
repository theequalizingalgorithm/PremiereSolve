"""Independent Resolve 20 archive writer for straight, single-timeline edits."""
from fractions import Fraction
from pathlib import Path
import re
import shutil
import struct
import tempfile
from uuid import uuid4
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

from premieresolve.converters.report import ConversionIssue, ConversionReport, IssueSeverity
from premieresolve.converters.resolve_plan import plan_resolve
from premieresolve.model import ClipKind, MediaAsset, Project, Sequence
from premieresolve.readers.resolve import read_resolve_project
from premieresolve.writers.resolve_codec import dictionary, envelope, fields, locator, selector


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


def _append(vector, child):
    _add(vector, 'Element').append(child)


def _rate(rate):
    return struct.pack('<dd', float(rate), 0)


def _project(name, sequence, handle, pool, master, gallery):
    settings = {2: sequence.width, 3: sequence.height, 8: 14, 28: 256, 29: 192}
    if sequence.frame_rate == Fraction(24000, 1001):
        settings.update({15: 46, 69: b'23.976'})
    metadata = dict(RenderCacheVersion=1, ProjectFeatures=3, ProjectDbMigrationState=3,
                    IsProjectAgeInMicroSecs=True, FusionSizingVersion=2)
    if gallery:
        metadata['GalleryRef'] = gallery
    root = _record('SM_Project', FieldsBlob=dictionary(**metadata), LockId=None, User=_id(),
                   Folder=None, UserId=-1, SysId=None, ProjectId=0, UpToDate='true',
                   OrigProjUpToDate='true', RevivalTaskSetID=-1, PlayHeadsSplitDisplay='false',
                   LastModTimeInSecs=0, UpgradeLockSysId=None, ProjectAgeInMs=0,
                   ProjectName=name, FolderMap=None, TimelineVec=None)
    _add(_add(root, 'TimelineHandleVec'), 'Element', handle)
    _add(root, 'CurrentTimelineIndex', 0)
    for tag, value in [('StreamCursor', 0), ('StreamId', 0), ('StreamPlayHead', 1),
                       ('StreamAdvance', 1), ('GangPlayHead', 1)]:
        _add(_add(root, tag + 'Vector'), 'Element', value)
    _populate(root, NumTotalStreams=1, NumPlayStreams=1, CurrentStreamId=0, PlayingStreamId=0, PlayHeadMode=68)
    config = dictionary(SetupBA=envelope(fields(settings), version=1))
    _add(root, 'CommonConfig').append(_record('SM_Config', FieldsBlob=config, User=None, ConfigId=0,
        UserId=0, ProjId=0, SsnId=0, Name='Converted.Cfg', LockSysId=None, DbSavedTime=0, MultiSysData=None))
    _populate(root, DeletedSsnList=None, IsADeliverableProject='false', NumReader=0,
              ClipInfoSeed=0, ReelSeed=0, EDLSeed=0, RenderTextEnabled='true', RenderTextGanged='true',
              RenderTextPrefixed='true', IsAutoSave='false', ProjRef=None, Thumbnails=None)
    _add(root, 'MediaPool').append(_record('Sm2MediaPool', pool, FieldsBlob=dictionary(RootFolderRef=master),
                                          SmartFolderVec=None, StereoSource=2))
    _populate(root, ProjectVersion=15, GroupList=None)
    _add(root, 'GroupListObj').append(_record('Sm2GroupList', FieldsBlob=None, GroupList=None,
                                             LockSysId=None, DbSavedTime=0))
    _add(root, 'IsLiveCollaborationEnabled', 'false')
    _add(root, 'LockableBlobMap').append(_record('Sm2LockableBlobMap', FieldsBlob=None, LocableBlobSet=None))
    _add(root, 'PowerNodeList').append(_record('ListMgt::LmPowerNodeList', FieldsBlob=None,
                                             PowerNodes=None, LockSysId=None, DbSavedTime=0))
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
            Type='STANDARD_CLIP'))
    if not video or asset.audio_sample_rate or asset.audio_channel_count or asset.audio_frame_count:
        if not (asset.audio_sample_rate and asset.audio_frame_count and asset.audio_frame_count > 0
                and asset.audio_channel_count in (1, 2)):
            raise ValueError(f'{asset.name}: complete mono or stereo metadata required')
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


def _clip(clip, asset, identity, rate, origin, audio, clip_id, peers):
    if clip.source_in is None or clip.source_out is None:
        raise ValueError(f'{clip.id}: missing source trim')
    start = _frames(clip.record_start, rate) + origin
    duration = _frames(clip.record_end, rate) + origin - start
    trim = _frames(clip.source_in, rate)
    if duration <= 0 or _frames(clip.source_out, rate) != trim + duration:
        raise ValueError(f'{clip.id}: unsupported retime or invalid duration')
    if audio:
        if not asset.audio_channel_count or not clip.selected_audio_channels:
            raise ValueError(f'{clip.id}: missing physical audio channel selection')
        if any(not 0 <= channel < asset.audio_channel_count for channel in clip.selected_audio_channels):
            raise ValueError(f'{clip.id}: audio selection exceeds source channels')
        extent = Fraction(asset.audio_frame_count, asset.audio_sample_rate)
    else:
        if asset.video_frame_rate != rate:
            raise ValueError(f'{clip.id}: mixed frame rates need a conform map')
        extent = asset.frame_count / rate
    if clip.source_out.seconds > extent:
        raise ValueError(f'{clip.id}: trim exceeds the source duration')
    placement = {21: origin}
    if peers:
        placement[1] = dictionary(**{str(index): peer for index, peer in enumerate(peers)})
    base = fields({1: fields(placement), 4: 1})
    payload = fields({1: base, 15: 4} if audio else {1: base, 2: struct.pack('>qq', 5, -1)})
    render = 'false' if audio else 'true'
    item = _record('Sm2TiAudioClip' if audio else 'Sm2TiVideoClip', clip_id, FieldsBlob=envelope(payload),
        PrettyType=None, Name=clip.instance_name or asset.name, Start=start, Duration=duration,
        LinkedItemSync=None, WasDisbanded='false', MarkersBA=None, UiMemento=0, Flags=0, PriorityIndex=0,
        EffectFiltersBA=None, ImportExportMetadataBA=None, RenderTextEnabled=render, RenderTextGanged=render,
        RenderTextPrefixed=render, In=trim, MixedFrameRateAlignment=0, MediaRef=identity,
        MediaStartTime=float(asset.start_time or 0), MediaFilePath=asset.path, MediaReelNumber=None,
        MediaFrameRate=_rate(rate), MediaTimemapBA=struct.pack('>Bd', 2, float(extent)), LastChangedTime=0,
        LastRenderedTime=0, IsMarkedForCaching='false', IsForceConformed='true', MatchConflictState=0,
        UseOppositeSrcForLeftEye='false', UseOppositeSrcForRightEye='false', RenderCacheBA=None)
    if audio:
        _populate(item, VirtualAudioTrackBA=selector(clip.selected_audio_channels), MediaTrackIdx=0)
    else:
        _populate(item, CurrentSelectorIdx=0, IsPreConformed='false', ThumbnailDirtyFlag='true')
    return item


def _timeline(sequence: Sequence, folder, assets, ids, groups):
    rate = sequence.frame_rate
    if rate not in (24, Fraction(24000, 1001)):
        raise ValueError('Resolve archive profile requires 24 or 23.976 fps')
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
        if track.kind not in vectors or not track.enabled or track.muted or track.solo:
            raise ValueError(f'{track.id}: unsupported track kind or monitoring state')
        audio = track.kind == 'audio'
        widths = {len(clip.selected_audio_channels) for clip in track.clips}
        if audio and (len(widths) > 1 or not widths.issubset({1, 2})):
            raise ValueError(f'{track.id}: expected uniform mono or stereo channel selections')
        record = _record('Sm2TiTrack', FieldsBlob=dictionary(NumLayers=0), Type=int(audio),
                         SubType=int(audio and widths == {1}), Flags=0, Sequence=identity)
        items = _add(record, 'Items')
        for clip in track.clips:
            if clip.kind != ClipKind.MEDIA or clip.media_id not in assets or not clip.enabled:
                raise ValueError(f'{clip.id}: expected enabled direct media')
            _append(items, _clip(clip, assets[clip.media_id], ids[clip.media_id], rate, origin, audio,
                                 clip_ids[clip.id], links.get(clip.id)))
            length = max(length, _frames(clip.record_end, rate))
        _populate(record, FusionCompHolderItems=None, UserDefinedName=track.name, LayersVec=None)
        _append(vectors[track.kind], record)
    if not length:
        raise ValueError('A nonempty timeline is required')
    _populate(container, SubtitleTrackVec=None, GeometryTrackVec=None, DbSavedTime=0)
    item = _pool_item('Sm2MpTimelineClip', _id(), sequence.name, folder, None)
    timeline = _record('Sm2Timeline', handle, FieldsBlob=None, Name=sequence.name, MpTimelineClip=item.get('DbId'))
    metadata = dictionary(SeqRef=container_id, IsRenderCacheBAVersioned=True, FirstMainBusFormat=2,
                          DolbyVisionVersion=4)
    _add(timeline, 'Sequence').append(_record('Sm2Sequence', identity, FieldsBlob=metadata,
        UniqueSequenceId=_id(), MediaExtents=struct.pack('<dd', float(origin / rate), float(length / rate)),
        FrameRate=_rate(rate), Resolution=struct.pack('>QQ', sequence.width, sequence.height),
        VideoTrackVec=None, AudioTrackVec=None, Parent=handle, LastChangedTime=0, RenderCacheBA=None,
        AuxRenderCacheBA=None, UIElementsState=None, NumOutputAudioChannels=2, OutputAudioGain=0,
        PinsBA=None, ImportExportMetadataBA=None, LockSysId=None, DbSavedTime=0))
    _populate(timeline, OfflineFrameOffset=0, PTZRPresetType=0, VideoStereoSource=0, Type=0,
              EnableLTC='false', LTCSyncDelay=0, EnableAudio='false', AudioSyncDelay=0)
    _add(item, 'TimelineSharedHandle').append(timeline)
    return item, handle, container


def _documents(project, sequence, assets, full):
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
    timeline_folder = master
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
            if sequence.id in item.sequence_ids:
                timeline_folder = identity
            pending.remove(item)
    ids = {key: _id() for key in assets}
    for key, asset in assets.items():
        destination = destinations.get(key, master)
        _append(locations[destination][1], _media(asset, ids[key], destination, sequence.frame_rate))
    timeline, handle, container = _timeline(sequence, timeline_folder, assets, ids, project.sync_groups)
    _append(locations[timeline_folder][1], timeline)
    name = project.name if full else sequence.name
    documents = {'project.xml': _project(name, sequence, handle, pool, master, gallery), **folders,
                 f'SeqContainer/{container.get("DbId")}.xml': container}
    if full:
        documents['Gallery.xml'] = _record('Gallery::GyGallery', gallery, FieldsBlob=None,
                                          Views=None, MemoryView=None, LockSysId=None, DbSavedTime=0)
    return documents, ids


def _edits(sequence, ids):
    return [(track.kind, track.index, ids[clip.media_id], clip.record_start.seconds, clip.record_end.seconds,
             clip.source_in.seconds if clip.source_in else None, clip.source_out.seconds if clip.source_out else None)
            for track in sorted(sequence.tracks, key=lambda item: (item.kind, item.index)) for clip in track.clips]


def _verify(path, sequence, assets, ids):
    restored = read_resolve_project(path).project
    expected = {ids[key]: asset.path for key, asset in assets.items()}
    if {asset.id: asset.path for asset in restored.assets} != expected:
        raise ValueError('Resolve read-back changed source references or paths')
    if len(restored.sequences) != 1:
        raise ValueError('Resolve read-back did not recover one timeline')
    result = restored.sequences[0]
    if ((result.name, result.frame_rate, result.width, result.height) !=
            (sequence.name, sequence.frame_rate, sequence.width, sequence.height)
            or _edits(result, {key: key for key in expected}) != _edits(sequence, ids)):
        raise ValueError('Resolve read-back changed timeline settings, placements or source trims')


def write_resolve_project(project: Project, output: str | Path, *, source_warnings=(),
                          allow_lossy=False) -> ConversionReport:
    path = Path(output)
    target = path.suffix.lower().lstrip('.')
    if target not in ('drp', 'drt'):
        raise ValueError('Resolve output must have the matching .drp or .drt extension')
    plan = plan_resolve(project)
    if len(plan.timelines) != 1 or len(project.sequences) != 1 or project.multicam_sources:
        raise ValueError('Resolve archive requires one editorial sequence without nests or multicams')
    sequence = project.sequences[0]
    required = set(plan.timelines[0].media_ids)
    assets = {asset.id: asset for asset in project.assets if target == 'drp' or asset.id in required}
    report = ConversionReport('prproj', target, writer_profile='resolve20-straight-cuts')
    report.issues.extend(ConversionIssue(IssueSeverity.WARNING, 'reader', text) for text in source_warnings)
    report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'resolve-import',
        'Structural check only. Verify import, relinking, playback and editability in Resolve.'))
    report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'straight-cuts',
        'Straight cuts only. Effects, markers, transitions, proxy attachments and mixing are not transferred. '
        'Check A/V linking and channel assignments.'))
    if report.blocked(allow_lossy):
        return report
    try:
        documents, ids = _documents(project, sequence, assets, target == 'drp')
    except (struct.error, OverflowError) as exc:
        raise ValueError('Resolve metadata exceeds supported field sizes') from exc
    header = b'<?xml version="1.0" encoding="UTF-8"?>\n<!--DbAppVer="20.3.2.0009" DbPrjVer="15"-->\n'
    with tempfile.TemporaryDirectory() as directory:
        staged = Path(directory) / ('export.' + target)
        with ZipFile(staged, 'w', compression=ZIP_DEFLATED) as archive:
            for member, root in documents.items():
                archive.writestr(member, header + ET.tostring(root, encoding='utf-8'))
        _verify(staged, sequence, assets, ids)
        with staged.open('rb') as source, path.open('xb') as destination:
            shutil.copyfileobj(source, destination)
    report.output_path = str(path)
    return report
