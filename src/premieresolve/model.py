from dataclasses import dataclass, field
from enum import StrEnum
from fractions import Fraction
from typing import TypeAlias


KeyframeValue: TypeAlias = int | float | str | tuple[int | float, ...]


class ClipKind(StrEnum):
    MEDIA = "media"
    NESTED_SEQUENCE = "nested_sequence"
    MULTICAM = "multicam"
    ADJUSTMENT = "adjustment"
    TITLE = "title"
    GENERATOR = "generator"


@dataclass(frozen=True, slots=True)
class Time:
    """An exact frame count and the frame rate that gives it meaning."""

    frames: Fraction
    rate: Fraction = Fraction(1)

    def __post_init__(self) -> None:
        if self.rate <= 0:
            raise ValueError("Frame rate must be positive")

    @classmethod
    def at_rate(cls, value: int | Fraction, frames_per_second: Fraction) -> "Time":
        if frames_per_second <= 0:
            raise ValueError("Frame rate must be positive")
        return cls(Fraction(value), frames_per_second)

    @property
    def seconds(self) -> Fraction:
        return self.frames / self.rate

    def in_rate(self, frames_per_second: Fraction) -> Fraction:
        if frames_per_second <= 0:
            raise ValueError("Frame rate must be positive")
        return self.seconds * frames_per_second


@dataclass(frozen=True, slots=True)
class Keyframe:
    time: Time
    value: KeyframeValue
    interpolation: str = "linear"
    temporal_in: tuple[Fraction, Fraction] | None = None
    temporal_out: tuple[Fraction, Fraction] | None = None


@dataclass(frozen=True, slots=True)
class EffectParameter:
    name: str
    value: KeyframeValue | None = None
    keyframes: tuple[Keyframe, ...] = ()
    raw_native_data: bytes | None = None
    parameter_id: int | None = None
    binary_value: bytes | None = None
    units: str | None = None
    current_value: KeyframeValue | None = None


@dataclass(frozen=True, slots=True)
class Effect:
    name: str
    native_identifier: str | None = None
    plugin_name: str | None = None
    parameters: tuple[EffectParameter, ...] = ()
    enabled: bool = True
    raw_native_data: bytes | None = None


@dataclass(frozen=True, slots=True)
class Transform:
    position: tuple[EffectParameter, ...] = ()
    scale: tuple[EffectParameter, ...] = ()
    rotation: tuple[EffectParameter, ...] = ()
    anchor: tuple[EffectParameter, ...] = ()
    opacity: tuple[EffectParameter, ...] = ()
    uniform_scale: bool | None = None


@dataclass(frozen=True, slots=True)
class Marker:
    time: Time
    name: str = ""
    color: str | None = None
    duration: Time | None = None
    comment: str | None = None
    native_type: str | None = None
    location: str | None = None
    target: str | None = None
    custom_data: str | None = None

    def __post_init__(self) -> None:
        if self.duration is not None and self.duration.seconds < 0:
            raise ValueError("Marker duration cannot be negative")


@dataclass(frozen=True, slots=True)
class AudioChannel:
    index: int
    name: str | None = None
    speaker: str | None = None

    def __post_init__(self) -> None:
        if self.index < 0:
            raise ValueError("Audio channel indexes must be zero-based nonnegative integers")


@dataclass(frozen=True, slots=True)
class AudioSourceReference:
    native_media_ref: str
    source_group: str
    channel_slot: str
    media_id: str | None = None
    native_channel_index: int | None = None
    native_sample_offset: int | None = None


@dataclass(frozen=True, slots=True)
class MediaProxy:
    id: str
    path: str | None
    original_secondary_index: int | None = None
    proxy_stream_index: int | None = None


@dataclass(frozen=True, slots=True)
class MediaAsset:
    id: str
    name: str
    path: str | None = None
    audio_channel_names: tuple[str, ...] = ()
    audio_channels: tuple[AudioChannel, ...] = ()
    raw_metadata: bytes | None = None
    video_frame_rate: Fraction | None = None
    width: int | None = None
    height: int | None = None
    audio_sample_rate: int | None = None
    audio_source_references: tuple[AudioSourceReference, ...] = ()
    # Timecode origin of the media in seconds (Resolve MediaStartTime, Premiere Start).
    start_time: Fraction | None = None
    # Full length of the media in frames at video_frame_rate (Resolve BtVideoTime.NumFrames).
    frame_count: int | None = None
    # Physical audio channels in the recording (Resolve BtAudioInfo NumChannels).
    audio_channel_count: int | None = None
    # Full length of the recording in audio samples (Resolve BtAudioInfo track Duration).
    audio_frame_count: int | None = None
    proxies: tuple[MediaProxy, ...] = ()
    recording_channel_index: int | None = None
    video_codec: str | None = None
    video_color_profile: str | None = None
    timecode_format: int | None = None
    previous_filenames: tuple[str, ...] = ()
    previous_paths: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (self.width is None) != (self.height is None):
            raise ValueError("Media width and height must be set together")
        if self.width is not None and (self.width <= 0 or self.height is None or self.height <= 0):
            raise ValueError("Media dimensions must be positive")
        if self.video_frame_rate is not None and self.video_frame_rate <= 0:
            raise ValueError("Media frame rate must be positive")
        if self.audio_sample_rate is not None and self.audio_sample_rate <= 0:
            raise ValueError("Audio sample rate must be positive")


@dataclass(frozen=True, slots=True)
class AudioRouting:
    """Preserves explicit source-channel to timeline-output assignments."""

    source_channels: tuple[int, ...]
    output_channels: tuple[int, ...]
    bus_id: str | None = None

    def __post_init__(self) -> None:
        if len(self.source_channels) != len(self.output_channels):
            raise ValueError("Audio source and output channel mappings must have equal lengths")
        if any(index < 0 for index in self.source_channels + self.output_channels):
            raise ValueError("Audio channel indexes must be zero-based nonnegative integers")


@dataclass(frozen=True, slots=True)
class AudioBus:
    id: str
    name: str
    channel_layout: tuple[str, ...] = ()
    kind: str = "main"
    sample_rate_hz: int | None = None
    layout_kind: str | None = None

    def __post_init__(self) -> None:
        if self.sample_rate_hz is not None and self.sample_rate_hz <= 0:
            raise ValueError("Audio bus sample rate must be positive")


@dataclass(frozen=True, slots=True)
class MulticamAngle:
    id: str
    name: str
    video_asset_id: str | None = None
    audio_asset_id: str | None = None
    audio_routing: AudioRouting | None = None
    sync_group_id: str | None = None


@dataclass(frozen=True, slots=True)
class MulticamSource:
    id: str
    name: str
    angles: tuple[MulticamAngle, ...]
    raw_native_data: bytes | None = None
    sequence_id: str | None = None

    def __post_init__(self) -> None:
        angle_ids = [angle.id for angle in self.angles]
        if len(angle_ids) != len(set(angle_ids)):
            raise ValueError("Multicam angle IDs must be unique")


@dataclass(frozen=True, slots=True)
class Transition:
    name: str
    record_start: Time
    record_end: Time
    native_identifier: str | None = None
    parameters: tuple[EffectParameter, ...] = ()
    alignment: Time | None = None
    progress: tuple[float, float] = (0.0, 1.0)

    def __post_init__(self) -> None:
        if self.record_end.seconds <= self.record_start.seconds:
            raise ValueError("Transition end must be after transition start")
        if len(self.progress) != 2 or not all(0 <= value <= 1 for value in self.progress):
            raise ValueError("Transition progress must have two normalized endpoints")


@dataclass(frozen=True, slots=True)
class Clip:
    id: str
    media_id: str | None
    record_start: Time
    record_end: Time
    source_in: Time | None = None
    source_out: Time | None = None
    selected_video_angle: str | None = None
    selected_audio_channels: tuple[int, ...] = ()
    audio_routing: AudioRouting | None = None
    nested_sequence_id: str | None = None
    multicam_source_id: str | None = None
    transform: Transform | None = None
    effects: tuple[Effect, ...] = ()
    markers: tuple[Marker, ...] = ()
    kind: ClipKind = ClipKind.MEDIA
    raw_native_data: bytes | None = None
    selected_audio_lane: tuple[str, int] | None = None
    enabled: bool = True
    lut_names: tuple[str, ...] = ()
    grade_version: str | None = None
    lut_paths: tuple[str, ...] = ()
    audio_gain_db: float = 0.0
    fade_in: Time | None = None
    fade_out: Time | None = None
    title_text: str | None = None
    title_center: tuple[float, float] = (0.5, 0.5)
    title_size: float | None = None
    sequence_output_channels: tuple[int, ...] = ()
    instance_name: str | None = None
    scale_to_frame_policy: int | None = None
    audio_level_keys: tuple[Keyframe, ...] = ()
    time_map: tuple[tuple[Fraction, Fraction], ...] = ()
    time_interpolation: int | None = None
    time_map_error: str | None = None
    reverse_exclusive_trim: bool = False
    historical_media_id: str | None = None
    multicam_mode: str | None = None
    source_angle_index: str | None = None
    angle_selection_error: str | None = None

    def __post_init__(self) -> None:
        if self.record_end.seconds <= self.record_start.seconds:
            raise ValueError("Clip record end must be after record start")
        if any(channel < 0 for channel in self.selected_audio_channels):
            raise ValueError("Audio channel indexes must be zero-based nonnegative integers")
        if self.sequence_output_channels and (
            not (self.nested_sequence_id or self.multicam_source_id)
            or any(channel < 0 for channel in self.sequence_output_channels)
        ):
            raise ValueError("Sequence outputs require a nested or multicam source and nonnegative indexes")
        if self.nested_sequence_id is not None and self.media_id is not None:
            raise ValueError("A nested-sequence clip cannot also reference a media asset")
        if self.multicam_source_id is not None and self.media_id is not None:
            raise ValueError("A multicam clip cannot also reference a media asset")
        if (self.kind == ClipKind.NESTED_SEQUENCE) != (self.nested_sequence_id is not None):
            raise ValueError("Nested-sequence clips must reference exactly one sequence")
        if (self.kind == ClipKind.MULTICAM) != (self.multicam_source_id is not None):
            raise ValueError("Multicam clips must reference exactly one multicam source")
        if self.kind in {ClipKind.ADJUSTMENT, ClipKind.GENERATOR} and self.media_id is not None:
            raise ValueError(f"{self.kind.value.title()} clips cannot reference a media asset")


@dataclass(frozen=True, slots=True)
class Track:
    id: str
    kind: str
    index: int
    name: str | None = None
    enabled: bool = True
    muted: bool = False
    solo: bool = False
    output_bus_id: str | None = None
    clips: tuple[Clip, ...] = ()
    transitions: tuple[Transition, ...] = ()
    multicam_audio_lane: tuple[str, int] | None = None
    direct_audio_matrix: tuple[tuple[int, tuple[int, ...]], ...] = ()
    static_balance: float | None = None
    audio_effects: tuple[Effect, ...] = ()
    locked: bool | None = None
    sync_locked: bool | None = None
    targeted: bool | None = None
    balance_error: str | None = None
    balance_control: EffectParameter | None = None


@dataclass(frozen=True, slots=True)
class Sequence:
    id: str
    name: str
    frame_rate: Fraction
    width: int
    height: int
    tracks: tuple[Track, ...] = ()
    nested_sequence_ids: tuple[str, ...] = ()
    markers: tuple[Marker, ...] = ()
    is_multicam: bool = False
    start_timecode: str | None = None
    zero_point: Time | None = None
    record_origin: Time | None = None
    is_compound: bool = False
    master_audio_effects: tuple[Effect, ...] = ()
    video_display_format: int | None = None
    is_merged: bool = False
    audio_output_count: int | None = None

    @property
    def is_editorial(self) -> bool:
        return not self.is_multicam and not self.is_compound

    def __post_init__(self) -> None:
        if self.frame_rate <= 0:
            raise ValueError("Sequence frame rate must be positive")
        if self.width <= 0 or self.height <= 0:
            raise ValueError("Sequence dimensions must be positive")


@dataclass(frozen=True, slots=True)
class ProjectBin:
    id: str
    name: str
    parent_id: str | None = None
    asset_ids: tuple[str, ...] = ()
    sequence_ids: tuple[str, ...] = ()
    bin_ids: tuple[str, ...] = ()
    search_rule_xml: str | None = None


@dataclass(frozen=True, slots=True)
class SyncGroup:
    id: str
    member_ids: tuple[str, ...]
    offsets: tuple[tuple[str, Fraction], ...] = ()

    def __post_init__(self) -> None:
        if len(self.member_ids) != len(set(self.member_ids)):
            raise ValueError("Sync group members must be unique")
        offset_ids = [member_id for member_id, _ in self.offsets]
        if len(offset_ids) != len(set(offset_ids)):
            raise ValueError("Sync group offsets must be unique per member")
        if not set(offset_ids).issubset(self.member_ids):
            raise ValueError("Sync group offsets must refer to group members")


@dataclass(frozen=True, slots=True)
class SourceVersion:
    """What the source file says about the application that wrote it."""

    application: str
    version: str | None = None
    project_version: str | None = None
    # Premiere class versions observed in the file (class name, version), used to recognize build.
    fingerprint: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class Project:
    id: str
    name: str
    assets: tuple[MediaAsset, ...] = ()
    sequences: tuple[Sequence, ...] = ()
    bins: tuple[ProjectBin, ...] = ()
    multicam_sources: tuple[MulticamSource, ...] = ()
    audio_buses: tuple[AudioBus, ...] = ()
    sync_groups: tuple[SyncGroup, ...] = ()
    markers: tuple[Marker, ...] = ()
    native_format: str | None = None
    native_version: str | None = None
    sync_relationships: tuple[tuple[str, str, Fraction], ...] = ()
    unknown_native_records: tuple[bytes, ...] = field(default_factory=tuple)
    source_version: SourceVersion | None = None
    source_property_counts: tuple[tuple[str, int], ...] = ()
    multi_source_masters: tuple[tuple[str, tuple[str, ...]], ...] = ()
