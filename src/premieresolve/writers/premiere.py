"""Loss-gated Premiere project serialization."""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from fractions import Fraction
import gzip
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import uuid
import xml.etree.ElementTree as ET

from premieresolve.converters.report import ConversionIssue, ConversionReport, IssueSeverity, SourceOmission
from premieresolve.converters.resolve_audio import premiere_volume_level
from premieresolve.model import Clip, ClipKind, Marker, MediaAsset, Project, Sequence, Time
from premieresolve.readers.premiere import MARKER_COLORS, TICKS_PER_SECOND
from premieresolve.versions import select_writer_profile
from premieresolve.validation import validate_project
from premieresolve.writers.premiere_settings import PROJECT_SETTINGS_OBJECTS, PROJECT_SETTINGS_REFS
from premieresolve.writers.lumetri import add_lumetri
from premieresolve.graphics import add_graphic


_CLASSES = {
    'TimeRemapping': ('ace5148e-9c9b-40ed-9f82-64cb67308464', '2', False),
    'TimeComponentParam': ('278ae1f9-ab7b-4dff-a53c-21029a399a9d', '9', False),
    "Project": ("62ad66dd-0dcd-42da-a660-6d8fbde94876", "45", False),
    "RootProjectItem": ("1c307a89-9318-47d7-a583-bf2553736543", "1", True),
    "BinProjectItem": ("dbfd6653-24da-480e-a35e-ba45e9504e4b", "1", True),
    "ClipProjectItem": ("cb4e0ed7-aca1-4171-8525-e3658dec06dd", "1", True),
    "Sequence": ("6a15d903-8739-11d5-af2d-9b7855ad8974", "12", True),
    "Link": ("149d4ea5-a7d4-4b34-9bb7-16d783904bf2", "1", False),
    "VideoTrackGroup": ("9e9abf7a-0918-49c2-91ae-991b5dde77bb", "13", False),
    "AudioTrackGroup": ("9b9238b9-53a8-4cc3-b03f-b36246d052e6", "6", False),
    "DataTrackGroup": ("b714b71d-6838-48dd-9b77-db19088ced7e", "1", False),
    "ClipLoggingInfo": ("77ab7fdd-dcdf-465d-9906-7a330ca1e738", "10", False),
    "ClipChannelGroupVectorSerializer": ("a3127a8c-95d4-456e-a7f5-171b3f922426", "1", False),
    "ClipChannelVectorSerializer": ("333d203b-3a53-4195-8894-fc7523ff3dc7", "1", False),
    "ClipChannelSerializer": ("5c89aa7a-89a6-4483-becd-f2b1def42316", "1", False),
    "VideoClipTrack": ("f68dcd81-8805-11d5-af2d-9bfa89d4ddd4", "1", True),
    "AudioClipTrack": ("097f6203-99ae-11d5-84f2-8cf14bde7040", "7", True),
    "VideoClipTrackItem": ("368b0406-29e3-4923-9fcd-094fbf9a1089", "8", False),
    "AudioClipTrackItem": ("064ec682-9ba6-11d5-af2d-9ca32c7d6164", "11", False),
    "SubClip": ("e0c58dc9-dbdd-4166-aef7-5db7e3f22e84", "6", False),
    "VideoClip": ("9308dbef-2440-4acb-9ab2-953b9a4e82ec", "11", False),
    "AudioClip": ("b8830d03-de02-41ee-84ec-fe566dc70cd9", "8", False),
    "VideoMediaSource": ("e64ddf74-8fac-4682-8aa8-0e0ca2248949", "2", False),
    "AudioMediaSource": ("f588da05-fc2a-4fbc-9383-74d653b379e3", "2", False),
    "SecondaryContent": ("f9d004b5-cb04-4e2f-af6f-64fadc2c4be9", "1", False),
    "AudioMixTrack": ("4b1d8400-e89e-11d5-abc4-a1a13b1e80a0", "4", False),
    "AudioTrackInlet": ("be3af080-e8c6-11d5-abc4-a1c6d5dee670", "4", False),
    "DefaultPanProcessor": ("33a94282-ee2c-11d5-abc4-c1cd7f9e3c10", "2", False),
    "StereoToStereoPanProcessor": ("7bf86a01-efbe-11d5-abc4-c1ce2b1e9090", "1", False),
    "AudioFader": ("1a38c583-ed5c-11d5-abc4-c1cbf61ec590", "3", False),
    "AudioMeter": ("72ea4700-f615-11d5-abc4-c186585e63e0", "2", False),
    "AudioComponentParam": ("a714635e-a628-4b27-9d59-77eba47dbc1a", "10", False),
    "AudioFilterComponent": ("d77a90a0-6c9e-44bf-9b20-de8c21168fe1", "4", False),
    "VideoSequenceSource": ("4752dfa9-7a7e-4a3b-a25b-cafde1a8d036", "3", False),
    "AudioSequenceSource": ("e8d4cc83-38cb-491f-9d94-e5f7e3b205ee", "7", False),
    "Media": ("7a5c103e-f3ac-4391-b6b4-7cc3d2f9a7ff", "30", True),
    "MasterClip": ("fb11c33a-b0a9-4465-aa94-b6d5db2628cf", "12", True),
    "VideoStream": ("a36e4719-3ec6-4a0c-ab11-8b4aab377aa5", "23", False),
    "AudioStream": ("0b5cf52f-2b85-4863-890b-8844b64ecfe9", "8", False),
    "VideoComponentChain": ("0970e08a-f58f-4108-b29a-1a717b8e12e2", "3", False),
    "VideoFilterComponent": ("d10da199-beea-4dd1-b941-ed3a78766d50", "9", False),
    "VideoTransitionTrackItem": ("3eeaed31-f78e-4144-b8e8-077656517181", "6", False),
    "AudioTransitionTrackItem": ("23f687b6-9c5a-42f4-bea1-e7b3e28e7082", "4", False),
    "PointComponentParam": ("ca81d347-309b-44d2-acc7-1c572efb973c", "4", False),
    "VideoComponentParam": ("fe47129e-6c94-4fc0-95d5-c056a517aaf3", "10", False),
    "ArbVideoComponentParam": ("313e54d4-6903-49ad-b0bf-8262cdd10f4e", "3", False),
    "AudioComponentChain": ("3cb131d1-d3c0-47ae-a19a-bdf75ea11674", "4", False),
    "Markers": ("bee50706-b524-416c-9f03-b596ce5f6866", "4", False),
    "Marker": ("a45508e0-3ff7-4d04-90a7-2e0dfff4c910", "3", False),
}
_VIDEO = "228cda18-3625-4d2d-951e-348879e4ed93"
_DATA = "d8143ffe-eec4-4d2a-a909-d5f7bf094dc5"
# Channel layouts as the validated V8 output writes them for mono and stereo recordings.
_AUDIO_LAYOUTS = {
    1: '[{"channellabel":0}]',
    2: '[{"channellabel":100},{"channellabel":101}]',
}
# Copied from the validated V8 output; identifies the media implementation Premiere writes.
_MEDIA_IMPLEMENTATION_ID = "1fa18bfa-255c-44b1-ad73-56bcd99fceaf"
_AUDIO = "80b8e3d5-6dca-4195-aefb-cb5f407ab009"


def _node(parent: ET.Element, tag: str, text: object | None = None, **attrs: str) -> ET.Element:
    child = ET.SubElement(parent, tag, attrs)
    if text is not None:
        child.text = str(text)
    return child


def _audio_layout(count: int) -> str:
    if not 1 <= count <= 256:
        raise ValueError(f"Unsupported audio channel count: {count}")
    if count in _AUDIO_LAYOUTS:
        return _AUDIO_LAYOUTS[count]
    return json.dumps([{"channellabel": 0}] * count, separators=(",", ":"))


def _versioned(parent: ET.Element, tag: str, version: int = 1) -> ET.Element:
    return _node(parent, tag, Version=str(version))


class _Builder:
    def __init__(self) -> None:
        self.root = ET.Element("PremiereData", Version="3")
        self.next_id = 1
        self.next_node_id = 1_000_001
        self.audio_channels: dict[ET.Element, tuple[int, ...]] = {}
        self.audio_rates = {}
        self.gain_count = self.fade_count = self.skipped_fades = 0
        self.automated_levels = self.skipped_levels = 0
        self.quantized = 0
        self.frame_size = (1920, 1080)
        self.video_sizes = {}
        self.marker_collections = {}
        self.motion_count = 0
        self.title_count = 0
        self.lut_count = 0
        self.missing_luts = Counter()
        self.grade_count = 0
        # Object versions from the writer profile; empty means the _CLASSES defaults.
        self.class_versions: dict[str, str] = {}

    def object(self, kind: str) -> ET.Element:
        class_id, version, uid = _CLASSES[kind]
        version = self.class_versions.get(kind, version)
        identity = str(uuid.uuid4()) if uid else str(self.next_id)
        if not uid:
            self.next_id += 1
        return ET.SubElement(
            self.root, kind, {"ObjectUID" if uid else "ObjectID": identity,
                              "ClassID": class_id, "Version": version}
        )

    def ref(self, parent: ET.Element, tag: str, target: ET.Element, **attrs: str) -> ET.Element:
        uid = target.get("ObjectUID")
        identifier = uid or target.get("ObjectID")
        if identifier is None:
            raise ValueError(f"{target.tag} lacks an object identifier")
        attrs["ObjectURef" if uid else "ObjectRef"] = identifier
        return _node(parent, tag, **attrs)

    def ticks(self, time: Time) -> int:
        ticks = time.seconds * TICKS_PER_SECOND
        if ticks.denominator == 1:
            return ticks.numerator
        self.quantized += 1
        value = abs(ticks.numerator)
        rounded = (2 * value + ticks.denominator) // (2 * ticks.denominator)
        return rounded if ticks >= 0 else -rounded

    def item(self, name: str, master: ET.Element) -> ET.Element:
        item = self.object("ClipProjectItem")
        properties = _versioned(item, "ProjectItem")
        _node(properties, "Name", name)
        self.ref(item, "MasterClip", master)
        return item

    def chain(self, kind: str) -> ET.Element:
        chain = self.object(f"{kind}ComponentChain")
        component = _versioned(chain, "ComponentChain", 3)
        _versioned(component, "Components")
        return chain

    def sequence_markers(self, sequence: ET.Element, markers: tuple[Marker, ...], rate: Fraction) -> None:
        collection = self.object("Markers")
        self.marker_collections[sequence] = collection
        self.ref(_versioned(sequence, "MarkerOwner"), "Markers", collection)
        entries = _versioned(collection, "Markers")
        records = sorted(((str(uuid.uuid4()), marker) for marker in markers), key=lambda x: x[0])
        for index, (marker_id, marker) in enumerate(records):
            entry = _versioned(entries, "Marker")
            entry.set("Index", str(index))
            _node(entry, "First", marker_id)
            record = self.object("Marker")
            self.ref(entry, "Second", record)
            data: dict[str, object] = {
                "mMarkerID": marker_id,
                "mName": marker.name,
                "mStartTime": {"ticks": self.ticks(marker.time)},
                "mType": marker.native_type or "Comment",
            }
            cues = []
            if marker.custom_data:
                try:
                    payload = json.loads(marker.custom_data)
                except (ValueError, RecursionError):
                    payload = None
                extra = payload.get('DVAMarker') if isinstance(payload, dict) else None
                if isinstance(extra, dict):
                    existing = extra.get('mCuePointList')
                    if isinstance(existing, list):
                        cues.extend(cue for cue in existing if isinstance(cue, dict)
                                    and isinstance(cue.get('mKey'), str) and isinstance(cue.get('mValue'), str)
                                    and not cue['mKey'].startswith('keywordExtDVAv1_'))
                else:
                    cues.append({'mKey': 'PremiereSolve.Resolve.CustomData', 'mValue': marker.custom_data})
            if marker.color in MARKER_COLORS:
                cues.append({
                    "mKey": f"keywordExtDVAv1_{uuid.uuid4()}",
                    "mValue": json.dumps({"color": MARKER_COLORS[marker.color]}, separators=(",", ":")),
                })
            if cues:
                data['mCuePointList'] = cues
            if marker.duration is not None and marker.duration.in_rate(rate) > 1:
                data["mDuration"] = {"ticks": self.ticks(marker.duration)}
            if marker.comment is not None:
                data["mComment"] = marker.comment
            if marker.location is not None:
                data["mLocation"] = marker.location
            if marker.target is not None:
                data["mTarget"] = marker.target
            _node(record, "DVAMarker", json.dumps({"DVAMarker": data}, ensure_ascii=False,
                                                  sort_keys=True, separators=(",", ":")))
        _node(collection, "ByGUID", "byGUID")
        _node(collection, "LastMetadataState", "00000000-0000-0000-0000-000000000000")
        _node(collection, "LastContentState", "00000000-0000-0000-0000-000000000000")

    def source(self, kind: str, target: ET.Element, duration: int) -> ET.Element:
        sequence = target.tag == "Sequence"
        source = self.object(f"{kind}{'Sequence' if sequence else 'Media'}Source")
        if kind == "Video" and target in self.marker_collections:
            self.marker_collections[source] = self.marker_collections[target]
        core = _versioned(source, "SequenceSource" if sequence else "MediaSource", 4)
        _versioned(core, "Content", 10)
        self.ref(core, "Sequence" if sequence else "Media", target)
        _node(source, "OriginalDuration", duration)
        return source

    def source_clip(
        self, kind: str, source: ET.Element, start: int | None = None, end: int | None = None
    ) -> ET.Element:
        clip = self.object(f"{kind}Clip")
        core = _versioned(clip, "Clip", 18)
        if start is not None and source in self.marker_collections:
            self.ref(_versioned(core, "MarkerOwner"), "Markers", self.marker_collections[source])
        self.ref(core, "Source", source)
        _node(core, "ClipID", str(uuid.uuid4()))
        _node(core, "InUse", "true")
        if start is not None and end is not None:
            _node(core, "InPoint", start)
            _node(core, "OutPoint", end)
        return clip

    def channel_selection(
        self, clip: ET.Element, source: ET.Element, channels: tuple[int, ...]
    ) -> None:
        """Select physical channels of an audio media source, as Premiere stores them."""
        contents = _versioned(clip, "SecondaryContents")
        for index, channel in enumerate(channels):
            content = self.object("SecondaryContent")
            self.ref(content, "Content", source)
            _node(content, "ChannelIndex", channel)
            self.ref(contents, "SecondaryContentItem", content, Index=str(index))

    def audio_mapping(self, master: ET.Element, channel_groups: tuple[tuple[int, ...], ...]) -> None:
        groups = self.object("ClipChannelGroupVectorSerializer")
        self.ref(master, "AudioClipChannelGroups", groups)
        vectors = _versioned(groups, "ClipChannelVectors")
        for group_index, channels in enumerate(channel_groups):
            vector = self.object("ClipChannelVectorSerializer")
            self.ref(vectors, "ClipChannelVectorItem", vector, Index=str(group_index))
            entries = _versioned(vector, "ClipChannels")
            for position, index in enumerate(channels):
                channel = self.object("ClipChannelSerializer")
                _node(channel, "SourceClipIndex", 0)
                _node(channel, "mSourceChannelIndex", index)
                self.ref(entries, "ClipChannelItem", channel, Index=str(position))
            _node(vector, "ChannelType", len(channels) - 1)

    def master(
        self, name: str, target: ET.Element, kinds: set[str], duration: int,
        channel_count: int | None = None, frame_rate: Fraction | None = None,
        audio_duration: int | None = None,
    ) -> tuple[ET.Element, dict[str, ET.Element]]:
        master = self.object("MasterClip")
        _node(_versioned(master, "Node"), "ID", self.next_node_id)
        self.next_node_id += 1
        logging = self.object("ClipLoggingInfo")
        _node(logging, "ClipName", name)
        _node(logging, "MediaInPoint", 0)
        _node(logging, "MediaOutPoint", duration)
        if frame_rate:
            _node(logging, "MediaFrameRate", self.ticks(Time(Fraction(1), frame_rate)))
        self.ref(master, "LoggingInfo", logging)
        channels = tuple(range(channel_count or 0)) if "Audio" in kinds else ()
        if channels:
            channel_groups = (channels,) if len(channels) <= 2 else tuple((index,) for index in channels)
            chains = _versioned(master, "AudioComponentChains")
            for index, group in enumerate(channel_groups):
                chain = self.object("AudioComponentChain")
                _node(chain, "DefaultVol", "true")
                _node(chain, "DefaultVolumeComponentID", 1)
                if len(group) == 2:
                    _node(chain, "DefaultChannelVolumeComponentID", 2)
                _versioned(chain, "ComponentChain", 3)
                self.ref(chains, "AudioComponentChain", chain, Index=str(index))
        clips = _versioned(master, "Clips")
        sources = {}
        for kind in ("Video", "Audio"):
            if kind not in kinds:
                continue
            source = self.source(kind, target, (audio_duration or duration) if kind == "Audio" else duration)
            sources[kind] = source
            clip = self.source_clip(kind, source)
            if kind == "Audio" and channels:
                self.audio_channels[source] = channels
                self.channel_selection(clip, source, channels)
                _node(clip, "AudioChannelLayout", _audio_layout(len(channels)))
                _node(clip, "Gain", 1)
            self.ref(clips, "Clip", clip, Index=str(len(clips)))
        if channels:
            self.audio_mapping(master, channel_groups)
        _node(master, "Name", name)
        return master, sources

    def video_time_map(self, core, clip, source, origin):
        duration = clip.record_end.seconds - clip.record_start.seconds
        if clip.time_map[0][0] != 0 or clip.time_map[-1][0] != duration:
            raise ValueError(f'{clip.id}: incomplete video time map')
        extent = Fraction(int(source.findtext('OriginalDuration')), TICKS_PER_SECOND)
        keys = []
        previous = None
        if origin > 0 and clip.time_map[0][1] == Fraction(origin, TICKS_PER_SECOND):
            keys.append('0,0.000000000000000000000000,6,0,0,0,0,0;')
        for record, position in clip.time_map:
            tick = origin + self.ticks(Time(record))
            if previous is not None and tick <= previous:
                raise ValueError(f'{clip.id}: overlapping speed keys')
            if not 0 <= position <= extent:
                raise ValueError(f'{clip.id}: speed key outside source duration')
            keys.append(f'{tick},{float(position):.24f},6,0,0,0,0,0;')
            previous = tick
        remaining = self.ticks(Time(extent - clip.time_map[-1][1]))
        if remaining > 0 and clip.time_map[-1][1] > clip.time_map[-2][1]:
            keys.append(f'{previous + remaining},{float(extent):.24f},6,0,0,0,0,0;')
        remap = self.object('TimeRemapping')
        parameter = self.object('TimeComponentParam')
        reference = self.ref(core, 'TimeRemapping', remap)
        core.remove(reference)
        core.insert(list(core).index(core.find('Source')) + 1, reference)
        self.ref(remap, 'Keyframes', parameter)
        _node(parameter, 'Name', 'Speed')
        _node(parameter, 'IsTimeVarying', 'true')
        _node(parameter, 'IsLocked', 'false')
        _node(parameter, 'DiscontinuousInterpolate', 'false')
        _node(parameter, 'LowerBound', 0)
        _node(parameter, 'UpperBound', format(float(extent), '.17g'))
        _node(parameter, 'StartKeyframe', '-91445760000000000,0.000000000000000000000000,0,0,0,0,0,0')
        _node(parameter, 'Keyframes', ''.join(keys))
        _node(parameter, 'CurrentValue', 0)
        _node(parameter, 'ParameterID', -1)

    def timeline_clip(
        self, parent: ET.Element, clip: Clip, kind: str, name: str,
        master: ET.Element, source: ET.Element, index: int,
        selected_track_index: int | None = None,
    ) -> ET.Element:
        start, end = self.ticks(clip.record_start), self.ticks(clip.record_end)
        source_in = clip.source_in or Time(Fraction(0))
        source_out = clip.source_out or Time(
            source_in.seconds + clip.record_end.seconds - clip.record_start.seconds
        )
        source_start, source_end = self.ticks(source_in), self.ticks(source_out)
        speed = None
        if len(clip.time_map) == 2:
            (origin, first), (finish, last) = clip.time_map
            if origin != 0 or finish != clip.record_end.seconds - clip.record_start.seconds:
                raise ValueError(f'{clip.id}: retime does not cover the visible edit')
            speed = (last - first) / finish
        elif kind == 'Video' and len(clip.time_map) > 2:
            source_end = source_start + end - start
        if end <= start or source_end < source_start or (source_end == source_start and speed != 0):
            raise ValueError(f"Clip {clip.id!r} has an invalid or quantized-empty range")
        clip_source = self.source_clip(kind, source, source_start, source_end)
        if speed is not None:
            core = clip_source.find('Clip')
            if speed < 0:
                _node(core, 'PlayBackwards', 'true')
            if abs(speed) != 1:
                _node(core, 'PlaybackSpeed', format(float(abs(speed)), '.17g'))
        elif kind == 'Video' and len(clip.time_map) > 2:
            self.video_time_map(clip_source.find('Clip'), clip, source, source_start)
        if kind == 'Video' and clip.time_interpolation is not None:
            _node(clip_source, 'TimeInterpolationType', clip.time_interpolation)
        if clip.kind is ClipKind.ADJUSTMENT:
            _node(clip_source, "AdjustmentLayer", "true")
        if kind == "Audio":
            channels = clip.selected_audio_channels or self.audio_channels.get(source, ())
            if channels:
                self.channel_selection(clip_source, source, channels)
                _node(clip_source, "AudioChannelLayout", _audio_layout(len(channels)))
            _node(clip_source, "Gain", format(10 ** (clip.audio_gain_db / 20), ".15g"))
            self.gain_count += int(bool(clip.audio_gain_db))
        if selected_track_index is not None:
            core = clip_source.find("Clip")
            assert core is not None
            _node(core, "SelectedTrackIndex", selected_track_index)
            _node(core, "IsMulticam", "true")
        subclip = self.object("SubClip")
        self.ref(subclip, "Clip", clip_source)
        self.ref(subclip, "MasterClip", master)
        if kind == "Audio" and len(self.audio_channels.get(source, ())) > 2 and len(channels) == 1:
            _node(subclip, "OrigChGrp", channels[0])
        _node(subclip, "Name", clip.instance_name or name)
        item = self.object(f"{kind}ClipTrackItem")
        item_core = _versioned(item, "ClipTrackItem", 8)
        owner = _versioned(item_core, "ComponentOwner")
        size = self.video_sizes.get(source, self.frame_size)
        chain = self.video_chain(clip, size, source_start) if kind == "Video" else self.chain(kind)
        if kind == 'Audio' and clip.audio_level_keys:
            try:
                if len(channels) not in (1, 2) or clip.fade_in or clip.fade_out:
                    raise ValueError('Unsupported volume stack')
                points = {self.ticks(key.time): format(premiere_volume_level(key.value), '.15g')
                          for key in clip.audio_level_keys if key.interpolation == 'linear'}
                if (len(points) != len(clip.audio_level_keys) or list(points) != sorted(points)
                        or min(points) < 0):
                    raise ValueError('Unsupported volume timing')
            except ValueError:
                self.skipped_levels += 1
            else:
                self.audio_volume(chain, len(channels), self.audio_rates.get(source, 48000), points)
                self.automated_levels += 1
        if kind == "Audio" and (clip.fade_in or clip.fade_out):
            if len(channels) in (1, 2):
                self.audio_fades(chain, clip, len(channels), self.audio_rates.get(source, 48000),
                                 source_start, source_end)
            else:
                self.skipped_fades += 1
        if kind == "Video":
            graphic = clip.kind is ClipKind.TITLE and clip.title_text
            if clip.grade_version:
                self.grade_count += 1
            if graphic or clip.lut_paths:
                core = chain.find("ComponentChain")
                effects = core.find("Components")
                if effects is None:
                    effects = _versioned(core, "Components")
                if graphic:
                    add_graphic(self, effects, clip)
                    self.title_count += 1
                first_id = 5 if graphic else 4 if clip.kind is ClipKind.ADJUSTMENT and len(effects) else 3
                for effect_id, path in enumerate(clip.lut_paths, first_id):
                    add_lumetri(self, effects, path, effect_id)
                    self.lut_count += 1
            else:
                self.missing_luts.update(clip.lut_names)
        self.ref(owner, "Components", chain)
        timeline = _versioned(item_core, "TrackItem", 4)
        _node(timeline, "Start", start)
        _node(timeline, "End", end)
        self.ref(item_core, "SubClip", subclip)
        if not clip.enabled:
            _node(item_core, "IsMuted", "true")
        if kind == "Video":
            width, height = size
            _node(item, "ToneMapSettings", '{"peak":-1,"version":2}')
            _node(item, "FrameRect", f"0,0,{width},{height}")
            _node(item, "PixelAspectRatio", "1,1")
        else:
            _node(item, "ID", str(uuid.uuid4()))
        self.ref(parent, "TrackItem", item, Index=str(index))
        return item

    def linked_selections(self, project, sequences, written, report):
        counts = Counter(member for group in project.sync_groups for member in group.member_ids)
        exported = 0
        for group in project.sync_groups:
            members = group.member_ids
            owners = {written[member][0] for member in members if written.get(member)}
            if (len(owners) != 1 or len(members) < 2 or
                    any(not written.get(member) or counts[member] != 1 for member in members)):
                report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'linked-selection-omitted',
                    'Missing, overlapping or cross-sequence linked items; clips left in place.', group.id))
                continue
            owner, = owners
            container = sequences[owner].find('PersistentGroupContainer/LinkContainer')
            links = container.find('Links')
            if links is None:
                links = _versioned(container, 'Links')
            link = self.object('Link')
            self.ref(links, 'Link', link, Index=str(len(links)))
            items = _versioned(_versioned(link, 'TrackItemGroup'), 'TrackItems')
            for member in members:
                self.ref(items, 'TrackItem', written[member][1], Index=str(len(items)))
            exported += 1
        if exported:
            report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'linked-selections-written',
                f'Wrote {exported} linked selections without moving clips. Check linked editing in Premiere.'))

    def dissolve_component(self, item, transition, match):
        effect = self.object('VideoFilterComponent')
        self.ref(item, 'VideoFilterComponent', effect)
        component = _versioned(effect, 'Component', 7)
        params = _versioned(component, 'Params')
        for identifier, name, kind, value, lower, upper, control in _dissolve_controls(transition):
            tag = {'point': 'PointComponentParam', 'curve': 'ArbVideoComponentParam'}.get(kind, 'VideoComponentParam')
            param = self.object(tag)
            if kind in _DISSOLVE_CLASSES:
                param.set('ClassID', _DISSOLVE_CLASSES[kind])
            self.ref(params, 'Param', param, Index=str(len(params)))
            if name:
                _node(param, 'Name', name)
            if control is not None:
                _node(param, 'ParameterControlType', control)
            if kind == 'enum':
                _node(param, 'DiscontinuousInterpolate', 'true')
            _node(param, 'ParameterID', identifier)
            if kind == 'curve':
                _node(param, 'StartKeyframePosition', -91445760000000000)
            else:
                suffix = ',5,4,0,0,0,0' if kind == 'point' else ''
                _node(param, 'StartKeyframe', f'-91445760000000000,{value},0,0,0,0,0,0{suffix}')
            if lower is not None:
                _node(param, 'LowerBound', lower)
            if upper is not None:
                _node(param, 'UpperBound', upper)
        _node(component, 'DisplayName', transition.name)
        _node(effect, 'VideoFilterType', 2)
        _node(effect, 'MatchName', match)

    def track_transition(self, parent, kind, transition, written):
        video = {'Cross Dissolve': 'AE.AE_Impact_Dissolve', 'Dip to Black': 'AE.AE_Impact_Dip_To_Black'}
        audio = {'Constant Gain': 'Constant Gain', 'Constant Power': 'Constant Power'}
        match = (video if kind == 'Video' else audio).get(transition.name)
        if not match or transition.alignment is None:
            raise ValueError('unsupported preset or unknown alignment')
        cut = transition.record_start.seconds + transition.alignment.seconds
        outgoing = [core for clip, core in written if clip.record_end.seconds == cut]
        incoming = [core for clip, core in written if clip.record_start.seconds == cut]
        if (not transition.record_start.seconds <= cut <= transition.record_end.seconds
                or len(outgoing) != 1 or len(incoming) != 1
                or outgoing[0].find('TailTransition') is not None or incoming[0].find('HeadTransition') is not None):
            raise ValueError('no unique available pair of written clips')
        item = self.object(f'{kind}TransitionTrackItem')
        core = _versioned(item, 'TransitionTrackItem', 3)
        span = _versioned(core, 'TrackItem', 4)
        _node(span, 'Start', self.ticks(transition.record_start))
        _node(span, 'End', self.ticks(transition.record_end))
        _node(core, 'HasOutgoingClip', 'true')
        _node(core, 'HasIncomingClip', 'true')
        _node(core, 'DisplayName', transition.name)
        _node(core, 'MatchName', match)
        _node(core, 'Alignment', self.ticks(transition.alignment))
        if kind == 'Video':
            self.dissolve_component(item, transition, match)
        else:
            _node(item, 'AudioChannelLayout', _audio_layout(2))
            if match == 'Constant Gain':
                _node(item, 'FadeShapeType', 0)
                _node(item, 'FadeShapeValue', 0)
        items = parent.find('TrackItems')
        if items is None:
            items = ET.Element('TrackItems', Version='1')
            parent.insert(0, items)
        self.ref(items, 'TrackItem', item, Index=str(len(items)))
        self.ref(outgoing[0], 'TailTransition', item)
        self.ref(incoming[0], 'HeadTransition', item)

    def audio_fades(self, chain, clip, channels, rate, start, end):
        incoming = self.ticks(clip.fade_in) if clip.fade_in else 0
        outgoing = self.ticks(clip.fade_out) if clip.fade_out else 0
        if incoming + outgoing > end - start or not (incoming or outgoing):
            self.skipped_fades += 1
            return
        unity = "0.177827939391"
        points = {start: "0" if incoming else unity, end: "0" if outgoing else unity}
        points[start + incoming] = points[end - outgoing] = unity
        self.audio_volume(chain, channels, rate, points)
        self.fade_count += 1

    def audio_volume(self, chain, channels, rate, points):
        start = min(points)
        volume = self.object("AudioFilterComponent")
        self.ref(chain.find("ComponentChain/Components"), "Component", volume, Index="0")
        audio = _versioned(volume, "AudioComponent", 3)
        component = _versioned(audio, "Component", 7)
        params = _versioned(component, "Params")
        mute = self.object("AudioComponentParam")
        mute.set("ClassID", "32657501-3aa4-445f-a49b-d09ecb9fa1ae")
        _node(mute, "IsTimeVarying", "false")
        _node(mute, "RangeLocked", "false")
        _node(mute, "Name", "Mute")
        level = self.object("AudioComponentParam")
        _node(level, "IsTimeVarying", "true")
        _node(level, "StartKeyframe", f"-91445760000000000,{points[start]},0,0,0,0,0,0")
        _node(level, "CurrentValue", points[start])
        _node(level, "Keyframes", "".join(f"{tick},{value},0,0,0,0,0,0;" for tick, value in sorted(points.items())))
        _node(level, "UnitsString", "dB")
        _node(level, "Name", "Level")
        self.ref(params, "Param", mute, Index="0")
        self.ref(params, "Param", level, Index="1")
        _node(component, "ID", 1)
        _node(component, "Intrinsic", "true")
        _node(audio, "AudioChannelLayout", _audio_layout(channels))
        _node(audio, "AudioComponentType", 0)
        _node(audio, "ChannelType", channels - 1)
        _node(audio, "FrameRate", self.ticks(Time(Fraction(1, rate))))
        label, layout = ("Mono", [0]) if channels == 1 else ("Stereo", [100, 101])
        _node(volume, "FilterPreset", 0)
        _node(volume, "ChannelConfigData", json.dumps({
            direction.lower(): [{"layout": layout, "name": f"{label} {direction}", "type": 0}]
            for direction in ("In", "Out")
        }, separators=(",", ":")))
        _node(volume, "FilterMatchName", f"Internal Volume {label}")
        _node(volume, "FilterIndex", -1)

    def video_chain(self, clip: Clip, size: tuple[int, int], source_start: int) -> ET.Element:
        chain = self.object("VideoComponentChain")
        transform = clip.transform
        mapped = bool(transform and tuple(axis.name for axis in transform.scale) ==
                      ("Resolve Zoom X", "Resolve Zoom Y") and len(transform.position) == 2)
        fit = min(self.frame_size[0] / size[0], self.frame_size[1] / size[1]) * 100
        angle = (transform.rotation[0] if transform and len(transform.rotation) == 1
                 and transform.rotation[0].name == 'Resolve Rotation' else None)
        default = not mapped and angle is None and fit == 100
        adjustment = clip.kind is ClipKind.ADJUSTMENT
        if default or adjustment:
            _node(chain, "DefaultMotion", "true")
        _node(chain, "DefaultOpacity", "true")
        if default or adjustment:
            _node(chain, "DefaultMotionComponentID", 1)
        _node(chain, "DefaultOpacityComponentID", 2)
        core = _versioned(chain, "ComponentChain", 3)
        if default:
            return chain
        motion = self.object("VideoFilterComponent")
        self.ref(_versioned(core, "Components"), "Component", motion, Index="0")
        component = _versioned(motion, "Component", 7)
        params = _versioned(component, "Params")
        position = anchor = "0.5:0.5"
        scale = width = fit
        rotation = 0
        animated = {}
        uniform = True
        if angle is not None:
            rotation = -angle.value
            if angle.keyframes:
                animated[5] = [(source_start + self.ticks(key.time), -key.value) for key in angle.keyframes]
        if mapped or angle is not None:
            self.motion_count += 1
        if mapped:
            horizontal, vertical = transform.position
            zoom_x, zoom_y = transform.scale
            position = f"{0.5 + horizontal.value}:{0.5 - vertical.value}"
            scale, width = zoom_y.value * fit, zoom_x.value * fit
            uniform = scale == width and zoom_x.keyframes == zoom_y.keyframes
            for index, axis in ((2, zoom_y), (3, zoom_x)):
                if axis.keyframes and (index == 2 or not uniform):
                    animated[index] = [(source_start + self.ticks(key.time), key.value * fit) for key in axis.keyframes]
            positions = sorted({key.time.seconds for axis in transform.position for key in axis.keyframes})
            if positions:
                animated[1] = [(source_start + self.ticks(Time(moment)),
                                f"{0.5 + _axis_value(horizontal, moment)}:{0.5 - _axis_value(vertical, moment)}")
                               for moment in positions]
        if adjustment:
            self.adjustment_transform(motion, component, params, position, scale, width, uniform, rotation, animated)
            return chain
        for index, (name, value) in enumerate((
            ("Position", position), ("Scale", scale), ("Scale Width", width), (" ", str(uniform).lower()),
            ("Rotation", rotation), ("Anchor Point", anchor), ("Anti-flicker Filter", 0),
            ("Crop Left", 0), ("Crop Top", 0), ("Crop Right", 0), ("Crop Bottom", 0),
        ), 1):
            point = index in (1, 6)
            param = self.object("PointComponentParam" if point else "VideoComponentParam")
            if index == 4:
                param.set("ClassID", "cc12343e-f113-4d3b-ae05-b287db77d461")
            if index == 7:
                param.set("ClassID", "a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542")
            self.ref(params, "Param", param, Index=str(index - 1))
            _node(param, "ParameterID", index)
            if index in (2, 3):
                _node(param, "UpperUIBound", 200)
            if index == 5:
                _node(param, "ParameterControlType", 3)
            if index in animated:
                _node(param, "IsTimeVarying", "true")
            _node(param, "Name", name)
            suffix = ",0,0,0,0,0,0" + (",5,4,0,0,0,0" if point else "")
            _node(param, "StartKeyframe", f"-91445760000000000,{value}{suffix}")
            if index in animated:
                _node(param, "Keyframes", "".join(f"{tick},{number}{suffix};" for tick, number in animated[index]))
            if not point and index != 4:
                _node(param, "UpperBound", {2: 10000, 3: 10000, 5: 32767, 7: 1}.get(index, 100))
                _node(param, "LowerBound", -32768 if index == 5 else 0)
        _node(component, "ID", 1)
        _node(component, "DisplayName", "Motion")
        _node(component, "Intrinsic", "true")
        _node(motion, "PremiereFilterPrivateData", "AQA=", Encoding="base64",
              BinaryHash="3805854c-243a-c4be-bd40-a8a40000000e")
        _node(motion, "VideoFilterType", 2)
        _node(motion, "MatchName", "AE.ADBE Motion")
        return chain

    def adjustment_transform(self, motion, component, params, position, scale, width, uniform, rotation, animated):
        controls = (
            (1, "Anchor Point", "0.5:0.5", None), (2, "Position", position, 1),
            (11, None, str(uniform).lower(), None), (3, "Scale Height", scale, 2),
            (4, "Scale Width", width, 3), (5, "Skew", 0, None), (6, "Skew Axis", 0, None),
            (7, "Rotation", rotation, 5), (8, "Opacity", 100, None), (9, None, "true", None),
            (10, "Shutter Angle", 0, None), (12, "Sampling", 0, None),
        )
        bounds = {3: (-30000, 30000), 4: (-30000, 30000), 5: (-70, 70), 6: (-32768, 32767),
                  7: (-32768, 32767), 8: (0, 100), 10: (0, 360), 12: (0, 1)}
        for index, (identifier, name, value, axis) in enumerate(controls):
            point = identifier in (1, 2)
            param = self.object("PointComponentParam" if point else "VideoComponentParam")
            self.ref(params, "Param", param, Index=str(index))
            if not name:
                param.set("ClassID", "cc12343e-f113-4d3b-ae05-b287db77d461")
            if identifier == 12:
                param.set("ClassID", "6e02e8bb-2569-46b2-8ab1-4ab11c43e9c8")
                _node(param, "DiscontinuousInterpolate", "true")
            _node(param, "ParameterID", identifier)
            if identifier in (3, 4):
                _node(param, "UpperUIBound", 200)
                _node(param, "LowerUIBound", -200)
            if identifier in (6, 7):
                _node(param, "ParameterControlType", 3)
            if axis in animated:
                _node(param, "IsTimeVarying", "true")
            if name:
                _node(param, "Name", name)
            suffix = ",0,0,0,0,0,0" + (",5,4,0,0,0,0" if point else "")
            _node(param, "StartKeyframe", f"-91445760000000000,{value}{suffix}")
            if axis in animated:
                _node(param, "Keyframes", "".join(f"{tick},{number}{suffix};" for tick, number in animated[axis]))
            if identifier in bounds:
                lower, upper = bounds[identifier]
                _node(param, "UpperBound", upper)
                _node(param, "LowerBound", lower)
        _node(component, "ID", 3)
        _node(component, "DisplayName", "Transform")
        _node(motion, "VideoFilterType", 2)
        _node(motion, "MatchName", "AE.ADBE Geometry2")


_DISSOLVE_CLASSES = {
    'number': 'a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542', 'bool': 'cc12343e-f113-4d3b-ae05-b287db77d461',
    'enum': '6e02e8bb-2569-46b2-8ab1-4ab11c43e9c8', 'layer': '2f2eb0a3-318c-4a93-99fc-f1d319edc864',
}


def _dissolve_controls(transition):
    def toggle(identifier, label=None, control=None):
        return identifier, label, 'bool', 'false', None, 'false' if control in (11, 12) else None, control

    def number(identifier, label, value, upper=100, lower=0):
        return identifier, label, 'number', float(value), lower, upper, None

    dip = transition.name == 'Dip to Black'
    yield toggle(8100, 'Error occurred', 16)
    yield toggle(8120, 'Transition Timing', 11)
    yield number(2, 'Start', transition.progress[0] * 100)
    yield number(3, 'End', transition.progress[1] * 100)
    yield toggle(8121, 'Transition Timing', 12)
    yield toggle(16 if dip else 19, 'Controls', 11)
    yield toggle(8040, control=16)
    yield number(19 if dip else 22, 'Seed', 0, 99999)
    yield toggle(8020, 'Visual Curve Editor', 11)
    yield 8022, 'Curve Graph', 'curve', None, None, None, 9
    if dip:
        yield number(7080, 'Blur Duration', 75)
        yield number(7081, 'Dissolve Center', 50)
        yield number(7060, 'Dissolve Time', 10, lower=1)
        yield toggle(8021, 'Visual Curve Editor', 12)
        yield number(5, 'Blur Amount', 0)
        yield number(6, 'Blur Duration', 75)
        yield number(8, 'Dissolve Time', 10)
    else:
        yield number(16, 'Ease In', 34)
        yield number(17, 'Ease Out', 34)
        yield toggle(8021, 'Visual Curve Editor', 12)
        yield 5, 'Type', 'enum', 0, 0, 4, None
        yield 34, 'Type', 'enum', 0, 0, 3, None
        yield number(31, 'Focus Amount', 0)
        yield 32, 'Focus Position', 'point', '0.5:0.5', None, None, None
        yield toggle(33, 'Invert Focus')
    yield toggle(17 if dip else 20, 'Controls', 12)
    yield 8280, '_ Overlay Mode', 'enum', 0, 0, 2, None
    yield toggle(8281, '_ Overlay Info')
    yield toggle(8141, control=16)
    if dip:
        yield number(21, '_ Applied Version', 260300, 999999)
    else:
        yield number(24, '_ Applied Version', 260200, 999999)
        yield number(8300, None, 0, 16777215)
        yield number(8301, None, 0, 16777215)
    yield 9000, '_ Source B Layer', 'layer', 4294967293, None, None, None
    yield toggle(9020, '_ Overlay Enabled')
    for identifier, label in enumerate(('Width', 'Height', 'Pixel Ratio'), 9040):
        yield number(identifier, f'_ Sequence {label}', -1, 1000000000, -1)


def _axis_value(axis, moment: Fraction) -> float:
    keys = axis.keyframes
    if not keys or moment <= keys[0].time.seconds:
        return axis.value
    for left, right in zip(keys, keys[1:]):
        if moment <= right.time.seconds:
            ratio = (moment - left.time.seconds) / (right.time.seconds - left.time.seconds)
            return left.value + float(ratio) * (right.value - left.value)
    return keys[-1].value


def _mixer_component(builder: _Builder, parent: ET.Element, rate: Fraction,
                     component_type: int, parameters: tuple[str, ...] = ()) -> None:
    audio = _versioned(parent, "AudioComponent", 3)
    component = _versioned(audio, "Component", 7)
    if parameters:
        params = _versioned(component, "Params")
        for index, name in enumerate(parameters):
            param = builder.object("AudioComponentParam")
            if name == "Mute":
                param.set("ClassID", "32657501-3aa4-445f-a49b-d09ecb9fa1ae")
            elif name == "Balance":
                _node(param, "StartKeyframe", "-91445760000000000,0.5,0,0,0,0,0,0")
                _node(param, "CurrentValue", "0.5")
            _node(param, "Name", name)
            _node(param, "RangeLocked", "false")
            if name == "Volume":
                _node(param, "UnitsString", "dB")
                _node(param, "UpperBound", "5.6234130859375")
            builder.ref(params, "Param", param, Index=str(index))
    _node(component, "ID", component_type or 4294967280)
    _node(audio, "AudioChannelLayout", _AUDIO_LAYOUTS[2])
    _node(audio, "AudioComponentType", component_type)
    _node(audio, "FrameRate", builder.ticks(Time(Fraction(1), rate)))
    _node(audio, "ChannelType", 1)


def _add_audio_track(
    builder: _Builder, record: ET.Element, rate: Fraction, *, master: bool = False,
) -> None:
    core = _versioned(record, "AudioTrack", 12)
    owner = _versioned(core, "ComponentOwner")
    chain = builder.chain("Audio")
    components = chain.find("ComponentChain/Components")
    assert components is not None
    fader = builder.object("AudioFader")
    _mixer_component(builder, fader, rate, 1, ("Volume", "Mute"))
    meter = builder.object("AudioMeter")
    _mixer_component(builder, meter, rate, 2)
    builder.ref(components, "Component", fader, Index="0")
    builder.ref(components, "Component", meter, Index="1")
    _node(chain, "AudioChannelLayout", _AUDIO_LAYOUTS[2])
    _node(chain, "ChannelType", 1)
    builder.ref(owner, "Components", chain)
    panner = builder.object("DefaultPanProcessor" if master else "StereoToStereoPanProcessor")
    pan_core = _versioned(panner, "PanProcessor", 3)
    _mixer_component(builder, pan_core, rate, 0, () if master else ("Balance",))
    if master:
        _node(panner, "DefaultPannerOutputChannelType", "1")
        _node(panner, "DefaultPannerInputChannelType", "1")
    builder.ref(core, "Panner", panner)
    _node(core, "ID", str(uuid.uuid4()))
    if master:
        _node(core, "SubType", "3")
        _node(core, "Assign", "0")
    _node(core, "NextPannerID", "4294967279")


def _add_audio_mixer(
    builder: _Builder, group: ET.Element, track_records: list[ET.Element], rate: Fraction,
) -> None:
    mixer = builder.object("AudioMixTrack")
    _add_audio_track(builder, mixer, rate, master=True)
    track = _versioned(mixer, "Track", 4)
    _node(track, "ID", "1")
    _node(track, "MediaType", _AUDIO)
    _node(track, "Index", "0")
    inlet = builder.object("AudioTrackInlet")
    sources = _versioned(inlet, "Sources", 1)
    for index, record in enumerate(track_records):
        builder.ref(sources, "Source", record, Index=str(index))
    _node(inlet, "AudioChannelLayout", '[{"channellabel":0}]')
    _node(inlet, "ChannelType", "0")
    builder.ref(mixer, "Inlet", inlet)
    builder.ref(group, "MasterTrack", mixer)
    _node(group, "ID", str(uuid.uuid4()))
    _node(group, "AutomationSafeFlags", "0")
    _node(group, "NumAdaptiveChannels", "2")


def _add_project_settings(builder: "_Builder", project_object: ET.Element) -> None:
    """Emit the project-level settings objects Premiere reads when it opens a project."""
    new_ids = {old: str(builder.next_id + offset) for offset, old in enumerate(PROJECT_SETTINGS_OBJECTS)}
    builder.next_id += len(new_ids)
    for old, text in PROJECT_SETTINGS_OBJECTS.items():
        element = ET.fromstring(text)
        element.set("ObjectID", new_ids[old])
        for node in element.iter():
            target = node.get("ObjectRef")
            if target in new_ids:
                node.set("ObjectRef", new_ids[target])
        builder.root.append(element)
    for tag, old in PROJECT_SETTINGS_REFS:
        ET.SubElement(project_object, tag, ObjectRef=new_ids[old])


def _premiere_media_path(path: str | None) -> str | None:
    """Use literal macOS paths for reserved characters, not URL-style prefixes."""
    if path and any(char in path for char in "+%#?&"):
        return path
    if path and path.startswith("/"):
        return "//" + path
    return path


def write_premiere_project(
    project: Project,
    output_path: str | Path,
    *,
    source_warnings: tuple[str, ...] = (),
    allow_lossy: bool = False,
) -> ConversionReport:
    """Write a Premiere project after explicit consent to lossy mappings."""
    destination = Path(output_path)
    report = ConversionReport(project.native_format or "shared-model", "prproj")
    profile, exact = select_writer_profile()
    report.writer_profile = profile.name
    if not exact:
        report.issues.append(ConversionIssue(
            IssueSeverity.WARNING, "writer-profile-fallback",
            f"No writer profile is validated for the target Premiere version; {profile.name} "
            "(validated by the V8 and V7 examples) was used instead.",
        ))
    if not allow_lossy:
        report.issues.append(ConversionIssue(
            IssueSeverity.ERROR, "lossy-export-consent-required",
            "Premiere export requires permission to omit unsupported Resolve features.",
        ))
    report.issues.extend(
        ConversionIssue(IssueSeverity.LOSS, "source-omission", str(warning))
        if isinstance(warning, SourceOmission) else ConversionIssue(IssueSeverity.WARNING, "source-review", warning)
        for warning in source_warnings
    )
    if any(asset.audio_source_references for asset in project.assets):
        report.issues.append(ConversionIssue(
            IssueSeverity.UNSUPPORTED,
            "custom-audio-references-not-exported",
            "Routed edits may use recording offsets, but reusable camera sync links are not written.",
        ))
    report.issues.extend(
        ConversionIssue(IssueSeverity.ERROR, issue.code, issue.message, issue.path)
        for issue in validate_project(project).errors
    )
    if destination.exists():
        report.issues.append(ConversionIssue(
            IssueSeverity.ERROR, "output-exists", f"Refusing to overwrite: {destination}"
        ))
    if not project.sequences:
        report.issues.append(ConversionIssue(
            IssueSeverity.ERROR, "no-sequences", "No readable sequences were found"
        ))
    if report.blocked(allow_lossy):
        return report

    try:
        _build_project(project, destination, report)
    except (OSError, ValueError) as exc:
        report.issues.append(ConversionIssue(
            IssueSeverity.ERROR, "premiere-write-failed", str(exc)
        ))
        return report
    report.output_path = str(destination)
    return report


def _expand_multicam_audio(project: Project, report: ConversionReport) -> Project:
    """Project explicit audio selections onto routed recordings without changing video cuts."""
    sequences = {sequence.id: sequence for sequence in project.sequences}
    sources = {source.id: sequences.get(source.sequence_id) for source in project.multicam_sources}
    assets = {asset.id: asset for asset in project.assets}
    expansions = {}

    def resolve(cut: Clip) -> tuple[Clip, ...]:
        source = sources.get(cut.multicam_source_id)
        if not source or not cut.selected_audio_lane or not cut.source_in or not cut.source_out:
            return (cut,)
        lanes = [track for track in source.tracks if track.kind == "audio"
                 and track.multicam_audio_lane == cut.selected_audio_lane]
        start, end = cut.source_in.seconds, cut.source_out.seconds
        if len(lanes) != 1 or end - start != cut.record_end.seconds - cut.record_start.seconds:
            return (cut,)
        pieces = []
        covered = Fraction(0)
        previous = start
        for route in sorted(lanes[0].clips, key=lambda clip: clip.record_start.seconds):
            left = max(start, route.record_start.seconds)
            right = min(end, route.record_end.seconds)
            if right <= left:
                continue
            asset = assets.get(route.media_id)
            if (not asset or not route.source_in or not route.source_out or left < previous
                    or len(route.selected_audio_channels) != 1
                    or route.source_out.seconds - route.source_in.seconds
                    != route.record_end.seconds - route.record_start.seconds):
                return (cut,)
            offset = route.source_in.seconds + left - route.record_start.seconds
            if asset.audio_frame_count and asset.audio_sample_rate:
                right = min(right, left + Fraction(asset.audio_frame_count, asset.audio_sample_rate) - offset)
            if right <= left:
                continue
            previous = right
            covered += right - left
            levels = route.audio_level_keys
            if cut.audio_level_keys:
                if levels:
                    report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'stacked-volume',
                        'Retained recording automation; overlapping multicam automation not applied.', cut.id))
                else:
                    levels = tuple(replace(key, time=Time(key.time.seconds + offset - left))
                                   for key in cut.audio_level_keys)
            pieces.append(replace(
                route, id=f"{cut.id}:{route.id}", enabled=cut.enabled and route.enabled,
                audio_level_keys=levels,
                instance_name=cut.instance_name or route.instance_name,
                audio_gain_db=route.audio_gain_db + cut.audio_gain_db,
                fade_in=(cut.fade_in if left == start else None) or (
                    route.fade_in if left == route.record_start.seconds else None),
                fade_out=(cut.fade_out if right == end else None) or (
                    route.fade_out if right == route.record_end.seconds else None),
                record_start=Time(cut.record_start.seconds + left - start),
                record_end=Time(cut.record_start.seconds + right - start),
                source_in=Time(offset), source_out=Time(offset + right - left),
            ))
        if not pieces:
            return (cut,)
        report.issues.append(ConversionIssue(
            IssueSeverity.LOSS, "multicam-audio-expanded",
            f"Audio selection {cut.selected_audio_lane!r} written as independent recording edits; "
            f"{float(end - start - covered):.6f} seconds outside recording coverage. Verify sync.", cut.id,
        ))
        expansions[cut.id] = tuple(piece.id for piece in pieces)
        return tuple(pieces)

    expanded = tuple(
        replace(sequence, tracks=tuple(
            replace(track, clips=tuple(piece for cut in track.clips for piece in resolve(cut)))
            if track.kind == "audio" else track for track in sequence.tracks
        )) for sequence in project.sequences
    )
    if not expansions:
        return replace(project, sequences=expanded)
    starts = {clip.id: clip.record_start.seconds for sequence in expanded for track in sequence.tracks
              for clip in track.clips}
    groups = []
    for group in project.sync_groups:
        members = tuple(piece for member in group.member_ids for piece in expansions.get(member, (member,)))
        if members != group.member_ids and all(member in starts for member in members):
            origin = min(starts[member] for member in members)
            group = replace(group, member_ids=members, offsets=tuple((member, starts[member] - origin) for member in members))
        groups.append(group)
    return replace(project, sequences=expanded, sync_groups=tuple(groups))


def _bin_destinations(builder: _Builder, project: Project, root_items: ET.Element):
    containers = {None: root_items}
    parents = {folder.id: folder.parent_id for folder in project.bins}
    records = {}
    destinations = {}
    for folder in project.bins:
        for child in folder.bin_ids:
            if parents[child] not in (None, folder.id):
                raise ValueError("Conflicting parents for project bin")
            parents[child] = folder.id
        record = builder.object("BinProjectItem")
        records[folder.id] = record
        _node(_versioned(record, "ProjectItem"), "Name", folder.name)
        container = _versioned(_versioned(record, "ProjectItemContainer"), "Items")
        containers[folder.id] = container
        for kind, members in (("asset", folder.asset_ids), ("sequence", folder.sequence_ids)):
            for member in members:
                destinations.setdefault((kind, member), []).append(container)
    for identifier, parent in parents.items():
        seen = {identifier}
        ancestor = parent
        while ancestor is not None:
            if ancestor in seen:
                raise ValueError("Cyclic project bin hierarchy")
            seen.add(ancestor)
            ancestor = parents[ancestor]
        container = containers[parent]
        builder.ref(container, "Item", records[identifier], Index=str(len(container)))
    return destinations


def _synthetic_master(builder: _Builder, sequence: Sequence, items: ET.Element, *, graphic=False):
    duration = 43_200 * TICKS_PER_SECOND
    stream = builder.object("VideoStream")
    _node(stream, "CodecType", 1431194446)
    _node(stream, "IsStill", "true")
    _node(stream, "IsContinuousTime", "true")
    _node(stream, "FrameRate", builder.ticks(Time(Fraction(1), sequence.frame_rate)))
    _node(stream, "Duration", duration)
    _node(stream, "FrameRect", f"0,0,{sequence.width},{sequence.height}")
    media = builder.object("Media")
    builder.ref(media, "VideoStream", stream)
    file_code = 1196574294 if graphic else 1112293707
    _node(media, "FilePath", file_code)
    _node(media, "ImplementationID", "42008e7a-de6f-4270-96de-7e287abb9b4b")
    _node(media, "Infinite", "true")
    _node(media, "Title", "Graphic" if graphic else "Black Video")
    _node(media, "ActualMediaFilePath", file_code)
    name = "Graphic" if graphic else "Adjustment Layer"
    master, sources = builder.master(name, media, {"Video"}, duration, frame_rate=sequence.frame_rate)
    if not graphic:
        _node(master, "IsAdjustmentLayer", "true")
        builder.ref(items, "Item", builder.item(name, master), Index=str(len(items)))
    return master, sources, name


def _build_project(project: Project, destination: Path, report: ConversionReport) -> None:
    project = _expand_multicam_audio(project, report)
    builder = _Builder()
    builder.class_versions = dict(select_writer_profile()[0].class_versions)
    project_object = builder.object("Project")
    builder.root.insert(0, ET.Element("Project", ObjectRef=project_object.get("ObjectID", "")))
    root_bin = builder.object("RootProjectItem")
    builder.ref(project_object, "RootProjectItem", root_bin)
    _add_project_settings(builder, project_object)
    _node(_versioned(root_bin, "ProjectItem"), "Name", project.name)
    items = _versioned(_versioned(root_bin, "ProjectItemContainer"), "Items")
    destinations = _bin_destinations(builder, project, items)

    sequences: dict[str, ET.Element] = {}
    masters: dict[tuple[str, str], tuple[ET.Element, dict[str, ET.Element], str]] = {}
    for sequence in project.sequences:
        record = builder.object("Sequence")
        properties = _versioned(_versioned(record, "Node"), "Properties")
        origin = sequence.zero_point or sequence.record_origin
        if origin is not None:
            _node(properties, "MZ.ZeroPoint", builder.ticks(origin))
        if sequence.markers:
            markers = sequence.markers
            if project.native_format in {"drp", "drt"}:
                markers = tuple(replace(marker, comment=marker.comment or marker.name or None)
                                if not marker.native_type else marker
                                for marker in markers)
            builder.sequence_markers(record, markers, sequence.frame_rate)
        _versioned(_versioned(record, "PersistentGroupContainer"), "LinkContainer")
        _versioned(record, "TrackGroups")
        _node(record, "Name", sequence.name)
        sequences[sequence.id] = record

    for sequence in project.sequences:
        duration = max(
            (builder.ticks(clip.record_end) for track in sequence.tracks for clip in track.clips),
            default=0,
        )
        master, sources = builder.master(
            sequence.name, sequences[sequence.id], {"Video", "Audio"}, duration, 2, sequence.frame_rate,
        )
        masters[("sequence", sequence.id)] = (master, sources, sequence.name)
        builder.video_sizes[sources["Video"]] = (sequence.width, sequence.height)
        if sequence.is_multicam:
            properties = _versioned(master.find("Node"), "Properties")
            _node(properties, "Source.Monitor.Multicam.Enabled", "true")
        for container in destinations.get(("sequence", sequence.id), [items]):
            builder.ref(container, "Item", builder.item(sequence.name, master), Index=str(len(container)))

    usage: dict[str, set[str]] = {}
    durations: dict[str, int] = {}
    for sequence in project.sequences:
        for track in sequence.tracks:
            for clip in track.clips:
                if clip.media_id is None or track.kind.casefold() not in {"video", "audio"}:
                    continue
                usage.setdefault(clip.media_id, set()).add(track.kind.title())
                out = clip.source_out or Time(
                    (clip.source_in.seconds if clip.source_in else 0)
                    + clip.record_end.seconds - clip.record_start.seconds
                )
                durations[clip.media_id] = max(durations.get(clip.media_id, 0), builder.ticks(out))
    for asset in project.assets:
        if asset.id in usage or not asset.path:
            continue
        if asset.video_frame_rate and asset.frame_count:
            usage[asset.id] = {"Video"}
            durations[asset.id] = builder.ticks(Time(Fraction(asset.frame_count), asset.video_frame_rate))
        elif asset.audio_sample_rate and asset.audio_frame_count and asset.audio_channel_count:
            usage[asset.id] = {"Audio"}
            durations[asset.id] = builder.ticks(Time(Fraction(asset.audio_frame_count), Fraction(asset.audio_sample_rate)))
    unused_assets = [asset for asset in project.assets if asset.id not in usage]
    if unused_assets:
        report.issues.append(ConversionIssue(
            IssueSeverity.LOSS, "media-pool-items-not-exported",
            f"{len(unused_assets)} media-pool items without direct timeline usage were not "
            "written; these can include associated microphone sources. Use the media inventory "
            "to review retained identities and paths.",
        ))
    unlocated_media: list[str] = []
    for asset in project.assets:
        if asset.id not in usage:
            continue
        if not asset.path:
            # Premiere can still relink by file name when the folder is known on the target machine.
            unlocated_media.append(asset.name)
        elif not (PurePosixPath(asset.path).is_absolute() or PureWindowsPath(asset.path).is_absolute()):
            unlocated_media.append(asset.name)
        media = builder.object("Media")
        kinds = usage[asset.id].copy()
        if asset.audio_channel_count:
            kinds.add("Audio")
        if asset.video_frame_rate:
            kinds.add("Video")
        audio_duration = None
        duration = durations[asset.id]
        if asset.frame_count and asset.video_frame_rate:
            # The full media length, as Premiere stores it (V8: OriginalDuration).
            full = builder.ticks(Time(Fraction(asset.frame_count), asset.video_frame_rate))
            duration = max(duration, full)
        for kind in ("Video", "Audio"):
            if kind not in kinds:
                continue
            stream = builder.object(f"{kind}Stream")
            stream_duration = duration
            if kind == "Audio" and asset.audio_frame_count and asset.audio_sample_rate:
                audio_duration = stream_duration = builder.ticks(
                    Time(Fraction(asset.audio_frame_count), Fraction(asset.audio_sample_rate))
                )
            _node(stream, "Duration", stream_duration)
            rate = asset.video_frame_rate if kind == "Video" else (
                Fraction(asset.audio_sample_rate) if asset.audio_sample_rate else None
            )
            if rate:
                _node(stream, "FrameRate", builder.ticks(Time(Fraction(1), rate)))
            if kind == "Audio" and asset.audio_channel_count:
                _node(stream, "AudioChannelLayout", _audio_layout(asset.audio_channel_count))
            if kind == "Video" and asset.width and asset.height:
                _node(stream, "FrameRect", f"0,0,{asset.width},{asset.height}")
            builder.ref(media, f"{kind}Stream", stream)
        if asset.start_time is not None:
            _node(media, "Start", builder.ticks(Time(asset.start_time, Fraction(1))))
        _node(media, "ImplementationID", _MEDIA_IMPLEMENTATION_ID)
        _node(media, "FileKey", str(uuid.uuid5(uuid.NAMESPACE_URL, f"premieresolve:media:{asset.id}")))
        if asset.audio_sample_rate:
            _node(media, "ConformedAudioRate", builder.ticks(Time(Fraction(1), Fraction(asset.audio_sample_rate))))
        _node(media, "ActualMediaFilePath", _premiere_media_path(asset.path))
        _node(media, "FilePath", _premiere_media_path(asset.path))
        _node(media, "Title", PureWindowsPath(asset.path or "").name or asset.name)
        master, sources = builder.master(
            asset.name, media, kinds, (audio_duration or duration) if kinds == {"Audio"} else duration,
            asset.audio_channel_count, asset.video_frame_rate, audio_duration,
        )
        masters[("media", asset.id)] = (master, sources, asset.name)
        if "Audio" in sources and asset.audio_sample_rate:
            builder.audio_rates[sources["Audio"]] = asset.audio_sample_rate
        if "Video" in sources and asset.width and asset.height:
            builder.video_sizes[sources["Video"]] = (asset.width, asset.height)
        for container in destinations.get(("asset", asset.id), [items]):
            builder.ref(container, "Item", builder.item(asset.name, master), Index=str(len(container)))

    for sequence in project.sequences:
        count = sum(clip.kind is ClipKind.ADJUSTMENT for track in sequence.tracks
                    if track.kind.casefold() == "video" for clip in track.clips)
        if count:
            masters[("adjustment", sequence.id)] = _synthetic_master(builder, sequence, items)
            mapped = sum(clip.kind is ClipKind.ADJUSTMENT and clip.transform is not None
                         for track in sequence.tracks if track.kind == "video" for clip in track.clips)
            report.issues.append(ConversionIssue(
                IssueSeverity.LOSS if mapped < count else IssueSeverity.WARNING,
                "adjustment-effects-not-mapped" if mapped < count else "adjustment-transform",
                f"{sequence.name!r}: wrote {count} adjustment layers, {mapped} with Transform. "
                "Verify position and zoom; other Resolve effects may differ.", sequence.id,
            ))
    _node(project_object, "NextID", builder.next_node_id)
    if unlocated_media:
        report.issues.append(ConversionIssue(
            IssueSeverity.LOSS, "media-path-not-located",
            f"{len(unlocated_media)} media item(s) have no absolute path in the source project. "
            "They are written by file name; relink them on the target computer (Premiere "
            "Media Relink, or the converter with --media-folder): "
            + ", ".join(repr(name) for name in unlocated_media[:10])
            + ("..." if len(unlocated_media) > 10 else ""),
        ))

    omitted: Counter[str] = Counter()
    omission_details: list[tuple[str, str, str]] = []

    def omit(reason: str, sequence: Sequence, track_id: str, clip: Clip) -> None:
        omitted[reason] += 1
        if len(omission_details) < 200:
            omission_details.append((
                reason,
                f"Sequence {sequence.name!r}, track {track_id!r}, clip {clip.id!r}, "
                f"timeline seconds {clip.record_start.seconds} to {clip.record_end.seconds}.",
                f"{sequence.id}/{track_id}/{clip.id}",
            ))

    inferred = 0
    inferred_details: list[tuple[str, str]] = []
    retimed = 0
    written_clips = {}
    multicam_written = 0
    multicam_gaps = 0
    for sequence in project.sequences:
        builder.frame_size = (sequence.width, sequence.height)
        written_items = 0
        groups = sequences[sequence.id].find("TrackGroups")
        assert groups is not None
        for kind, media_type in (("Video", _VIDEO), ("Audio", _AUDIO)):
            tracks = [track for track in sequence.tracks if track.kind.casefold() == kind.casefold()]
            first_id = 2 if kind == "Audio" else 1
            group = builder.object(f"{kind}TrackGroup")
            group_core = _versioned(group, "TrackGroup")
            group_tracks = _versioned(group_core, "Tracks")
            _node(group_core, "NextTrackID", len(tracks) + first_id)
            rate = sequence.frame_rate if kind == "Video" else Fraction(48_000)
            _node(group_core, "FrameRate", builder.ticks(Time(Fraction(1), rate)))
            if kind == "Video":
                _node(group, "FrameRect", f"0,0,{sequence.width},{sequence.height}")
                builder.ref(_versioned(group, "ComponentOwner"), "Components", builder.chain("Video"))
            group_ref = _versioned(groups, "TrackGroup")
            group_ref.set("Index", str(len(groups) - 1))
            _node(group_ref, "First", media_type)
            builder.ref(group_ref, "Second", group)
            track_records: list[ET.Element] = []
            for track_index, track in enumerate(tracks):
                record = builder.object(f"{kind}ClipTrack")
                track_records.append(record)
                builder.ref(group_tracks, "Track", record, Index=str(track_index))
                clip_track = _versioned(record, "ClipTrack", 2)
                track_core = _versioned(clip_track, "Track", 4)
                if track.name:
                    properties = _versioned(_versioned(track_core, 'Node'), 'Properties')
                    _node(properties, 'MZ.TrackName', track.name)
                _node(track_core, "ID", track_index + first_id)
                _node(track_core, "MediaType", media_type)
                _node(track_core, "Index", track_index)
                if not track.enabled or track.muted:
                    _node(track_core, 'IsMuted', 'true')
                clip_items = _versioned(clip_track, "ClipItems", 3)
                track_items = _versioned(clip_items, "TrackItems")
                _node(clip_items, "MediaType", media_type)
                _node(clip_items, "Index", track_index)
                transitions = _versioned(clip_track, "TransitionItems", 3)
                _node(transitions, "MediaType", media_type)
                _node(transitions, "Index", track_index)
                if kind == "Audio":
                    _add_audio_track(builder, record, rate)
                written = []
                for clip in track.clips:
                    selected_track_index = None
                    if kind == "Audio" and clip.media_id and ("media", clip.media_id) in masters:
                        audio_source = masters[("media", clip.media_id)][1].get("Audio")
                        available = builder.audio_channels.get(audio_source, ()) if audio_source is not None else ()
                        if len(available) > 2 and (len(clip.selected_audio_channels) != 1
                                                   or clip.selected_audio_channels[0] not in available):
                            omit("unresolved-multichannel", sequence, track.id, clip)
                            continue
                    if clip.kind is ClipKind.TITLE and clip.title_text and kind == "Video":
                        source_key = ("graphic", sequence.id)
                        if source_key not in masters:
                            masters[source_key] = _synthetic_master(builder, sequence, items, graphic=True)
                        clip = replace(clip, source_in=Time(0),
                                       source_out=Time(clip.record_end.seconds - clip.record_start.seconds))
                    elif clip.kind is ClipKind.ADJUSTMENT and kind == "Video":
                        source_key = ("adjustment", sequence.id)
                        clip = replace(clip, source_in=Time(0),
                                       source_out=Time(clip.record_end.seconds - clip.record_start.seconds))
                    elif clip.kind is ClipKind.MULTICAM:
                        mapping = _multicam_video_source(project, clip) if kind == "Video" else None
                        if mapping is None:
                            omit("unmapped-multicam", sequence, track.id, clip)
                            continue
                        source_key = ("sequence", mapping[0])
                        selected_track_index = mapping[1]
                        if mapping[2]:
                            multicam_gaps += 1
                    elif clip.kind is ClipKind.MEDIA and clip.media_id:
                        source_key = ("media", clip.media_id)
                    elif clip.kind is ClipKind.NESTED_SEQUENCE and clip.nested_sequence_id:
                        source_key = ("sequence", clip.nested_sequence_id)
                    else:
                        source_key = None
                    if source_key not in masters:
                        omit(clip.kind.value, sequence, track.id, clip)
                        continue
                    assert source_key is not None
                    master, sources, name = masters[source_key]
                    source = sources.get(kind)
                    if source is None:
                        omit("missing-source-kind", sequence, track.id, clip)
                        continue
                    if clip.source_in is None or clip.source_out is None:
                        inferred += 1
                        if len(inferred_details) < 20:
                            inferred_details.append((
                                f"{sequence.name!r}, {kind} track {track.index + 1}: check the trim "
                                f"of {name!r} at {float(clip.record_start.seconds):.3f} seconds.",
                                f"{sequence.id}/{track.id}/{clip.id}",
                            ))
                    elif len(clip.time_map) == 2:
                        report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'playback-speed',
                            'Constant speed control written. Verify playback, source frames and pitch in Premiere.', clip.id))
                    elif clip.time_map and kind == 'Video':
                        report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'video-time-remapping',
                            'Linear video speed keys written. Verify speed changes and last frame in Premiere.', clip.id))
                    elif clip.time_map:
                        report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'clip-retiming-not-mapped',
                            f'Variable speed curve ({len(clip.time_map)} points) not applied in Premiere. '
                            'Record cut and source bounds retained; playback differs.', clip.id))
                    elif clip.source_out.seconds - clip.source_in.seconds != clip.record_end.seconds - clip.record_start.seconds:
                        retimed += 1
                    item = builder.timeline_clip(
                        track_items, clip, kind, name, master, source, len(track_items),
                        selected_track_index,
                    )
                    written.append((clip, item.find('ClipTrackItem')))
                    written_clips[clip.id] = None if clip.id in written_clips else (sequence.id, item)
                    written_items += 1
                    if selected_track_index is not None:
                        multicam_written += 1
                for index, transition in enumerate(track.transitions):
                    location = f'{sequence.id}/{track.id}/transitions/{index}'
                    try:
                        builder.track_transition(transitions, kind, transition, written)
                    except ValueError as exc:
                        report.issues.append(ConversionIssue(IssueSeverity.LOSS, 'transition-not-written',
                            f'{transition.name} omitted: {exc}.', location))
                    else:
                        report.issues.append(ConversionIssue(IssueSeverity.WARNING, 'transition-preset',
                            f'{transition.name}: check handles and preset easing against the original.', location))
            if kind == "Audio":
                _add_audio_mixer(builder, group, track_records, Fraction(48_000))
        if sequence.is_compound and not written_items and any(track.clips for track in sequence.tracks):
            report.issues.append(ConversionIssue(
                IssueSeverity.LOSS, "compound-content-not-written",
                f"{sequence.name!r} is empty in Premiere because none of its contents could be written. "
                "Recreate its contents inside the nested sequence.", sequence.id,
            ))
        data = builder.object("DataTrackGroup")
        core = _versioned(data, "TrackGroup")
        _node(core, "NextTrackID", 1)
        _node(core, "FrameRate", builder.ticks(Time(Fraction(1), sequence.frame_rate)))
        reference = _versioned(groups, "TrackGroup")
        reference.set("Index", "2")
        _node(reference, "First", _DATA)
        builder.ref(reference, "Second", data)

    builder.linked_selections(project, sequences, written_clips, report)
    if inferred:
        report.issues.append(ConversionIssue(
            IssueSeverity.LOSS, "source-range-inferred",
            f"Inferred source ranges for {inferred} clip(s). Check the selected footage.",
        ))
        for description, location in inferred_details:
            report.issues.append(ConversionIssue(
                IssueSeverity.LOSS, "source-range-inferred-detail", description, location,
            ))
        if inferred > len(inferred_details):
            report.issues.append(ConversionIssue(
                IssueSeverity.WARNING, "source-range-inferred-details-limited",
                f"Only the first {len(inferred_details)} inferred source ranges have individual details.",
            ))
    if retimed:
        report.issues.append(ConversionIssue(
            IssueSeverity.LOSS, "clip-retiming-not-mapped",
            f"{retimed} clips have source and timeline durations that require retiming.",
        ))
    if multicam_written:
        report.issues.append(ConversionIssue(
            IssueSeverity.WARNING, "multicam-video-review",
            f"Check angle selection and audio sync for {multicam_written} multicam video cuts.",
        ))
    if multicam_gaps:
        report.issues.append(ConversionIssue(
            IssueSeverity.WARNING, "multicam-source-track-gaps",
            f"{multicam_gaps} multicam cuts select a source track with gaps; "
            "gap playback in Premiere requires verification.",
        ))
    for kind, count in omitted.items():
        explanation = (
            " Source sequence, selected angle-to-media mapping and source in/out "
            "must all be known; audio requires a unique routed lane and recording coverage."
            if kind == "unmapped-multicam" else ""
        )
        report.issues.append(ConversionIssue(
            IssueSeverity.UNSUPPORTED, "clip-kind-not-exported",
            f"{count} {kind} {'clip was' if count == 1 else 'clips were'} not written.{explanation}",
        ))
    for reason, description, location in omission_details:
        report.issues.append(ConversionIssue(
            IssueSeverity.UNSUPPORTED, "omitted-clip-detail",
            f"{reason}: {description}", location,
        ))
    if sum(omitted.values()) > len(omission_details):
        report.issues.append(ConversionIssue(
            IssueSeverity.WARNING, "omitted-clip-details-limited",
            f"Only the first {len(omission_details)} omitted clips have individual details.",
        ))
    if builder.quantized:
        report.issues.append(ConversionIssue(
            IssueSeverity.WARNING, "time-quantized",
            f"{builder.quantized} time values were rounded to Premiere ticks.",
        ))
    for name, count in builder.missing_luts.items():
        report.issues.append(ConversionIssue(
            IssueSeverity.LOSS, "missing-lut", f"{name}: not applied to {count} clip(s). Use Link LUTs and export again.",
        ))
    if builder.grade_count:
        report.issues.append(ConversionIssue(
            IssueSeverity.UNSUPPORTED, "resolve-node-grades",
            f"{builder.grade_count} active grade(s): only linked cubes transfer, not Resolve node operations. "
            "Use Link LUTs to replace a clip's input LUT with a finished grade cube.",
        ))
    if builder.lut_count:
        report.issues.append(ConversionIssue(
            IssueSeverity.WARNING, "lumetri-luts", f"Wrote {builder.lut_count} Lumetri input LUT effect(s). "
            "Keep cube files in place and verify the result in Premiere.",
        ))
    if builder.automated_levels or builder.skipped_levels:
        report.issues.append(ConversionIssue(
            IssueSeverity.LOSS if builder.skipped_levels else IssueSeverity.WARNING, 'audio-automation',
            f'Wrote editable volume keys on {builder.automated_levels} clips. Skipped {builder.skipped_levels} '
            'unsupported envelopes (range, timing, channel layout or stacked fades). Check interpolation by ear.',
        ))
    if builder.gain_count or builder.fade_count or builder.skipped_fades:
        report.issues.append(ConversionIssue(
            IssueSeverity.LOSS if builder.skipped_fades else IssueSeverity.WARNING, "audio-levels",
            f"Mapped gain on {builder.gain_count} clips and linear volume fades on {builder.fade_count}. "
            f"Skipped fades on {builder.skipped_fades} clips. Check the mix in Premiere.",
        ))
    if builder.title_count:
        report.issues.append(ConversionIssue(
            IssueSeverity.LOSS, "title-style-approximation",
            f"Wrote {builder.title_count} editable text graphics. Check substitute font, position and size; "
            "Resolve styling and animation are not reproduced.",
        ))
    if builder.motion_count:
        report.issues.append(ConversionIssue(
            IssueSeverity.WARNING, "motion-review",
            f"Mapped motion on {builder.motion_count} clips. Check framing, rotation, adjustment "
            "layer playback and linearized keyframes in Premiere.",
        ))
    marker_count = sum(len(sequence.markers) for sequence in project.sequences)
    if marker_count:
        report.issues.append(ConversionIssue(
            IssueSeverity.WARNING, "sequence-markers-written",
            f"Wrote {marker_count} timeline marker(s). Check alignment in Premiere; colors are approximate.",
        ))
    marker_colors = sum(
        marker.color is not None and marker.color not in MARKER_COLORS
        for sequence in project.sequences for marker in sequence.markers
    )
    marker_custom_data = sum(
        marker.custom_data is not None
        for sequence in project.sequences for marker in sequence.markers
    )
    clip_markers = sum(
        len(clip.markers) for sequence in project.sequences
        for track in sequence.tracks for clip in track.clips
    )
    if marker_colors:
        report.issues.append(ConversionIssue(
            IssueSeverity.LOSS, "sequence-marker-color-not-mapped",
            f"Colors for {marker_colors} sequence markers were not mapped to Premiere.",
        ))
    if marker_custom_data:
        report.issues.append(ConversionIssue(
            IssueSeverity.WARNING, 'sequence-marker-metadata',
            f'{marker_custom_data} markers with metadata: mapped type, location, target and text cues. '
            'Opaque Resolve data uses a custom cue; unknown Premiere fields are not restored.',
        ))
    if project.markers or clip_markers:
        report.issues.append(ConversionIssue(
            IssueSeverity.LOSS, "non-sequence-markers-not-mapped",
            f"{len(project.markers)} project and {clip_markers} clip markers were not written.",
        ))
    report.issues.append(ConversionIssue(
        IssueSeverity.WARNING, "premiere-review",
        "Open the project in Premiere to verify playback, settings, effects and audio routing. "
        "Writing the file does not verify Premiere compatibility.",
    ))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as stream:
        try:
            with gzip.GzipFile(fileobj=stream, mode="wb", mtime=0) as compressed:
                ET.ElementTree(builder.root).write(compressed, encoding="utf-8", xml_declaration=True)
            stream.flush()
            os.fsync(stream.fileno())
        except OSError:
            stream.close()
            destination.unlink(missing_ok=True)
            raise


def _multicam_video_source(project: Project, clip: Clip) -> tuple[str, int, bool] | None:
    if not clip.multicam_source_id or not clip.selected_video_angle:
        return None
    if clip.source_in is None or clip.source_out is None:
        return None
    source = next(
        (item for item in project.multicam_sources if item.id == clip.multicam_source_id), None
    )
    if source is None or source.sequence_id is None:
        return None
    angle = next((item for item in source.angles if item.id == clip.selected_video_angle), None)
    if angle is None or angle.video_asset_id is None:
        return None
    sequence = next((item for item in project.sequences if item.id == source.sequence_id), None)
    if sequence is None:
        return None
    video_tracks = [track for track in sequence.tracks if track.kind.casefold() == "video"]
    matches = [
        index for index, track in enumerate(video_tracks)
        if any(item.media_id == angle.video_asset_id for item in track.clips)
    ]
    if len(matches) != 1:
        return None
    track = video_tracks[matches[0]]
    start, end = clip.source_in.seconds, clip.source_out.seconds
    cursor = start
    gaps = False
    for item in sorted(track.clips, key=lambda value: value.record_start.seconds):
        item_start, item_end = item.record_start.seconds, item.record_end.seconds
        if item_end <= start or item_start >= end:
            continue
        if (
            item.kind is not ClipKind.MEDIA or item.media_id != angle.video_asset_id
            or (item_start < cursor and cursor != start)
        ):
            return None
        if item_start > cursor:
            gaps = True
        cursor = item_end
    return sequence.id, matches[0], gaps or cursor < end
